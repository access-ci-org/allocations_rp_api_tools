"""One group per queue row: what the API receives when the backend answers."""

import typing

import pytest

from allocations_rp_client import SiteBackend
from allocations_rp_client.queues import QUEUES

from allocations_rp_client import (
    Decline,
    Done,
    Hold,
    InProgress,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    Skip,
    SyncStates,
)
from .support import (
    Calls,
    account,
    action,
    action_entry,
    allocation,
    backend,
    membership,
    merged,
    modified_project,
    modified_user,
    state_exception,
    suspended,
    unmapped_project,
    unmapped_user,
)


def only(writes):
    assert len(writes) == 1, writes
    return writes[0]


def test_merged_users_are_acknowledged_without_a_body(fake, runner):
    fake.put("notifications/merged_users", merged(4))
    calls = Calls(Done())
    report = runner(backend(merge_people=calls)).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.json) == ("POST", "/v1/notifications/merged_users/4", None)
    assert calls.seen[0][0].keep_person_id == 10
    assert report.queue("notifications.merged_users").handled == 1


def test_suspended_users_are_acknowledged_with_their_version(fake, runner):
    fake.put("notifications/suspended_users", suspended(2, version=9))
    runner(backend(suspension_changed=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.json) == ("POST", "/v1/notifications/suspended_users/2", {"notification_version": 9})


def test_modified_users_are_acknowledged_with_their_version(fake, runner):
    fake.put("notifications/modified_users", modified_user(6, version=12))
    runner(backend(update_person=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.path, write.json) == ("/v1/notifications/modified_users/6", {"notification_version": 12})


def test_modified_projects_are_acknowledged_with_their_version(fake, runner):
    fake.put("notifications/modified_projects", modified_project(8, version=4))
    runner(backend(update_project=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.path, write.json) == ("/v1/notifications/modified_projects/8", {"notification_version": 4})


def test_removing_a_membership_sends_disabled_with_the_revision_and_a_key(fake, runner):
    fake.put("tasks/remove_project_account_users", membership(3, revision="rev-3"))
    runner(backend(disable_membership=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.method, write.path) == ("PATCH", "/v1/project_account_users/3")
    assert write.json == {"rp_state": "disabled"}
    assert write.revision == "rev-3"
    assert write.key


@pytest.mark.parametrize(
    "outcome, body",
    [
        (Hold("grace period"), {"rp_state": "on-hold", "rp_operation": "disable", "reason": "grace period"}),
        (InProgress(), {"rp_state": "in-progress", "rp_operation": "disable"}),
        (InProgress("cancelling"), {"rp_state": "in-progress", "rp_operation": "disable", "reason": "cancelling"}),
    ],
)
def test_holds_on_a_removal_carry_the_disable_operation(fake, runner, outcome, body):
    fake.put("tasks/remove_project_account_users", membership(3))
    runner(backend(disable_membership=Calls(outcome))).run_once()
    assert only(fake.writes).json == body


def test_deactivating_an_account_sends_inactive(fake, runner):
    fake.put("tasks/deactivate_project_accounts", account(7, revision="rev-7"))
    runner(backend(deactivate_account=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.json, write.revision) == (
        "PATCH",
        "/v1/project_accounts/7",
        {"rp_state": "inactive"},
        "rev-7",
    )


def test_a_hold_on_a_deactivation_carries_the_deactivate_operation(fake, runner):
    fake.put("tasks/deactivate_project_accounts", account(7))
    runner(backend(deactivate_account=Calls(Hold("grace")))).run_once()
    assert only(fake.writes).json == {"rp_state": "on-hold", "rp_operation": "deactivate", "reason": "grace"}


def test_declining_an_account_reads_the_preview_and_sends_its_revision(fake, runner, caplog):
    fake.put("tasks/deactivate_project_accounts", account(7, revision="rev-7"))
    fake.previews[7] = {
        "source_revision": "preview-rev",
        "project_account_id": 7,
        "affected_action_resource_ids": [1, 2],
        "affected_count": 2,
        "counts_by_state": {"pending": 2},
        "notifications_will_be_produced": True,
        "consequences": ["two pending actions are declined"],
    }
    with caplog.at_level("WARNING", logger="allocations_rp_client"):
        runner(backend(deactivate_account=Calls(Decline("not hosted here")))).run_once()
    write = only(fake.writes)
    assert write.json == {"rp_state": "declined", "reason": "not hosted here"}
    assert write.revision == "preview-rev"
    assert "/v1/project_accounts/7/decline-preview" in fake.read_paths()
    assert "two pending actions are declined" in caplog.text


def test_reactivating_an_account_sends_active(fake, runner):
    fake.put("tasks/reactivate_project_accounts", account(8, revision="rev-8"))
    runner(backend(activate_account=Calls(Done()))).run_once()
    write = only(fake.writes)
    assert (write.path, write.json, write.revision) == ("/v1/project_accounts/8", {"rp_state": "active"}, "rev-8")


def test_a_hold_on_a_reactivation_carries_the_activate_operation(fake, runner):
    fake.put("tasks/reactivate_project_accounts", account(8))
    runner(backend(activate_account=Calls(InProgress()))).run_once()
    assert only(fake.writes).json == {"rp_state": "in-progress", "rp_operation": "activate"}


def test_a_new_person_gets_a_mapping_then_a_username_per_resource(fake, runner):
    fake.put("tasks/unmapped_users", unmapped_user(5, resources=(1, 2)))
    outcome = PersonMapped(rp_person_id="local-5", usernames={1: "alice", 2: "alice2"})
    runner(backend(ensure_person=Calls(outcome))).run_once()
    mapping, first, second = fake.writes
    assert (mapping.method, mapping.path, mapping.json) == ("POST", "/v1/users/5/map", {"rp_person_id": "local-5"})
    assert (first.path, first.json) == ("/v1/resource_user_accounts", {"person_id": 5, "resource_id": 1, "resource_username": "alice"})
    assert second.json["resource_username"] == "alice2"
    assert mapping.key and first.key and second.key and len({mapping.key, first.key, second.key}) == 3
    assert fake.queues["tasks/unmapped_users"] == []


def test_a_mapped_person_only_gets_the_usernames(fake, runner):
    fake.put("tasks/unmapped_users", unmapped_user(5, needs_id=False))
    runner(backend(ensure_person=Calls(PersonMapped(rp_person_id="ignored", usernames={1: "alice"})))).run_once()
    assert [w.path for w in fake.writes] == ["/v1/resource_user_accounts"]


def test_a_resource_left_out_stays_needed(fake, runner):
    fake.put("tasks/unmapped_users", unmapped_user(5, needs_id=False, resources=(1, 2)))
    runner(backend(ensure_person=Calls(PersonMapped(usernames={1: "alice"})))).run_once()
    assert [w.json["resource_id"] for w in fake.writes] == [1]
    assert fake.queues["tasks/unmapped_users"][0]["username_needed_for_resources"] == [{"resource_id": 2}]


def test_user_states_are_synced_per_active_resource(fake, runner):
    fake.resources = [fake.resources[0], {**fake.resources[0], "resource_id": 2, "is_active": False}]
    items = [{"person_id": 1, "resource_user_state": "allowed"}]
    calls = Calls(items)
    report = runner(backend(resource_user_states=calls)).run_once()
    write = only(fake.writes)
    assert (write.method, write.path) == ("POST", "/v1/resource_user_states/sync")
    assert write.json["items"] == items
    assert write.json["resource_id"] == 1
    assert write.json["missing"] is None and write.json["missing_comment"] is None
    assert write.key
    assert len(calls.seen) == 1
    assert report.queue("resource_user_states.sync").handled == 1


def test_missing_comes_from_the_runner(fake, runner):
    runner(backend(resource_user_states=Calls([{"person_id": 1, "resource_user_state": "allowed"}])), missing="clear").run_once()
    write = only(fake.writes)
    assert write.json["missing"] == "clear" and write.json["missing_comment"] is None


def test_missing_disable_sends_its_comment(fake, runner):
    runner(
        backend(resource_user_states=Calls([{"person_id": 1, "resource_user_state": "allowed"}])),
        missing="disable",
        missing_comment="left",
    ).run_once()
    write = only(fake.writes)
    assert (write.json["missing"], write.json["missing_comment"]) == ("disable", "left")


@pytest.mark.parametrize("returned", [None, []])
def test_no_list_means_no_sync(fake, runner, returned):
    report = runner(backend(resource_user_states=Calls(returned))).run_once()
    assert fake.writes == []
    assert report.queue("resource_user_states.sync").skipped == 1


def test_rejected_sync_items_are_a_failure(fake, runner):
    fake.sync_result = {
        "resource_id": 1, "resource_name": "r", "dry_run": False, "cleared": [], "disabled": [],
        "counts": {"created": 0, "updated": 0, "unchanged": 0, "cleared": 0, "disabled": 0, "errors": 1},
        "items": [{"index": 0, "outcome": "error", "error": {"field": "person_id", "code": "unknown_person", "message": "no such person"}}],
    }
    report = runner(backend(resource_user_states=Calls([{"person_id": 9, "resource_user_state": "allowed"}]))).run_once()
    assert report.queue("resource_user_states.sync").failed == 1
    assert "1 user states were rejected" in report.failures[0].error


def test_a_new_project_gets_its_mapping(fake, runner):
    fake.put("tasks/unmapped_projects", unmapped_project(9))
    runner(backend(ensure_project=Calls(ProjectMapped("local-proj")))).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.json) == ("POST", "/v1/projects/9/map", {"rp_project_id": "local-proj"})
    assert write.key


def test_a_new_allocation_answers_its_allocating_action(fake, runner):
    fake.put("tasks/new_allocations", allocation(1, action_resource_id=100, revision="rev-r1"))
    calls = Calls(Done())
    runner(backend(provision_allocation=calls)).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.json, write.revision) == (
        "PATCH",
        "/v1/action_resources/100",
        {"rp_state": "provisioned"},
        "rev-r1",
    )
    assert write.key
    assert calls.seen[0][0].resource_id == 1


def test_a_declined_allocation_carries_the_reason(fake, runner):
    fake.put("tasks/new_allocations", allocation(1))
    runner(backend(provision_allocation=Calls(Decline("no capacity")))).run_once()
    assert only(fake.writes).json == {"rp_state": "declined", "reason": "no capacity"}


def test_a_held_allocation_has_no_operation(fake, runner):
    fake.put("tasks/new_allocations", allocation(1))
    runner(backend(provision_allocation=Calls(Hold("waiting")))).run_once()
    assert only(fake.writes).json == {"rp_state": "on-hold", "reason": "waiting"}


def test_an_action_is_applied_once_per_unanswered_resource(fake, runner):
    entries = [
        action_entry(200, revision="r200", allocation_change_amount=50.0),
        action_entry(201, revision="r201", state="provisioned"),
        action_entry(202, revision="r202"),
    ]
    fake.put("tasks/new_actions", action(1, entries))
    calls = Calls(Done())
    runner(backend(apply_action=calls)).run_once()
    assert [call[1].action_resource_id for call in calls.seen] == [200, 202]
    assert calls.seen[0][0].action_id == 1
    first, second = fake.writes
    assert (first.path, first.json, first.revision) == ("/v1/action_resources/200", {"rp_state": "provisioned"}, "r200")
    assert (second.path, second.revision) == ("/v1/action_resources/202", "r202")


def test_adding_a_membership_sends_provisioned_with_the_username(fake, runner):
    fake.put("tasks/add_project_account_users", membership(4, revision="rev-4"))
    outcome = Provisioned(rp_person_id="local-9", resource_username="alice")
    runner(backend(provision_membership=Calls(outcome))).run_once()
    write = only(fake.writes)
    assert (write.method, write.path, write.revision) == ("PATCH", "/v1/project_account_users/4", "rev-4")
    assert write.json == {"rp_state": "provisioned", "rp_person_id": "local-9", "resource_username": "alice"}
    assert write.key


def test_a_bare_provisioned_sends_only_the_state(fake, runner):
    fake.put("tasks/add_project_account_users", membership(4))
    runner(backend(provision_membership=Calls(Provisioned()))).run_once()
    assert only(fake.writes).json == {"rp_state": "provisioned"}


def test_a_hold_on_a_membership_carries_the_provision_operation(fake, runner):
    fake.put("tasks/add_project_account_users", membership(4))
    runner(backend(provision_membership=Calls(Hold("training")))).run_once()
    assert only(fake.writes).json == {"rp_state": "on-hold", "rp_operation": "provision", "reason": "training"}


def test_a_declined_membership_carries_the_reason(fake, runner):
    fake.put("tasks/add_project_account_users", membership(4))
    runner(backend(provision_membership=Calls(Decline("not eligible")))).run_once()
    assert only(fake.writes).json == {"rp_state": "declined", "reason": "not eligible"}


def test_exceptions_are_shown_to_the_backend_and_nothing_is_written(fake, runner):
    fake.put("tasks/exceptions", state_exception(1), state_exception(2))
    calls = Calls("ignored")
    report = runner(backend(review_exception=calls)).run_once()
    assert [c[0].rp_state_exception_id for c in calls.seen] == [1, 2]
    assert fake.writes == []
    assert report.queue("tasks.exceptions").handled == 2


HELD_QUEUES = [
    "add_project_account_users",
    "deactivate_project_accounts",
    "new_actions",
    "new_allocations",
    "reactivate_project_accounts",
    "remove_project_account_users",
]


def test_held_items_are_asked_for_so_the_site_can_move_them_on(fake, runner):
    for queue in HELD_QUEUES:
        fake.put(f"tasks/{queue}", {})
    methods = ["provision_membership", "deactivate_account", "apply_action", "provision_allocation",
               "activate_account", "disable_membership"]
    runner(backend(**{name: Calls(Skip()) for name in methods})).run_once()
    for path in ["/v1/tasks/todo"] + [f"/v1/tasks/{queue}" for queue in HELD_QUEUES]:
        assert fake.queries[path]["include_on_hold"] == "true", path
        assert fake.queries[path]["include_in_progress"] == "true", path


def test_the_same_hold_again_writes_nothing(fake, runner):
    held = membership(4, rp_state="on-hold", rp_operation="provision", rp_state_reason="training")
    fake.put("tasks/add_project_account_users", held)
    report = runner(backend(provision_membership=Calls(Hold("training")))).run_once()
    assert fake.writes == []
    assert report.queue("tasks.add_project_account_users").skipped == 1


@pytest.mark.parametrize(
    "outcome, body",
    [
        (Hold("new reason"), {"rp_state": "on-hold", "rp_operation": "provision", "reason": "new reason"}),
        (InProgress(), {"rp_state": "in-progress", "rp_operation": "provision"}),
        (Provisioned(), {"rp_state": "provisioned"}),
    ],
)
def test_a_held_membership_can_be_moved_on(fake, runner, outcome, body):
    held = membership(4, rp_state="on-hold", rp_operation="provision", rp_state_reason="training")
    fake.put("tasks/add_project_account_users", held)
    runner(backend(provision_membership=Calls(outcome))).run_once()
    assert only(fake.writes).json == body


def test_a_hold_recorded_for_another_operation_is_answered_again(fake, runner):
    held = account(2, rp_state="on-hold", rp_operation="activate", rp_state_reason="waiting")
    fake.put("tasks/deactivate_project_accounts", held)
    runner(backend(deactivate_account=Calls(Hold("waiting")))).run_once()
    assert only(fake.writes).json == {"rp_state": "on-hold", "rp_operation": "deactivate", "reason": "waiting"}


def test_an_action_resource_in_progress_is_offered_again(fake, runner):
    entries = [action_entry(200, revision="r200", state="in-progress"), action_entry(201, state="declined")]
    fake.put("tasks/new_actions", action(1, entries))
    calls = Calls(Done())
    runner(backend(apply_action=calls)).run_once()
    assert [call[1].action_resource_id for call in calls.seen] == [200]
    assert only(fake.writes).json == {"rp_state": "provisioned"}


@pytest.mark.parametrize("spec", [q for q in QUEUES if q.read is None], ids=lambda q: q.name)
def test_each_backend_method_is_typed_with_the_item_the_sdk_yields(rp, spec):
    namespace = rp
    for part in spec.name.split("."):
        namespace = getattr(namespace, part)
    yielded = typing.get_args(typing.get_type_hints(getattr(namespace, spec.mode))["return"])[0]
    hints = typing.get_type_hints(getattr(SiteBackend, spec.method))
    assert next(iter(hints.values())) is yielded
