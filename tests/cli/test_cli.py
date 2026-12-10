import json

import pytest

from .conftest import KEY, envelope, error_body, reply, sent, user


def test_help_works_without_credentials(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    for argv in (["--help"], ["list", "--help"], ["list", "allocations", "--help"], ["get", "users", "--help"]):
        result = run(*argv)
        assert result.code == 0, argv
        assert "usage:" in result.out


def test_list_catalog_without_name(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    result = run("list", "-o", "json")
    assert result.code == 0
    names = {row["name"] for row in json.loads(result.out)}
    assert {"users", "users.maps", "tasks.unmapped_users", "projects.map"} <= names


def test_list_sends_filters_and_default_page(run, api):
    route = api.get("/v1/allocations").mock(return_value=reply(envelope([])))
    result = run("list", "allocations", "--resource-name", "bridges2-rm.psc.xsede.org", "--is-current", "--rp-state", "pending")
    assert result.code == 0
    query = sent(api)[0].query
    assert query == {"limit": "100", "resource_name": "bridges2-rm.psc.xsede.org", "is_current": "true", "rp_state": "pending"}


def test_negated_bool_and_relative_dates(run, api):
    from datetime import date, timedelta

    api.get("/v1/allocations").mock(return_value=reply(envelope([])))
    run("list", "allocations", "--no-is-current", "--end-before", "+30d", "--start-after=-7d")
    query = sent(api)[0].query
    assert query["is_current"] == "false"
    assert query["end_before"] == (date.today() + timedelta(days=30)).isoformat()
    assert query["start_after"] == (date.today() - timedelta(days=7)).isoformat()
    run("list", "allocations", "--end-after", "today")
    assert sent(api)[1].query["end_after"] == date.today().isoformat()


def test_iso_date_passes_through_and_bad_date_is_usage_error(run, api):
    api.get("/v1/allocations").mock(return_value=reply(envelope([])))
    run("list", "allocations", "--end-before", "2027-01-31")
    assert sent(api)[0].query["end_before"] == "2027-01-31"
    result = run("list", "allocations", "--end-before", "soon")
    assert result.code == 2 and "YYYY-MM-DD" in result.err


def test_choices_come_from_the_sdk(run):
    result = run("list", "users", "--rp-state", "nonsense")
    assert result.code == 2
    assert "normal" in result.err


def test_path_params_and_nested_namespace(run, api):
    api.get("/v1/users/42/maps").mock(return_value=reply(envelope([{"people_map_id": 7, "person_id": 42, "rp_person_id": "x", "is_primary": True}])))
    result = run("list", "users.maps", "42")
    assert result.code == 0
    assert "x" in result.out
    assert sent(api)[0].path == "/v1/users/42/maps"


def test_paging_hint_and_total_go_to_stderr(run, api):
    api.get("/v1/users").mock(return_value=reply(envelope([user(1), user(2)], has_more=True, total=57)))
    result = run("list", "users", "--limit", "2", "--total")
    assert sent(api)[0].query["limit"] == "2" and sent(api)[0].query["include_total"] == "true"
    assert "total: 57" in result.err and "--all" in result.err
    assert "total" not in result.out and "--all" not in result.out


def test_all_follows_next_links_and_streams_jsonl(run, api):
    api.get("/v1/users", params={"offset": "2"}).mock(return_value=reply(envelope([user(3)], offset=2)))
    api.get("/v1/users").mock(
        return_value=reply(envelope([user(1), user(2)], has_more=True, next_link=f"/v1/users?limit=2&offset=2"))
    )
    api.get("/v1/me").mock(return_value=reply({"data": {"site_name": "S", "organization_id": 1, "organization_name": "O", "api_version": "0.1.0",
        "capabilities": {k: True for k in ("view_tasks", "view_notifications", "acknowledge_notifications", "edit_user_mappings", "edit_project_mappings",
        "record_usernames", "update_user_rp_state", "update_resource_user_state", "update_project_account_state", "update_project_account_user_state", "update_action_resource_state")},
        "pagination": {}}}))
    result = run("list", "users", "--all", "--limit", "2", "-o", "jsonl")
    assert result.code == 0
    assert [json.loads(line)["person_id"] for line in result.out.splitlines()] == [1, 2, 3]


def test_get_with_include_flags_prints_detail(run, api):
    api.get("/v1/users/2").mock(return_value=reply({"data": user(2)}))
    result = run("get", "users", 2, "--resource-user-accounts")
    assert result.code == 0
    assert sent(api)[0].query == {"resource_user_accounts": "true"}
    assert "central_username" in result.out and "user2" in result.out


def test_get_with_two_path_params(run, api):
    api.get("/v1/users/42/map/7").mock(return_value=reply({"data": {"people_map_id": 7, "person_id": 42, "rp_person_id": "x", "is_primary": True}}))
    result = run("get", "users.maps", 42, 7, "-o", "json")
    assert json.loads(result.out)["people_map_id"] == 7


def test_global_options_work_before_and_after_the_subcommand(run, api):
    api.get("/v1/users").mock(return_value=reply(envelope([user(1)])))
    before = run("-o", "json", "list", "users")
    after = run("list", "users", "-o", "json")
    assert before.out == after.out and json.loads(before.out)[0]["person_id"] == 1


@pytest.mark.parametrize(
    "status, code, expected_exit",
    [(404, "not_found", 1), (409, "write_revision_conflict", 1), (422, "validation_error", 1), (401, "invalid_credentials", 2), (403, "site_forbidden", 2)],
)
def test_api_errors_map_to_one_line_and_exit_code(run, api, status, code, expected_exit):
    api.get("/v1/users/9").mock(return_value=error_body(code, "Nope.", status))
    result = run("get", "users", 9)
    assert result.code == expected_exit
    assert result.err.splitlines()[0] == f"error: {code}: Nope. (request req-1)"
    assert "Traceback" not in result.err and result.out == ""


def test_field_errors_print_one_per_line(run, api):
    fields = [{"location": ["query", "sort_by"], "code": "invalid_sort_key", "message": "Choose one of the documented values."}]
    api.get("/v1/users").mock(return_value=error_body("validation_error", "Invalid request.", 422, fields))
    result = run("list", "users")
    assert result.code == 1
    assert "  query.sort_by: Choose one of the documented values. (invalid_sort_key)" in result.err


def test_server_error_is_exit_1_without_traceback(run, api):
    api.get("/v1/users/1").mock(return_value=error_body("internal_error", "Boom.", 500))
    result = run("get", "users", 1)
    assert result.code == 1 and "Traceback" not in result.err
