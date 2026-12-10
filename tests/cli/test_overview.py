import json

from .conftest import envelope, reply, sent

CAPABILITIES = {name: True for name in (
    "view_tasks", "view_notifications", "acknowledge_notifications", "edit_user_mappings", "edit_project_mappings", "record_usernames",
    "update_user_rp_state", "update_resource_user_state", "update_project_account_state", "update_project_account_user_state", "update_action_resource_state",
)}
CAPABILITIES["edit_project_mappings"] = False


RESOURCE = {"resource_id": 1, "resource_name": "r1.test", "cider_resource_id": "c1", "is_active": True,
            "activation_start_date": "2020-01-01", "activation_end_date": None, "billable_unit_type": "SU"}


def mock_me(api):
    api.get("/v1/me").mock(return_value=reply({"data": {
        "site_name": "PSC", "organization_id": 848, "organization_name": "Pittsburgh", "notification_process": "RP API",
        "api_version": "0.1.0", "key_access": "full", "capabilities": CAPABILITIES, "pagination": {"/v1/actions": {"default": 100, "maximum": 1000}},
    }}))


def mock_queues(api, tasks=(), notifications=()):
    mock_me(api)
    api.get("/v1/tasks/todo").mock(return_value=reply(envelope([{"task": n, "path": f"/v1/tasks/{n}", "count": c} for n, c in tasks])))
    api.get("/v1/notifications/summary").mock(
        return_value=reply(envelope([{"notification": n, "path": f"/v1/notifications/{n}", "count": c} for n, c in notifications]))
    )


def test_help_without_credentials(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    for argv in (["whoami", "--help"], ["status", "--help"]):
        result = run(*argv)
        assert result.code == 0 and "usage:" in result.out


def test_whoami_json_has_site_resources_and_capabilities_without_pagination_map(run, api):
    mock_me(api)
    api.get("/v1/resources").mock(return_value=reply(envelope([RESOURCE])))
    result = run("whoami", "-o", "json")
    record = json.loads(result.out)
    assert result.code == 0
    assert record["site_name"] == "PSC" and record["resources"][0]["resource_name"] == "r1.test"
    assert record["capabilities"]["edit_project_mappings"] is False
    assert "pagination" not in record


def test_whoami_table_lists_each_capability_and_resource(run, api):
    mock_me(api)
    api.get("/v1/resources").mock(return_value=reply(envelope([RESOURCE])))
    out = run("whoami").out
    assert "Pittsburgh" in out and "r1.test" in out
    assert "edit_project_mappings" in out and "false" in out


def test_status_lists_every_known_queue_with_zero_for_absent_ones(run, api):
    mock_queues(api, tasks=[("unmapped_users", 21)], notifications=[("modified_users", 5)])
    result = run("status", "-o", "json")
    rows = {(r["kind"], r["queue"]): r["count"] for r in json.loads(result.out)}
    assert result.code == 0
    assert rows[("task", "unmapped_users")] == 21 and rows[("notification", "modified_users")] == 5
    assert rows[("task", "new_actions")] == 0 and rows[("notification", "merged_users")] == 0
    assert ("task", "exceptions") in rows


def test_status_check_exits_1_and_prints_when_work_waits(run, api):
    mock_queues(api, tasks=[("new_actions", 2)])
    result = run("status", "--check")
    assert result.code == 1
    assert "new_actions" in result.out


def test_status_check_counts_notifications_too(run, api):
    mock_queues(api, notifications=[("suspended_users", 1)])
    assert run("status", "--check").code == 1


def test_status_check_is_silent_with_exit_0_when_nothing_waits(run, api):
    mock_queues(api)
    result = run("status", "--check")
    assert (result.code, result.out, result.err) == (0, "", "")


def test_status_check_tasks_only_ignores_notifications(run, api):
    mock_queues(api, notifications=[("modified_users", 58_000)])
    result = run("status", "--check", "--tasks-only")
    assert (result.code, result.out) == (0, "")
    assert not any(s.path.startswith("/v1/notifications") for s in sent(api))
    mock_queues(api, tasks=[("new_actions", 2)], notifications=[("modified_users", 5)])
    result = run("status", "--check", "--tasks-only")
    assert result.code == 1 and "new_actions" in result.out and "modified_users" not in result.out


def test_status_without_check_exits_0_even_when_work_waits(run, api):
    mock_queues(api, tasks=[("new_actions", 2)])
    assert run("status").code == 0
    assert all(s.method == "GET" for s in sent(api))
