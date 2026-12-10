import json

from .conftest import envelope, reply, sent, user


def detail(person_id=2, **extra):
    return {"data": user(person_id, **extra, resource_user_accounts=[
        {"resource_user_id": 9, "resource_id": 5, "resource_name": "r5.test", "resource_username": "jdoe5"},
    ], resource_user_states=[
        {"resource_user_state_id": 3, "resource_id": 5, "resource_name": "r5.test", "resource_user_state": "blocked", "comment": "abuse", "updated_at": "2026-01-02T03:04:05Z"},
        {"resource_user_state_id": 4, "resource_id": 6, "resource_name": "r6.test", "resource_user_state": "enabled", "comment": None, "updated_at": "2026-01-02T03:04:05Z"},
    ], project_account_users=[
        {"project_account_user_id": 1, "grant_number": "ABC123", "rp_project_id": "ABC123P", "resource_name": "r5.test", "role_type": "user",
         "central_state": "active", "rp_state": "disabled", "is_removed": False},
    ], is_suspended_centrally=True, organization={"id": 1, "name": "Univ X", "country": None, "state": None})}


def test_help_without_credentials(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    for argv in (["user", "show", "--help"], ["project", "show", "--help"]):
        result = run(*argv)
        assert result.code == 0 and "usage:" in result.out


def test_numeric_user_goes_straight_to_get_with_includes(run, api):
    api.get("/v1/users/2").mock(return_value=reply(detail()))
    result = run("user", "show", 2)
    assert result.code == 0
    request = sent(api)
    assert [s.path for s in request] == ["/v1/users/2"]
    assert request[0].query == {"resource_user_accounts": "true", "resource_user_states": "true", "project_account_users": "true"}
    out = result.out
    flat = " ".join(out.split())
    assert "Kim Olsen" in out and "Univ X" in out and "suspended_centrally true" in flat
    assert "r5.test jdoe5 blocked abuse" in flat
    assert "blocked" in out and "abuse" in out and "r6.test" in out
    assert "ABC123" in out and "disabled" in out


def test_user_show_json_is_the_full_record(run, api):
    api.get("/v1/users/2").mock(return_value=reply(detail()))
    record = json.loads(run("user", "show", 2, "-o", "json").out)
    assert record["resource_user_states"][0]["comment"] == "abuse"
    assert record["person_id"] == 2


def test_username_is_searched_by_every_reading_then_gets(run, api):
    api.get("/v1/users", params={"central_username": "user7"}).mock(return_value=reply(envelope([user(7)])))
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    api.get("/v1/users/7").mock(return_value=reply(detail(7)))
    result = run("user", "show", "user7")
    assert result.code == 0
    first = sent(api)[0]
    assert first.query["central_username"] == "user7" and first.query["limit"] == "20"
    assert [s.path for s in sent(api)] == ["/v1/users"] * 3 + ["/v1/users/7"]
    assert [next(k for k in ("central_username", "resource_username", "rp_person_id") if k in s.query) for s in sent(api)[:3]] == [
        "central_username", "resource_username", "rp_person_id"]
    assert "user7: user 7 (Kim Olsen, user7) by central_username" in result.err
    assert "user 7" not in result.out


def test_email_is_recognised_by_the_at_sign(run, api):
    api.get("/v1/users", params={"email": "a@b.edu"}).mock(return_value=reply(envelope([user(8, email="a@b.edu")])))
    api.get("/v1/users/8").mock(return_value=reply(detail(8)))
    assert run("user", "show", "a@b.edu").code == 0
    assert "central_username" not in sent(api)[0].query


def test_resource_username_is_found_when_the_other_readings_find_nothing(run, api):
    api.get("/v1/users", params={"resource_username": "jdoe5"}).mock(
        return_value=reply(envelope([detail(9)["data"]]))
    )
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    api.get("/v1/users/9").mock(return_value=reply(detail(9)))
    result = run("user", "show", "jdoe5")
    assert result.code == 0 and "by resource_username" in result.err
    assert sent(api)[1].query["resource_username"] == "jdoe5"


def test_one_name_for_two_people_by_different_readings_is_ambiguous(run, api):
    api.get("/v1/users", params={"central_username": "jdoe"}).mock(return_value=reply(envelope([user(1, central_username="jdoe")])))
    api.get("/v1/users", params={"resource_username": "jdoe"}).mock(return_value=reply(envelope([
        user(2, resource_user_accounts=[{"resource_user_id": 9, "resource_id": 5, "resource_username": "jdoe"}])])))
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    result = run("user", "show", "jdoe")
    assert result.code == 1
    assert "person_id 1 by central_username" in result.err and "person_id 2 by resource_username" in result.err
    assert "user1" in result.out and "user2" in result.out
    assert not [s for s in sent(api) if s.path == "/v1/users/1"]


def test_one_person_found_by_two_readings_is_not_ambiguous(run, api):
    same_person = user(1, central_username="jdoe", resource_user_accounts=[{"resource_user_id": 9, "resource_id": 5, "resource_username": "jdoe"}])
    api.get("/v1/users", params={"central_username": "jdoe"}).mock(return_value=reply(envelope([same_person])))
    api.get("/v1/users", params={"resource_username": "jdoe"}).mock(return_value=reply(envelope([same_person])))
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    api.get("/v1/users/1").mock(return_value=reply(detail(1)))
    assert run("user", "show", "jdoe").code == 0


def test_by_forces_one_strategy(run, api):
    api.get("/v1/users", params={"rp_person_id": "L9"}).mock(return_value=reply(envelope([user(9)])))
    api.get("/v1/users/9").mock(return_value=reply(detail(9)))
    assert run("user", "show", "L9", "--by", "rp_person_id").code == 0
    assert len([s for s in sent(api) if s.path == "/v1/users"]) == 1


def test_digits_can_be_forced_to_a_username(run, api):
    api.get("/v1/users", params={"central_username": "12345"}).mock(return_value=reply(envelope([user(1, central_username="12345")])))
    api.get("/v1/users/1").mock(return_value=reply(detail(1)))
    assert run("user", "show", "12345", "--by", "central_username").code == 0


def test_ambiguous_match_lists_candidates_and_exits_1(run, api):
    api.get("/v1/users").mock(return_value=reply(envelope([user(1, last_name="Smith"), user(2, last_name="Smyth")])))
    result = run("user", "show", "user", "--by", "central_username")
    assert result.code == 1
    assert "user1" in result.out and "user2" in result.out
    assert "2 users match" in result.err
    assert [s.path for s in sent(api)] == ["/v1/users"]


def test_no_match_exits_1_with_message(run, api):
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    result = run("user", "show", "nobody")
    assert result.code == 1 and "no user matches 'nobody'" in result.err and result.out == ""


def test_unknown_person_id_is_the_api_404(run, api):
    from .conftest import error_body

    api.get("/v1/users/99").mock(return_value=error_body("not_found", "No such user.", 404))
    result = run("user", "show", 99)
    assert result.code == 1 and "not_found" in result.err


PROJECT = {"data": {
    "project_id": 2, "notification_version": 4, "grant_number": "ABC240001", "title": "Demo", "grant_type": "Science Gateway",
    "rp_project_id": None,
    "pi": {"person_id": 17, "central_username": "pi17", "first_name": "Phil", "last_name": "M", "email": "pi@x.edu", "rp_person_ids": []},
    "project_users": [{"person_id": i, "project_user_id": i, "role_type": role, "first_name": "a", "last_name": "b"}
                      for i, role in enumerate(["pi", "user", "user"], 1)],
    "project_accounts": [{
        "resource_id": 5, "resource_name": "r5.test", "project_account_id": 40, "central_state": "active", "rp_state": "active",
        "current_allocation": 1000.0, "total_charged": 250.5, "balance": 749.5, "end_date": "2027-01-31",
        "allocations": [
            {"allocation_id": 1, "request_id": 1, "initial_end_date": "2026-01-31", "initial_allocation": 500.0, "central_state": "inactive", "start_date": "2025-01-01", "end_date": "2026-01-31", "current_allocation": 500.0, "charged_amount": 500.0, "is_current": False},
            {"allocation_id": 2, "request_id": 2, "initial_end_date": "2027-01-31", "initial_allocation": 1000.0, "central_state": "active", "start_date": "2026-02-01", "end_date": "2027-01-31", "current_allocation": 1000.0, "charged_amount": 250.5, "is_current": True},
        ],
    }],
}}


def test_project_by_grant_number_shows_accounts_latest_allocations_and_roster(run, api):
    api.get("/v1/projects", params={"grant_number": "ABC240001"}).mock(return_value=reply(envelope([PROJECT["data"]])))
    api.get("/v1/projects").mock(return_value=reply(envelope([])))
    api.get("/v1/projects/2").mock(return_value=reply(PROJECT))
    result = run("project", "show", "ABC240001")
    assert result.code == 0
    assert sent(api)[-1].query == {"project_accounts": "true", "allocations": "true", "project_users": "true"}
    out = result.out
    assert "Phil M (pi17, pi@x.edu)" in out
    assert "rp_project_id" in out and "unmapped" in out
    assert "3 (1 pi, 2 user)" in out
    lines = [line.split() for line in out.splitlines()]
    current = [words for words in lines if words[:2] == ["r5.test", "2"]]
    assert current and current[0][-1] == "749.5"
    assert not [words for words in lines if words[:2] == ["r5.test", "1"]]


def test_project_numeric_id_skips_the_search(run, api):
    api.get("/v1/projects/2").mock(return_value=reply(PROJECT))
    assert run("project", "show", 2).code == 0
    assert [s.path for s in sent(api)] == ["/v1/projects/2"]


def test_project_is_found_by_rp_project_id_when_the_grant_number_misses(run, api):
    api.get("/v1/projects", params={"rp_project_id": "XYZP"}).mock(return_value=reply(envelope([{**PROJECT["data"], "rp_project_id": "XYZP"}])))
    api.get("/v1/projects").mock(return_value=reply(envelope([])))
    api.get("/v1/projects/2").mock(return_value=reply(PROJECT))
    assert run("project", "show", "XYZP").code == 0


def test_project_json_is_the_full_record_and_no_match_exits_1(run, api):
    api.get("/v1/projects/2").mock(return_value=reply(PROJECT))
    assert json.loads(run("project", "show", 2, "-o", "json").out)["project_accounts"][0]["allocations"][1]["allocation_id"] == 2
    api.get("/v1/projects").mock(return_value=reply(envelope([])))
    result = run("project", "show", "NOPE1")
    assert result.code == 1 and "no project matches" in result.err
