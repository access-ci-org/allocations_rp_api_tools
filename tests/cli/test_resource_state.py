import io
import json

import httpx
import pytest

from .conftest import envelope, error_body, reply, sent, user, writes


def state_row(state_id=5, state="disabled", person_id=7):
    return {"resource_user_state_id": state_id, "person_id": person_id, "resource_id": 2, "resource_name": "r2.test",
            "resource_user_state": state, "updated_at": "2026-01-01T00:00:00Z"}


def mock_states(api, existing=None, revision="r1-state"):
    api.get("/v1/me").mock(return_value=reply({"data": {"site_name": "S", "organization_id": 1, "organization_name": "O", "api_version": "0.1.0", "capabilities": {}, "pagination": {}}}))
    api.get("/v1/resource_user_states").mock(return_value=reply(envelope([existing] if existing else [])))
    if existing:
        api.get(f"/v1/resource_user_states/{existing['resource_user_state_id']}").mock(
            return_value=reply({"data": existing, "meta": {"write_revision": revision}}))
    return api.put("/v1/resource_user_states").mock(return_value=reply({"data": state_row(state="enabled")}))


def test_help_without_credentials(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    for argv in (["resource-state", "--help"], ["resource-state", "set", "--help"], ["resource-state", "sync", "--help"]):
        result = run(*argv)
        assert result.code == 0 and "usage:" in result.out, argv


def no_people(api):
    """A /v1/users that finds nobody, registered after any route for a particular reading."""
    return api.get("/v1/users").mock(return_value=reply(envelope([])))


def test_set_replaces_an_existing_state_with_its_revision(run, api):
    mock_states(api, state_row())
    result = run("resource-state", "set", 7, 2, "enabled", "--comment", "back")
    assert result.code == 0
    assert "person_id=7 on 2: disabled -> enabled" in result.err
    lookup = [s for s in sent(api) if s.path == "/v1/resource_user_states"][0]
    assert lookup.query["person_id"] == "7" and lookup.query["resource_id"] == "2"
    put = writes(api)[0]
    assert put.method == "PUT"
    assert put.body == {"resource_user_state": "enabled", "resource_id": 2, "person_id": 7, "comment": "back"}
    assert put.headers["Expected-Revision"] == "r1-state" and put.headers["Idempotency-Key"]
    assert [s.path for s in sent(api) if s.path == "/v1/users"] == []


def test_set_creates_without_a_revision_when_none_exists(run, api):
    mock_states(api)
    result = run("resource-state", "set", 7, 2, "enabled")
    assert result.code == 0 and "none -> enabled" in result.err
    put = writes(api)[0]
    assert "Expected-Revision" not in put.headers
    assert put.body == {"resource_user_state": "enabled", "resource_id": 2, "person_id": 7}


def mock_resource_by_name(api):
    api.get("/v1/resources").mock(return_value=reply(envelope([
        {"resource_id": 2, "resource_name": "r2.test", "cider_resource_id": "c", "is_active": True, "activation_start_date": "2020-01-01",
         "activation_end_date": None, "billable_unit_type": None}])))


def test_set_by_username_scopes_the_lookup_to_the_resource_and_writes_the_person(run, api):
    mock_states(api, state_row())
    mock_resource_by_name(api)
    people = api.get("/v1/users", params={"resource_username": "jdoe"}).mock(return_value=reply(envelope([user(7)])))
    no_people(api)
    result = run("resource-state", "set", "jdoe", "r2.test", "enabled")
    assert result.code == 0
    assert "jdoe: user 7 (Kim Olsen, user7) by resource_username" in result.err
    assert "person_id=7 on r2.test: disabled -> enabled" in result.err
    assert people.calls[0].request.url.params["resource_id"] == "2"
    others = [s for s in sent(api) if s.path == "/v1/users" and "resource_username" not in s.query]
    assert others and all("resource_id" not in s.query for s in others)
    lookup = [s for s in sent(api) if s.path == "/v1/resource_user_states"][0]
    assert lookup.query["person_id"] == "7" and "resource_username" not in lookup.query
    put = writes(api)[0]
    assert put.body == {"resource_user_state": "enabled", "resource_id": 2, "person_id": 7}
    assert put.headers["Expected-Revision"] == "r1-state"


def test_set_dry_run_reads_and_stops(run, api):
    mock_states(api, state_row())
    mock_resource_by_name(api)
    api.get("/v1/users", params={"central_username": "user7"}).mock(return_value=reply(envelope([user(7)])))
    no_people(api)
    result = run("resource-state", "set", "user7", "r2.test", "enabled", "--dry-run")
    assert result.code == 0 and "disabled -> enabled" in result.err and "nothing written" in result.err and writes(api) == []


def test_set_by_rp_person_id_resolves_the_person(run, api):
    mock_states(api)
    people = api.get("/v1/users").mock(return_value=reply(envelope([user(7, rp_person_ids=["L7"])])))
    assert run("resource-state", "set", "L7", 2, "blocked", "--by", "rp_person_id").code == 0
    assert len(people.calls) == 1 and people.calls[0].request.url.params["rp_person_id"] == "L7"
    assert writes(api)[-1].body["person_id"] == 7


def test_set_with_a_numeric_username_needs_by(run, api):
    mock_states(api)
    people = api.get("/v1/users").mock(return_value=reply(envelope([user(7)])))
    assert run("resource-state", "set", "12345", 2, "blocked", "--by", "resource_username").code == 0
    assert people.calls[0].request.url.params["resource_username"] == "12345"
    assert writes(api)[-1].body["person_id"] == 7


def test_set_by_unknown_name_writes_nothing(run, api):
    mock_states(api)
    no_people(api)
    result = run("resource-state", "set", "ghost", 2, "blocked")
    assert result.code == 1 and "no user matches 'ghost'" in result.err and writes(api) == []


def test_set_by_a_name_two_readings_give_to_different_people_refuses(run, api):
    mock_states(api)
    api.get("/v1/users", params={"central_username": "dup"}).mock(return_value=reply(envelope([user(7, central_username="dup")])))
    api.get("/v1/users", params={"resource_username": "dup"}).mock(return_value=reply(envelope([
        user(8, resource_user_accounts=[{"resource_user_id": 1, "resource_id": 2, "resource_username": "dup"}])])))
    no_people(api)
    result = run("resource-state", "set", "dup", 2, "enabled")
    assert result.code == 1 and "2 users match 'dup'" in result.err and writes(api) == []


@pytest.mark.parametrize("argv", [("r2.test", "enabled"), ("--username", "a", 2, "enabled"), ("x", "y", "r2.test", "enabled")])
def test_set_usage_errors_send_nothing(run, api, argv):
    result = run("resource-state", "set", *argv)
    assert result.code == 2 and sent(api) == []


def sync_result(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    items = []
    counts = {"created": 0, "updated": 0, "unchanged": 0, "merged": 0, "cleared": 0, "disabled": 0, "errors": 0}
    for index, item in enumerate(body["items"]):
        name = item.get("resource_username", "")
        if name.startswith("bad"):
            counts["errors"] += 1
            items.append({"index": index, "person_id": None, "outcome": "error",
                          "error": {"code": "not_found", "field": "resource_username", "message": "Person not found for site."}})
        else:
            counts["updated"] += 1
            items.append({"index": index, "person_id": index + 1, "outcome": "updated"})
    return httpx.Response(200, json={"data": {"resource_id": 2, "resource_name": "r2.test", "dry_run": request.url.params.get("dry_run") == "true",
                                              "counts": counts, "items": items, "cleared": [], "disabled": []}})


def write_csv(tmp_path, rows, header="resource_username,resource_user_state,comment"):
    path = tmp_path / "states.csv"
    path.write_text(header + "\n" + "\n".join(rows) + "\n")
    return path


def sync_posts(api):
    return [w for w in writes(api) if w.path == "/v1/resource_user_states/sync"]


def merged_result(request: httpx.Request) -> httpx.Response:
    items = [
        {"index": 0, "person_id": 1234, "outcome": "merged"},
        {"index": 1, "person_id": 55, "outcome": "created"},
        {"index": 2, "person_id": 1234, "outcome": "updated"},
        {"index": 3, "person_id": 55, "outcome": "merged"},
        {"index": 4, "person_id": 77, "outcome": "updated"},
        {"index": 5, "person_id": 1234, "outcome": "merged"},
    ]
    counts = {"created": 1, "updated": 2, "unchanged": 0, "merged": 3, "cleared": 0, "disabled": 0, "errors": 0}
    return httpx.Response(200, json={"data": {"resource_id": 2, "resource_name": "r2.test", "dry_run": True, "counts": counts,
                                              "items": items, "cleared": [], "disabled": []}})


def test_sync_reports_each_merged_person_on_one_line_with_csv_line_numbers(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=merged_result)
    path = write_csv(tmp_path, ["a,disabled,", "b,enabled,", "c,enabled,", "d,blocked,", "e,enabled,", "f,suspended,"])
    result = run("resource-state", "sync", "r2.test", path, "-o", "json")
    assert result.code == 0
    notes = [line for line in result.err.splitlines() if line.startswith("lines ")]
    assert notes == [
        "lines 2, 4, 7 name person 1234; applied line 4 (enabled)",
        "lines 3, 5 name person 55; applied line 3 (enabled)",
    ]
    assert json.loads(result.out)["merged"] == 3


def test_sync_merge_notes_in_a_later_chunk_use_the_right_lines(run, api, tmp_path):
    def respond(request: httpx.Request) -> httpx.Response:
        items, seen = [], set()
        for index, item in enumerate(json.loads(request.content)["items"]):
            person = 9 if item["resource_username"].startswith("dup") else 100 + index
            items.append({"index": index, "person_id": person, "outcome": "merged" if person in seen else "unchanged"})
            seen.add(person)
        merged = sum(i["outcome"] == "merged" for i in items)
        counts = {"created": 0, "updated": 0, "unchanged": len(items) - merged, "merged": merged,
                  "cleared": 0, "disabled": 0, "errors": 0}
        return httpx.Response(200, json={"data": {"resource_id": 2, "resource_name": "r2.test", "dry_run": True,
                                                  "counts": counts, "items": items, "cleared": [], "disabled": []}})

    api.post("/v1/resource_user_states/sync").mock(side_effect=respond)
    rows = [f"u{i},enabled," for i in range(2000)] + ["dupA,enabled,", "dupB,disabled,"]
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows), "--max-request-bytes", 50_000)
    assert len(sync_posts(api)) > 1 and result.code == 0
    assert [line for line in result.err.splitlines() if line.startswith("lines ")] == [
        "lines 2002, 2003 name person 9; applied line 2002 (enabled)"]

def test_sync_defaults_to_a_dry_run_and_writes_nothing(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, ["alice,enabled,ok", "bob,disabled,"])
    result = run("resource-state", "sync", "r2.test", path, "-o", "json")
    assert result.code == 0
    posts = sync_posts(api)
    assert len(posts) == 1
    assert posts[0].query == {"dry_run": "true"}
    assert posts[0].body == {
        "resource_name": "r2.test",
        "items": [{"resource_username": "alice", "resource_user_state": "enabled", "comment": "ok"}, {"resource_username": "bob", "resource_user_state": "disabled"}],
    }
    assert "Idempotency-Key" not in posts[0].headers
    summary = json.loads(result.out)
    assert summary["dry_run"] is True and summary["updated"] == 2 and summary["items"] == 2
    assert "pass --apply" in result.err


def test_sync_apply_runs_the_dry_run_then_the_real_sync(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    result = run("resource-state", "sync", 2, write_csv(tmp_path, ["alice,enabled,"]), "--apply", "-o", "json")
    assert result.code == 0
    first, second = sync_posts(api)
    assert first.query == {"dry_run": "true"} and second.query.get("dry_run") != "true"
    assert first.body["resource_id"] == 2
    assert second.headers["Idempotency-Key"]
    assert json.loads(result.out)["dry_run"] is False


def test_sync_sends_the_whole_file_in_one_request_by_default(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, [f"u{i},enabled," for i in range(4500)])
    assert run("resource-state", "sync", "r2.test", path, "--missing", "clear").code == 0
    assert [len(p.body["items"]) for p in sync_posts(api)] == [4500]


def body_sizes(api):
    return [len(c.request.content) for c in api.calls if c.request.url.path == "/v1/resource_user_states/sync"]


def test_sync_sends_20_000_rows_in_one_request_and_splits_one_more(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    rows = [f"user{i:06d},enabled,a comment" for i in range(20_001)]
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows[:20_000]), "-o", "json")
    assert result.code == 0 and "requests" not in result.err
    assert [len(p.body["items"]) for p in sync_posts(api)] == [20_000] and max(body_sizes(api)) > 1_000_000
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows), "-o", "json")
    assert result.code == 0 and "in 2 requests" in result.err and "later request's row wins" in result.err
    assert [len(p.body["items"]) for p in sync_posts(api)] == [20_000, 20_000, 1]


def test_sync_missing_takes_20_000_rows_and_refuses_one_more(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    rows = [f"user{i:06d},enabled," for i in range(20_001)]
    assert run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows[:20_000]), "--missing", "disable").code == 0
    assert len(sync_posts(api)) == 1
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows), "--missing", "disable")
    assert result.code == 2 and "20,001 rows need 2 requests of at most 20,000 items" in result.err and len(sync_posts(api)) == 1


def test_sync_requests_with_non_ascii_rows_stay_under_the_limit(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = tmp_path / "wide.csv"
    rows = [f"u{i},enabled,{'é漢😀' * (i % 40)}" for i in range(3000)]
    path.write_text("resource_username,resource_user_state,comment\n" + "\n".join(rows) + "\n", encoding="utf-8")
    assert run("resource-state", "sync", "r2.test", path, "--max-request-bytes", 50_000).code == 0
    assert len(body_sizes(api)) > 1 and max(body_sizes(api)) <= 50_000
    assert sum(len(p.body["items"]) for p in sync_posts(api)) == 3000


def test_sync_from_stdin_leaves_stdin_open(run, api, tmp_path, monkeypatch):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    feed(tmp_path, monkeypatch, "stdin", b"resource_username,resource_user_state\nalice,enabled\n")
    assert run("resource-state", "sync", "r2.test", "-").code == 0
    import sys
    assert not sys.stdin.closed and sys.stdin.read() == ""


def test_sync_max_request_bytes_splits_requests_and_apply_repeats_them(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, [f"u{i},enabled," for i in range(4500)])
    result = run("resource-state", "sync", "r2.test", path, "--apply", "--max-request-bytes", 100_000, "-o", "json")
    assert result.code == 0
    posts = sync_posts(api)
    half = len(posts) // 2
    assert half >= 3 and max(body_sizes(api)) <= 100_000
    assert [p.query.get("dry_run") == "true" for p in posts] == [True] * half + [False] * half
    assert [p.body["items"] for p in posts[:half]] == [p.body["items"] for p in posts[half:]]
    assert json.loads(result.out)["updated"] == 4500


def test_sync_item_errors_report_csv_line_numbers_and_exit_1(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, ["alice,enabled,", "bad1,enabled,", "carol,enabled,", "bad2,disabled,"])
    result = run("resource-state", "sync", "r2.test", path, "--apply", "-o", "json")
    assert result.code == 1
    assert "line 3: not_found resource_username: Person not found for site." in result.err
    assert "line 5: not_found" in result.err
    assert json.loads(result.out)["errors"] == 2


def test_sync_errors_in_a_later_chunk_use_the_right_line(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    rows = [f"u{i},enabled," for i in range(2000)] + ["bad,enabled,"]
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, rows), "--max-request-bytes", 50_000)
    assert len(sync_posts(api)) > 1
    assert result.code == 1 and "line 2002:" in result.err


def test_sync_missing_clear_is_sent_and_refused_beyond_one_request(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    assert run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), "--missing", "clear").code == 0
    assert sync_posts(api)[0].body["missing"] == "clear" and "missing_comment" not in sync_posts(api)[0].body
    before = len(sync_posts(api))
    big = write_csv(tmp_path, [f"u{i},enabled," for i in range(2001)])
    result = run("resource-state", "sync", "r2.test", big, "--missing", "clear", "--max-request-bytes", 50_000)
    assert result.code == 2 and "at most 20,000 items and 50,000 bytes" in result.err and len(sync_posts(api)) == before


PEOPLE = [
    {"person_id": 41, "resource_user_state_id": 9, "previous_state": "enabled", "rp_person_ids": ["A-000041P"]},
    {"person_id": 42, "resource_user_state_id": 10, "previous_state": "enabled", "rp_person_ids": None},
]


def missing_result(request: httpx.Request) -> httpx.Response:
    sent_body = json.loads(request.content)
    data = json.loads(sync_result(request).content)["data"]
    people = PEOPLE if request.url.params.get("dry_run") == "true" else PEOPLE[:1]
    key = {"clear": "cleared", "disable": "disabled"}.get(sent_body.get("missing"))
    if key:
        data["counts"][key] = len(people)
        data[key] = people
    return httpx.Response(200, json={"data": data})


def test_sync_missing_disable_is_sent_with_its_comment(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    csv_path = write_csv(tmp_path, ["a,enabled,"])
    assert run("resource-state", "sync", "r2.test", csv_path, "--missing", "disable").code == 0
    assert sync_posts(api)[0].body["missing"] == "disable" and "missing_comment" not in sync_posts(api)[0].body
    run("resource-state", "sync", "r2.test", csv_path, "--missing", "disable", "--missing-comment", "not in the 2026-12 list")
    assert sync_posts(api)[1].body["missing_comment"] == "not in the 2026-12 list"
    run("resource-state", "sync", "r2.test", csv_path, "--missing", "disable", "--missing-comment", "")
    assert "missing_comment" not in sync_posts(api)[2].body


def test_sync_counts_the_missing_policy_toward_the_request_size(run, api, tmp_path):
    from rpapi_cli.commands.resource_state import Row, chunks, missing_policy

    rows = [Row(line=i, item={"resource_username": f"u{i:03d}", "resource_user_state": "enabled"}) for i in range(40)]
    policy = missing_policy("disable", "x" * 500)
    limit = 3056
    for batch in chunks(rows, limit, policy):
        body = {"resource_name": "r2.test", **policy.body, "items": [row.item for row in batch]}
        assert len(json.dumps(body)) <= limit


@pytest.mark.parametrize("args", [("--missing", "delete"), ("--missing", "clear", "--missing-comment", "x"), ("--missing-comment", "x")])
def test_sync_bad_missing_options_are_usage_errors(run, api, tmp_path, args):
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), *args)
    assert result.code == 2 and sync_posts(api) == []


def test_sync_missing_comment_needs_missing_disable(run, api, tmp_path):
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), "--missing", "clear", "--missing-comment", "x")
    assert "--missing disable" in result.err


def test_sync_missing_disable_is_refused_beyond_one_request(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    big = write_csv(tmp_path, [f"u{i},enabled," for i in range(2001)])
    result = run("resource-state", "sync", "r2.test", big, "--missing", "disable", "--max-request-bytes", 50_000)
    assert result.code == 2 and "--missing disable needs the whole list in one request" in result.err
    assert "at most 20,000 items and 50,000 bytes" in result.err and sync_posts(api) == []


@pytest.mark.parametrize("value,key,would,done", [("disable", "disabled", "would disable", "disabled"), ("clear", "cleared", "would clear", "cleared")])
def test_sync_lists_the_affected_people_and_their_count(run, api, tmp_path, value, key, would, done):
    api.post("/v1/resource_user_states/sync").mock(side_effect=missing_result)
    args = ("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), "--missing", value)
    dry = run(*args)
    assert dry.code == 0 and f"{key:<14} 2" in dry.out
    assert f"{would} person_id=41 (A-000041P): was enabled" in dry.err and f"{would} person_id=42: was enabled" in dry.err
    applied = run(*args, "--apply")
    assert f"{key:<14} 1" in applied.out and f"\n{done} person_id=41 (A-000041P): was enabled" in "\n" + applied.err
    assert "person_id=42" not in applied.err and applied.err.count("person_id=41") == 1
    assert f"dry run: created=0 updated=1 unchanged=0 merged=0 cleared={2 if key == 'cleared' else 0} disabled={2 if key == 'disabled' else 0} errors=0" in applied.err


def test_sync_apply_still_writes_after_item_errors_and_exits_1(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, ["a,enabled,", "bad,enabled,"])
    result = run("resource-state", "sync", "r2.test", path, "--apply")
    assert result.code == 1 and "line 3:" in result.err
    assert [p.query.get("dry_run") for p in sync_posts(api)] == ["true", "false"]


@pytest.mark.parametrize("option,args", [("--missing disable", ("--missing", "disable")), ("--missing clear", ("--missing", "clear"))])
def test_sync_prints_why_the_missing_policy_changed_nothing(run, api, tmp_path, option, args):
    def skipped(request):
        data = json.loads(sync_result(request).content)["data"]
        return httpx.Response(200, json={"data": {**data, "missing_skipped_reason": "an item's person could not be identified"}})

    api.post("/v1/resource_user_states/sync").mock(side_effect=skipped)
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), *args)
    assert f"{option} changed nothing: an item's person could not be identified" in result.err


@pytest.mark.parametrize("value", [10, 20_480_001])
def test_sync_max_request_bytes_out_of_range_is_a_usage_error(run, api, tmp_path, value):
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), "--max-request-bytes", value)
    assert result.code == 2 and sync_posts(api) == []


def test_sync_too_large_for_the_server_says_to_lower_max_request_bytes(run, api, tmp_path):
    nginx = httpx.Response(413, text="<html><head><title>413 Request Entity Too Large</title></head></html>", headers={"content-type": "text/html"})
    api.post("/v1/resource_user_states/sync").mock(return_value=nginx)
    result = run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]), "--apply")
    assert result.code == 2 and "pass a smaller --max-request-bytes" in result.err
    assert all(p.query.get("dry_run") == "true" for p in sync_posts(api))


def feed(tmp_path, monkeypatch, source, content):
    """Give the CSV bytes as a file path or on a byte-level stdin, as a shell redirect would."""
    if source == "stdin":
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(content), encoding="ascii", errors="surrogateescape"))
        return "-"
    path = tmp_path / "in.csv"
    path.write_bytes(content)
    return path


@pytest.mark.parametrize("source", ["file", "stdin"])
@pytest.mark.parametrize("header", ['resource_username,resource_user_state', '"resource_username","resource_user_state"'])
def test_sync_reads_a_csv_saved_with_a_byte_order_mark(run, api, tmp_path, monkeypatch, source, header):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    target = feed(tmp_path, monkeypatch, source, f"{header}\nalice,enabled\n".encode("utf-8-sig"))
    assert run("resource-state", "sync", "r2.test", target).code == 0
    assert sync_posts(api)[0].body["items"] == [{"resource_username": "alice", "resource_user_state": "enabled"}]


@pytest.mark.parametrize("source", ["file", "stdin"])
@pytest.mark.parametrize("content, message", [
    ("resource_username,resource_user_state,comment\nalice,enabled,café\n".encode("latin-1"), "not UTF-8"),
    (b"resource_username,resource_user_state\nal\x00ice,enabled\n", "NUL"),
])
def test_sync_unreadable_files_are_one_line_errors(run, api, tmp_path, monkeypatch, source, content, message):
    result = run("resource-state", "sync", "r2.test", feed(tmp_path, monkeypatch, source, content))
    assert result.code == 2 and message in result.err and "Traceback" not in result.err and sync_posts(api) == []


def test_sync_without_missing_does_not_send_it(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    run("resource-state", "sync", "r2.test", write_csv(tmp_path, ["a,enabled,"]))
    assert "missing" not in sync_posts(api)[0].body


def test_sync_accepts_person_id_and_rp_person_id_columns(run, api, tmp_path):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    path = write_csv(tmp_path, ["7,enabled", "L8,blocked"], header="person_id,resource_user_state")
    path.write_text("person_id,rp_person_id,resource_user_state\n7,,enabled\n,L8,blocked\n")
    assert run("resource-state", "sync", "r2.test", path).code == 0
    assert sync_posts(api)[0].body["items"] == [
        {"person_id": 7, "resource_user_state": "enabled"}, {"rp_person_id": "L8", "resource_user_state": "blocked"}]


def test_sync_reads_stdin(run, api, monkeypatch):
    api.post("/v1/resource_user_states/sync").mock(side_effect=sync_result)
    monkeypatch.setattr("sys.stdin", io.StringIO("resource_username,resource_user_state\nalice,enabled\n"))
    assert run("resource-state", "sync", "r2.test", "-").code == 0
    assert sync_posts(api)[0].body["items"][0]["resource_username"] == "alice"


@pytest.mark.parametrize("content, message", [
    ("resource_username,comment\na,x\n", "header must have"),
    ("resource_username,resource_user_state\na,enabled\n,disabled\n", "line 3: give exactly one"),
    ("resource_username,person_id,resource_user_state\na,5,enabled\n", "line 2: give exactly one"),
    ("resource_username,resource_user_state\na,\n", "line 2: resource_user_state is empty"),
    ("person_id,resource_user_state\nabc,enabled\n", "line 2: person_id must be a number"),
    ("resource_username,resource_user_state\n", "no rows"),
])
def test_sync_validates_the_file_before_any_request(run, api, tmp_path, content, message):
    path = tmp_path / "bad.csv"
    path.write_text(content)
    result = run("resource-state", "sync", "r2.test", path, "--apply")
    assert result.code == 2 and message in result.err
    assert sent(api) == []


def test_sync_missing_file_is_a_usage_error(run, api, tmp_path):
    result = run("resource-state", "sync", "r2.test", tmp_path / "nope.csv")
    assert result.code == 2 and "cannot read" in result.err and sent(api) == []


def test_sync_api_failure_maps_to_exit_1(run, api, tmp_path):
    from .conftest import error_body

    api.post("/v1/resource_user_states/sync").mock(return_value=error_body("not_found", "No such resource.", 404))
    result = run("resource-state", "sync", "nope.test", write_csv(tmp_path, ["a,enabled,"]), "--apply")
    assert result.code == 1 and "not_found" in result.err
    assert len(sync_posts(api)) == 1
