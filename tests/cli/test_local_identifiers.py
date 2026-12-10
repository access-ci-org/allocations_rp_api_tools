"""Write commands driven by an RP's own identifiers: every reading is searched, one record must match, and the id form still works."""

import pytest

from .conftest import envelope, reply, sent, user, writes

RESOURCE = {"resource_id": 5, "resource_name": "r5.test", "cider_resource_id": "c", "is_active": True, "activation_start_date": "2020-01-01",
            "activation_end_date": None, "billable_unit_type": None}
ME = {"data": {"site_name": "S", "organization_id": 1, "organization_name": "O", "api_version": "0.1.0", "capabilities": {}, "pagination": {}}}
PROJECT = {"project_id": 60, "notification_version": 0, "grant_number": "ABC240001", "title": "Demo", "rp_project_id": None}
ACCOUNT = {"project_account_id": 4021, "project_id": 60, "resource_id": 5, "resource_name": "r5.test", "rp_state": "active"}
MEMBER = {"project_account_user_id": 9, "person_id": 2, "project_id": 60, "resource_id": 5, "rp_state": "pending"}


def detail(data, revision="r1"):
    return reply({"data": data, "meta": {"write_revision": revision}})


def by_reading(api, path, **found):
    """Answer a list by whichever filter the request carries; no filter in `found` means no match."""

    def answer(request):
        for reading, rows in found.items():
            if reading in request.url.params:
                return reply(envelope(rows))
        return reply(envelope([]))

    return api.get(path).mock(side_effect=answer)


def resources(api):
    api.get("/v1/me").mock(return_value=reply(ME))
    api.get("/v1/resources").mock(return_value=reply(envelope([RESOURCE])))


def jane(person_id=2, **fields):
    return user(person_id, central_username="jdoe", **fields)


def has_account(person_id, username="jdoe"):
    return {"resource_user_accounts": [{"resource_user_id": 3, "resource_id": 5, "resource_username": username, "person_id": person_id}]}


def two_people_share_a_name(api):
    """jdoe is person 2's central username and person 3's username on r5."""
    by_reading(api, "/v1/users", central_username=[jane(2)], resource_username=[user(3, **has_account(3))])


def queries(api, path):
    return [s.query for s in sent(api) if s.path == path]


# set user


def mock_user(api, person_id=2):
    api.get(f"/v1/users/{person_id}").mock(return_value=detail(user(person_id), "r1-user"))
    return api.patch(f"/v1/users/{person_id}").mock(return_value=reply({"data": user(person_id, rp_state="blocked")}))


def test_set_user_by_central_username_writes_the_resolved_id(run, api):
    by_reading(api, "/v1/users", central_username=[jane(2)])
    mock_user(api)
    result = run("set", "user", "jdoe", "blocked", "--reason", "abuse")
    assert result.code == 0
    assert "jdoe: user 2 (Kim Olsen, jdoe) by central_username" in result.err
    assert "user 2: normal -> blocked (reason=abuse)" in result.err
    assert writes(api)[0].path == "/v1/users/2" and writes(api)[0].headers["Expected-Revision"] == "r1-user"


def test_set_user_numeric_id_sends_no_lookup(run, api):
    mock_user(api)
    assert run("set", "user", 2, "blocked").code == 0
    assert [s.path for s in sent(api)] == ["/v1/users/2", "/v1/users/2"]


def test_set_user_dry_run_looks_up_and_writes_nothing(run, api):
    by_reading(api, "/v1/users", email=[jane(2, email="jdoe@example.edu")])
    mock_user(api)
    result = run("set", "user", "jdoe@example.edu", "blocked", "--dry-run")
    assert result.code == 0 and "user 2: normal -> blocked" in result.err and writes(api) == []
    assert queries(api, "/v1/users")[0]["email"] == "jdoe@example.edu"


def test_set_user_by_rp_person_id_with_by(run, api):
    by_reading(api, "/v1/users", rp_person_id=[user(2, rp_person_ids=["A-000001P"])])
    mock_user(api)
    assert run("set", "user", "A-000001P", "blocked", "--by", "rp_person_id").code == 0
    assert len(queries(api, "/v1/users")) == 1


@pytest.mark.parametrize("argv", [("set", "user", "jdoe", "blocked"), ("map", "user", "jdoe", "A-000001P"), ("username", "add", "jdoe", 5, "jd"),
                                  ("ack", "modified-users", "jdoe", "--version", 1)])
def test_a_name_two_people_share_is_ambiguous_and_writes_nothing(run, api, argv):
    two_people_share_a_name(api)
    resources(api)
    result = run(*argv)
    assert result.code == 1 and "2 users match 'jdoe'" in result.err
    assert "person_id 2 by central_username" in result.err and "person_id 3 by resource_username" in result.err
    assert "user2" in result.out and writes(api) == []


@pytest.mark.parametrize("argv", [("set", "user", "ghost", "blocked"), ("map", "user", "ghost", "A-1"), ("username", "add", "ghost", 5, "jd"),
                                  ("ack", "modified-users", "ghost", "--version", 1)])
def test_a_name_nobody_has_exits_1_and_writes_nothing(run, api, argv):
    by_reading(api, "/v1/users")
    result = run(*argv)
    assert result.code == 1 and "no user matches 'ghost'" in result.err and writes(api) == []


@pytest.mark.parametrize("argv", [("set", "user", "jdoe", "inactive"), ("set", "account", 4021, "blocked"), ("set", "account", "ABC1", 5, "blocked"),
                                  ("set", "membership", 9, "inactive"), ("set", "action", 7, "blocked"), ("set", "user", "inactive")])
def test_a_bad_state_word_exits_2_before_any_request(run, api, argv):
    result = run(*argv)
    assert result.code == 2 and "STATE must be one of" in result.err
    assert sent(api) == []


def test_set_help_lists_the_state_choices(run):
    result = run("set", "account", "--help")
    assert result.code == 0 and "active, inactive, declined" in result.out and "PROJECT RESOURCE" in result.out


# set account


def mock_account(api):
    api.get("/v1/project_accounts/4021").mock(return_value=detail(ACCOUNT, "r1-acct"))
    return api.patch("/v1/project_accounts/4021").mock(return_value=reply({"data": {**ACCOUNT, "rp_state": "inactive"}}))


def test_set_account_by_project_and_resource_writes_the_found_account(run, api):
    resources(api)
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    accounts = api.get("/v1/project_accounts").mock(return_value=reply(envelope([ACCOUNT])))
    mock_account(api)
    result = run("set", "account", "ABC240001", "r5.test", "inactive")
    assert result.code == 0
    assert "ABC240001: project 60 (ABC240001, Demo) by grant_number" in result.err
    assert "account 4021: active -> inactive" in result.err
    assert dict(accounts.calls[0].request.url.params) == {"project_id": "60", "resource_id": "5", "limit": "20"}
    assert writes(api)[0].path == "/v1/project_accounts/4021"


def test_set_account_numeric_form_sends_no_lookup(run, api):
    mock_account(api)
    assert run("set", "account", 4021, "inactive").code == 0
    assert [s.path for s in sent(api)] == ["/v1/project_accounts/4021"] * 2


def test_set_account_with_by_but_an_id_is_a_usage_error(run, api):
    assert run("set", "account", 4021, "inactive", "--by", "grant_number").code == 2 and sent(api) == []


def test_set_account_dry_run_still_looks_up(run, api):
    by_reading(api, "/v1/projects", rp_project_id=[{**PROJECT, "rp_project_id": "ABC240001P"}])
    api.get("/v1/project_accounts").mock(return_value=reply(envelope([ACCOUNT])))
    mock_account(api)
    result = run("set", "account", "ABC240001P", 5, "inactive", "--dry-run")
    assert result.code == 0 and "dry run" in result.err and writes(api) == []


def test_set_account_none_found_exits_1(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    api.get("/v1/project_accounts").mock(return_value=reply(envelope([])))
    result = run("set", "account", "ABC240001", 5, "inactive")
    assert result.code == 1 and "no account for project 60 on resource 5" in result.err and writes(api) == []


def test_set_account_more_than_one_lists_them_and_exits_1(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    api.get("/v1/project_accounts").mock(return_value=reply(envelope([ACCOUNT, {**ACCOUNT, "project_account_id": 4022}])))
    result = run("set", "account", "ABC240001", 5, "inactive")
    assert result.code == 1 and "2 accounts" in result.err and "4022" in result.out and writes(api) == []


def test_set_account_ambiguous_project_exits_1(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT], rp_project_id=[{**PROJECT, "project_id": 61, "rp_project_id": "ABC240001"}])
    result = run("set", "account", "ABC240001", 5, "inactive")
    assert result.code == 1 and "2 projects match" in result.err and writes(api) == []


# set membership


def mock_member(api):
    api.get("/v1/project_account_users/9").mock(return_value=detail(MEMBER, "r1-pau"))
    return api.patch("/v1/project_account_users/9").mock(return_value=reply({"data": {**MEMBER, "rp_state": "provisioned"}}))


def test_set_membership_by_names_scopes_the_username_to_the_resource(run, api):
    resources(api)
    by_reading(api, "/v1/users", resource_username=[user(2, **has_account(2))])
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    members = api.get("/v1/project_account_users").mock(return_value=reply(envelope([MEMBER])))
    mock_member(api)
    result = run("set", "membership", "jdoe", "ABC240001", "r5.test", "provisioned", "--operation", "provision")
    assert result.code == 0 and "membership 9: pending -> provisioned (rp_operation=provision)" in result.err
    users = queries(api, "/v1/users")
    assert [q for q in users if "resource_username" in q][0]["resource_id"] == "5"
    assert all("resource_id" not in q for q in users if "resource_username" not in q)
    assert dict(members.calls[0].request.url.params) == {"person_id": "2", "project_id": "60", "resource_id": "5", "limit": "20"}
    assert writes(api)[0].path == "/v1/project_account_users/9" and writes(api)[0].body == {"rp_state": "provisioned", "rp_operation": "provision"}


def test_set_membership_project_by_forces_the_project_reading(run, api):
    resources(api)
    by_reading(api, "/v1/users", central_username=[jane(2)])
    projects = by_reading(api, "/v1/projects", rp_project_id=[PROJECT])
    api.get("/v1/project_account_users").mock(return_value=reply(envelope([MEMBER])))
    mock_member(api)
    assert run("set", "membership", "jdoe", "P1", 5, "provisioned", "--by", "central_username", "--project-by", "rp_project_id").code == 0
    assert len(projects.calls) == 1 and len(queries(api, "/v1/users")) == 1


def test_set_membership_numeric_form_sends_no_lookup(run, api):
    mock_member(api)
    assert run("set", "membership", 9, "provisioned").code == 0
    assert [s.path for s in sent(api)] == ["/v1/project_account_users/9"] * 2


@pytest.mark.parametrize("rows, message", [([], "no membership for person 2"), ([MEMBER, {**MEMBER, "project_account_user_id": 10}], "2 memberships")])
def test_set_membership_needs_exactly_one_found(run, api, rows, message):
    resources(api)
    by_reading(api, "/v1/users", central_username=[jane(2)])
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    api.get("/v1/project_account_users").mock(return_value=reply(envelope(rows)))
    result = run("set", "membership", "jdoe", "ABC240001", "r5.test", "provisioned")
    assert result.code == 1 and message in result.err and writes(api) == []


def test_set_membership_ambiguous_person_exits_1(run, api):
    resources(api)
    two_people_share_a_name(api)
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    result = run("set", "membership", "jdoe", "ABC240001", "r5.test", "provisioned")
    assert result.code == 1 and "2 users match" in result.err and writes(api) == []


def test_set_action_stays_numeric(run, api):
    assert run("set", "action", "abc", "provisioned").code == 2 and sent(api) == []


# map


def test_map_user_by_central_username(run, api):
    by_reading(api, "/v1/users", central_username=[jane(5)])
    api.post("/v1/users/5/map").mock(return_value=reply({"data": {"people_map_id": 1, "person_id": 5, "rp_person_id": "A-000001P", "is_primary": True}}))
    result = run("map", "user", "jdoe", "A-000001P")
    assert result.code == 0 and "mapped user 5 -> A-000001P" in result.err
    assert writes(api)[0].path == "/v1/users/5/map" and writes(api)[0].body == {"rp_person_id": "A-000001P"}


def test_map_project_by_grant_number(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    api.post("/v1/projects/60/map").mock(return_value=reply({"data": {"project_map_id": 1, "project_id": 60, "rp_project_id": "ABC240001P"}}))
    assert run("map", "project", "ABC240001", "ABC240001P").code == 0
    assert writes(api)[0].path == "/v1/projects/60/map" and writes(api)[0].body == {"rp_project_id": "ABC240001P"}


def test_map_project_no_match_writes_nothing(run, api):
    by_reading(api, "/v1/projects")
    result = run("map", "project", "NOPE", "P1")
    assert result.code == 1 and "no project matches 'NOPE'" in result.err and writes(api) == []


def test_map_project_ambiguity_writes_nothing(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT], rp_project_id=[{**PROJECT, "project_id": 61, "rp_project_id": "ABC240001"}])
    result = run("map", "project", "ABC240001", "P1")
    assert result.code == 1 and "2 projects match" in result.err and writes(api) == []


# username

CREATED = {"data": {"resource_user_id": 1, "resource_id": 5, "resource_username": "jd", "person_id": 2}}


def test_username_add_by_central_username_does_not_scope_the_lookup(run, api):
    resources(api)
    by_reading(api, "/v1/users", central_username=[jane(2)])
    api.post("/v1/resource_user_accounts").mock(return_value=reply(CREATED))
    result = run("username", "add", "jdoe", "r5.test", "jd")
    assert result.code == 0 and "recorded jd on resource 5 for person 2" in result.err
    assert all("resource_id" not in q for q in queries(api, "/v1/users"))
    assert writes(api)[0].body == {"person_id": 2, "resource_id": 5, "resource_username": "jd"}


def mock_username(api):
    api.get("/v1/resource_user_accounts/3").mock(return_value=detail(
        {"resource_user_id": 3, "resource_id": 5, "resource_name": "r5.test", "resource_username": "jdoe", "person_id": 2}, "r1-ua"))
    return api.delete("/v1/resource_user_accounts/3").mock(return_value=reply({}, 204))


def account_row(username="jdoe", resource_user_id=3):
    return {"resource_user_id": resource_user_id, "resource_id": 5, "resource_name": "r5.test", "resource_username": username, "person_id": 2}


def test_username_rm_by_names_scopes_finds_and_deletes_with_yes(run, api):
    resources(api)
    by_reading(api, "/v1/users", resource_username=[user(2, **has_account(2))])
    found = api.get("/v1/resource_user_accounts").mock(return_value=reply(envelope([account_row(), account_row("jdoe2", 4)])))
    mock_username(api)
    result = run("username", "rm", "jdoe", "r5.test", "jdoe", "--yes")
    assert result.code == 0 and "remove username jdoe on r5.test (person 2, id 3)" in result.err
    assert [q for q in queries(api, "/v1/users") if "resource_username" in q][0]["resource_id"] == "5"
    assert dict(found.calls[0].request.url.params) == {"person_id": "2", "resource_id": "5", "resource_username": "jdoe", "limit": "20"}
    assert writes(api)[0].method == "DELETE" and writes(api)[0].path == "/v1/resource_user_accounts/3"


def test_username_rm_by_names_still_needs_yes(run, api):
    resources(api)
    by_reading(api, "/v1/users", central_username=[jane(2)])
    api.get("/v1/resource_user_accounts").mock(return_value=reply(envelope([account_row()])))
    mock_username(api)
    result = run("username", "rm", "jdoe", 5, "jdoe")
    assert result.code == 2 and "--yes" in result.err and "remove username jdoe" in result.err and writes(api) == []


def test_username_rm_numeric_form_is_unchanged(run, api):
    mock_username(api)
    assert run("username", "rm", 3, "--yes").code == 0
    assert [s.path for s in sent(api)] == ["/v1/resource_user_accounts/3"] * 2


def test_username_rm_no_exact_username_exits_1(run, api):
    by_reading(api, "/v1/users", central_username=[jane(2)])
    api.get("/v1/resource_user_accounts").mock(return_value=reply(envelope([account_row("jdoe2", 4)])))
    result = run("username", "rm", "jdoe", 5, "jdoe", "--yes")
    assert result.code == 1 and "no username for person 2 named 'jdoe' on resource 5" in result.err and writes(api) == []


def test_username_rm_ambiguous_person_exits_1(run, api):
    two_people_share_a_name(api)
    result = run("username", "rm", "jdoe", 5, "jdoe", "--yes")
    assert result.code == 1 and "2 users match" in result.err and writes(api) == []


def test_username_rm_wrong_word_count_exits_2(run, api):
    assert run("username", "rm", "jdoe", 5, "--yes").code == 2 and sent(api) == []


# ack


def test_ack_modified_users_by_name_and_numeric_id(run, api):
    by_reading(api, "/v1/users", central_username=[jane(5)])
    api.post("/v1/notifications/modified_users/5").mock(return_value=reply({"data": {"person_id": 5, "updated": 1}}))
    assert run("ack", "modified-users", "jdoe", "--version", 7).code == 0
    assert run("ack", "modified-users", 5, "--version", 7).code == 0
    assert [w.path for w in writes(api)] == ["/v1/notifications/modified_users/5"] * 2
    assert len(queries(api, "/v1/users")) == 3


def test_ack_modified_projects_by_grant_number(run, api):
    by_reading(api, "/v1/projects", grant_number=[PROJECT])
    api.post("/v1/notifications/modified_projects/60").mock(return_value=reply({"data": {"project_id": 60, "updated": 1}}))
    assert run("ack", "modified-projects", "ABC240001", "--version", 2).code == 0
    assert writes(api)[0].body == {"notification_version": 2}


def test_ack_by_choices_follow_the_kind(run, api):
    assert run("ack", "modified-projects", "x", "--version", 1, "--by", "email").code == 2
    assert run("ack", "modified-users", "x", "--version", 1, "--by", "grant_number").code == 2
    assert sent(api) == []


def test_ack_kinds_with_their_own_ids_stay_numeric(run, api):
    for kind in ("suspended-users", "merged-users"):
        extra = ["--version", 1] if kind == "suspended-users" else []
        result = run("ack", kind, "jdoe", *extra)
        assert result.code == 2 and "notification id" in result.err
        assert run("ack", kind, 5, *extra, "--by", "central_username").code == 2
    assert sent(api) == []
