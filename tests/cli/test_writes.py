import io
import json

import pytest

from .conftest import error_body, reply, sent, user, writes


def detail(data, revision="r1-read"):
    return reply({"data": data, "meta": {"write_revision": revision}})


def mock_account(api, state="active", revision="r1-acct"):
    api.get("/v1/project_accounts/4021").mock(return_value=detail({"project_account_id": 4021, "rp_state": state}, revision))
    return api.patch("/v1/project_accounts/4021").mock(return_value=reply({"data": {"project_account_id": 4021, "rp_state": "inactive"}}))


def test_help_without_credentials(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    for argv in (["set", "--help"], ["set", "account", "--help"], ["map", "user", "--help"], ["username", "add", "--help"],
                 ["username", "rm", "--help"], ["ack", "--help"]):
        result = run(*argv)
        assert result.code == 0 and "usage:" in result.out, argv


def test_set_account_reads_then_patches_with_the_read_revision_and_a_fresh_key(run, api):
    mock_account(api)
    result = run("set", "account", 4021, "inactive", "--operation", "deactivate", "--reason", "ended")
    assert result.code == 0
    assert result.err.splitlines()[0] == "account 4021: active -> inactive (rp_operation=deactivate, reason=ended)"
    get, patch = sent(api)
    assert (get.method, get.path) == ("GET", "/v1/project_accounts/4021")
    assert (patch.method, patch.path) == ("PATCH", "/v1/project_accounts/4021")
    assert patch.body == {"rp_state": "inactive", "rp_operation": "deactivate", "reason": "ended"}
    assert patch.headers["Expected-Revision"] == "r1-acct"
    assert len(patch.headers["Idempotency-Key"]) >= 16
    assert "4021" in result.out


def test_each_set_has_its_own_idempotency_key(run, api):
    mock_account(api)
    run("set", "account", 4021, "inactive")
    run("set", "account", 4021, "inactive")
    keys = [w.headers["Idempotency-Key"] for w in writes(api)]
    assert len(set(keys)) == 2


def test_set_only_sends_options_that_were_given(run, api):
    mock_account(api)
    run("set", "account", 4021, "on-hold")
    assert writes(api)[0].body == {"rp_state": "on-hold"}


def test_set_dry_run_sends_no_patch(run, api):
    route = mock_account(api)
    result = run("set", "account", 4021, "inactive", "--dry-run")
    assert result.code == 0
    assert "account 4021: active -> inactive" in result.err and "dry run" in result.err
    assert writes(api) == [] and not route.called


def test_set_state_choices_come_from_the_sdk_and_are_per_kind(run):
    assert run("set", "account", 1, "provisioned").code == 2
    assert run("set", "user", 1, "inactive").code == 2
    assert run("set", "account", 1, "inactive", "--username", "x").code == 2


def test_set_user_membership_and_action(run, api):
    api.get("/v1/users/2").mock(return_value=detail(user(2, rp_state="normal"), "r1-user"))
    api.patch("/v1/users/2").mock(return_value=reply({"data": user(2, rp_state="blocked")}))
    assert run("set", "user", 2, "blocked", "--reason", "abuse").code == 0
    patch = writes(api)[-1]
    assert patch.body == {"rp_state": "blocked", "reason": "abuse"} and patch.headers["Expected-Revision"] == "r1-user"

    api.get("/v1/project_account_users/9").mock(return_value=detail({"project_account_user_id": 9, "rp_state": "pending"}, "r1-pau"))
    api.patch("/v1/project_account_users/9").mock(return_value=reply({"data": {"project_account_user_id": 9, "rp_state": "provisioned"}}))
    result = run("set", "membership", 9, "provisioned", "--operation", "provision", "--username", "jdoe", "--rp-person-id", "L9")
    assert result.code == 0
    patch = writes(api)[-1]
    assert patch.path == "/v1/project_account_users/9"
    assert patch.body == {"rp_state": "provisioned", "rp_operation": "provision", "resource_username": "jdoe", "rp_person_id": "L9"}
    assert patch.headers["Expected-Revision"] == "r1-pau"

    action = {"action_resource_id": 7, "kind": "action_resource", "resource_id": 1, "rp_state": "pending", "action_id": 3, "action_type": "new"}
    api.get("/v1/action_resources/7").mock(return_value=detail(action, "r1-act"))
    api.patch("/v1/action_resources/7").mock(return_value=reply({"data": {**action, "rp_state": "provisioned"}}))
    assert run("set", "action", 7, "provisioned").code == 0
    patch = writes(api)[-1]
    assert patch.path == "/v1/action_resources/7" and patch.headers["Expected-Revision"] == "r1-act"


PREVIEW = {"data": {
    "source_revision": "r1-preview", "project_account_id": 4021, "affected_action_resource_ids": [11, 12], "affected_count": 2,
    "counts_by_state": {"pending": 1, "in-progress": 1}, "notifications_will_be_produced": True,
    "consequences": ["Declines pending actions."],
}}


def mock_decline(api):
    mock_account(api)
    api.get("/v1/project_accounts/4021/decline-preview").mock(return_value=reply(PREVIEW))


def test_decline_without_yes_shows_the_preview_and_refuses_without_writing(run, api):
    mock_decline(api)
    result = run("set", "account", 4021, "declined")
    assert result.code == 2
    assert "declining affects 2 action resources" in result.err and "11, 12" in result.err and "Declines pending actions." in result.err
    assert "--yes" in result.err
    assert writes(api) == []


def test_decline_with_yes_uses_the_preview_revision(run, api):
    mock_decline(api)
    result = run("set", "account", 4021, "declined", "--yes", "--reason", "withdrawn")
    assert result.code == 0
    patch = writes(api)[0]
    assert patch.body == {"rp_state": "declined", "reason": "withdrawn"}
    assert patch.headers["Expected-Revision"] == "r1-preview"


def test_decline_dry_run_prints_the_preview_and_needs_no_yes(run, api):
    mock_decline(api)
    result = run("set", "account", 4021, "declined", "--dry-run")
    assert result.code == 0 and "declining affects 2" in result.err and writes(api) == []


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_decline_confirms_on_a_terminal(run, api, monkeypatch):
    mock_decline(api)
    answer = lambda text: monkeypatch.setattr("sys.stdin", Terminal(text))
    answer("n\n")
    result = run("set", "account", 4021, "declined", "-o", "json")
    assert result.code == 2 and writes(api) == []
    assert "[y/N]" in result.err and "[y/N]" not in result.out
    answer("")
    assert run("set", "account", 4021, "declined").code == 2 and writes(api) == []
    answer("y\n")
    assert run("set", "account", 4021, "declined").code == 0
    assert writes(api)[0].headers["Expected-Revision"] == "r1-preview"


def test_yes_does_not_change_other_states(run, api):
    mock_account(api)
    run("set", "account", 4021, "inactive", "--yes")
    assert not any(s.path.endswith("decline-preview") for s in sent(api))


def test_revision_conflict_is_exit_1(run, api):
    api.get("/v1/project_accounts/4021").mock(return_value=detail({"project_account_id": 4021, "rp_state": "active"}))
    api.patch("/v1/project_accounts/4021").mock(return_value=error_body("write_revision_conflict", "Changed since read.", 409))
    result = run("set", "account", 4021, "inactive")
    assert result.code == 1 and "write_revision_conflict" in result.err


def test_map_user_and_project_post_with_idempotency_key(run, api):
    api.post("/v1/users/5/map").mock(return_value=reply({"data": {"people_map_id": 1, "person_id": 5, "rp_person_id": "L5", "is_primary": True}}))
    api.post("/v1/projects/6/map").mock(return_value=reply({"data": {"project_map_id": 1, "project_id": 6, "rp_project_id": "P6"}}))
    assert run("map", "user", 5, "L5").code == 0
    assert run("map", "project", 6, "P6").code == 0
    user_post, project_post = writes(api)
    assert (user_post.path, user_post.body) == ("/v1/users/5/map", {"rp_person_id": "L5"})
    assert (project_post.path, project_post.body) == ("/v1/projects/6/map", {"rp_project_id": "P6"})
    assert user_post.headers["Idempotency-Key"] and project_post.headers["Idempotency-Key"]


RESOURCE = {"resource_id": 5, "resource_name": "r5.test", "cider_resource_id": "c", "is_active": True, "activation_start_date": "2020-01-01",
            "activation_end_date": None, "billable_unit_type": None}
ME = {"data": {"site_name": "S", "organization_id": 1, "organization_name": "O", "api_version": "0.1.0",
               "capabilities": {}, "pagination": {}}}


def test_username_add_by_resource_name_looks_up_the_id(run, api):
    api.get("/v1/me").mock(return_value=reply(ME))
    api.get("/v1/resources").mock(return_value=reply({"data": [RESOURCE, {**RESOURCE, "resource_id": 6, "resource_name": "r5.test.other"}],
                                                      "pagination": {"limit": 100, "offset": 0, "returned": 2, "has_more": False}, "links": {}}))
    api.post("/v1/resource_user_accounts").mock(return_value=reply({"data": {"resource_user_id": 1, "resource_id": 5, "resource_username": "jdoe", "person_id": 7}}))
    result = run("username", "add", 7, "r5.test", "jdoe")
    assert result.code == 0
    lookup = sent(api)[-2]
    assert lookup.query["name"] == "r5.test"
    assert writes(api)[0].body == {"person_id": 7, "resource_id": 5, "resource_username": "jdoe"}
    assert writes(api)[0].headers["Idempotency-Key"]


def test_username_add_with_numeric_resource_skips_lookup(run, api):
    api.post("/v1/resource_user_accounts").mock(return_value=reply({"data": {"resource_user_id": 1, "resource_id": 5, "resource_username": "jdoe", "person_id": 7}}))
    assert run("username", "add", 7, 5, "jdoe").code == 0
    assert [s.path for s in sent(api)] == ["/v1/resource_user_accounts"]


def test_username_add_unknown_resource_name_is_an_error_before_any_write(run, api):
    api.get("/v1/me").mock(return_value=reply(ME))
    api.get("/v1/resources").mock(return_value=reply({"data": [], "pagination": {"limit": 100, "offset": 0, "returned": 0, "has_more": False}, "links": {}}))
    result = run("username", "add", 7, "nope.test", "jdoe")
    assert result.code == 2 and "no resource named 'nope.test'" in result.err
    assert writes(api) == []


def mock_username(api):
    api.get("/v1/resource_user_accounts/3").mock(return_value=detail(
        {"resource_user_id": 3, "resource_id": 5, "resource_name": "r5.test", "resource_username": "jdoe", "person_id": 7}, "r1-ua"))
    return api.delete("/v1/resource_user_accounts/3").mock(return_value=reply({}, 204))


def test_username_rm_requires_yes_and_sends_nothing_without_it(run, api):
    route = mock_username(api)
    result = run("username", "rm", 3)
    assert result.code == 2 and "--yes" in result.err and "remove username jdoe on r5.test" in result.err
    assert not route.called


def test_username_rm_with_yes_deletes_with_the_read_revision(run, api):
    mock_username(api)
    result = run("username", "rm", 3, "--yes")
    assert result.code == 0
    delete = writes(api)[0]
    assert (delete.method, delete.path) == ("DELETE", "/v1/resource_user_accounts/3")
    assert delete.headers["Expected-Revision"] == "r1-ua" and delete.headers["Idempotency-Key"]


@pytest.mark.parametrize("kind, path, key, ack", [
    ("modified-users", "/v1/notifications/modified_users/5", "person_id", {"person_id": 5, "updated": 1}),
    ("modified-projects", "/v1/notifications/modified_projects/5", "project_id", {"project_id": 5, "updated": 1}),
    ("suspended-users", "/v1/notifications/suspended_users/5", "suspension_id", {"suspension_id": 5, "updated": 1}),
])
def test_ack_with_version_posts_the_version(run, api, kind, path, key, ack):
    api.post(path).mock(return_value=reply({"data": ack}))
    result = run("ack", kind, 5, "--version", 7)
    assert result.code == 0
    assert writes(api)[0].body == {"notification_version": 7}
    assert f"acknowledged {kind} 5" in result.err


@pytest.mark.parametrize("kind", ["modified-users", "modified-projects", "suspended-users"])
def test_ack_refuses_without_version_and_sends_no_request(run, api, kind):
    result = run("ack", kind, 5)
    assert result.code == 2 and "--version" in result.err
    assert sent(api) == []


def test_ack_merged_users_takes_no_version(run, api):
    api.post("/v1/notifications/merged_users/5").mock(return_value=reply({"data": {"merged_user_id": 5, "updated": 0}}))
    result = run("ack", "merged-users", 5)
    assert result.code == 0 and "already acknowledged" in result.err
    assert writes(api)[0].body is None
    refused = run("ack", "merged-users", 5, "--version", 3)
    assert refused.code == 2 and len(writes(api)) == 1


def test_ack_kinds_are_derived_from_the_sdk(run):
    result = run("ack", "bogus", 1)
    assert result.code == 2
    for kind in ("modified-users", "modified-projects", "merged-users", "suspended-users"):
        assert kind in result.err
