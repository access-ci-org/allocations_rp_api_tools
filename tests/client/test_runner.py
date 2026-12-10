"""The error policy, dry run, unimplemented queues, crash replay and repeat passes."""

import httpx
import pytest
from allocations_rp_api_sdk import AuthenticationError, PermissionDeniedError

from allocations_rp_client import (
    Done,
    Journal,
    PassAlreadyRunning,
    PersonMapped,
    ReadOnlyKey,
    Provisioned,
    SiteBackend,
    Skip,
    SyncRunner,
)
from .support import Calls, account, backend, membership, merged, suspended, unmapped_user

REMOVE = "tasks/remove_project_account_users"
PAU = "/v1/project_account_users/"


def explode(*_args):
    raise RuntimeError("site database is down")


def test_a_backend_that_raises_fails_the_item_and_the_pass_goes_on(fake, runner):
    fake.put(REMOVE, membership(1), membership(2))
    seen = []

    def disable(pau):
        seen.append(pau.project_account_user_id)
        if pau.project_account_user_id == 1:
            raise RuntimeError("site database is down")
        return Done()

    report = runner(backend(disable_membership=disable)).run_once()
    assert seen == [1, 2]
    assert [w.path for w in fake.writes] == [PAU + "2"]
    assert not report.ok
    failure = report.failures[0]
    assert (failure.queue, failure.ids["project_account_user_id"]) == ("tasks.remove_project_account_users", 1)
    assert failure.error_type == "RuntimeError"
    assert "site database is down" in failure.error
    assert report.queue("tasks.remove_project_account_users").failed == 1
    assert report.queue("tasks.remove_project_account_users").handled == 1


def test_an_outcome_the_queue_does_not_accept_is_a_failure_with_no_write(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    report = runner(backend(merge_people=Calls(Provisioned()))).run_once()
    assert fake.writes == []
    assert report.queue("notifications.merged_users").failed == 1
    assert "accepts Done, Skip" in report.failures[0].error


def test_a_non_outcome_return_value_is_a_failure(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    report = runner(backend(merge_people=Calls("done"))).run_once()
    assert fake.writes == []
    assert not report.ok


def test_skip_writes_nothing_and_leaves_the_item_queued(fake, runner):
    fake.put(REMOVE, membership(1))
    report = runner(backend(disable_membership=Calls(Skip("later")))).run_once()
    assert fake.writes == []
    assert report.queue("tasks.remove_project_account_users").skipped == 1
    assert report.ok
    assert len(fake.queues[REMOVE]) == 1


def test_a_revision_conflict_is_stale_and_not_retried(fake, runner, journal):
    fake.put(REMOVE, membership(1), membership(2))
    fake.fault("PATCH", PAU + "1", status=409, code="write_revision_conflict")
    report = runner(backend(disable_membership=Calls(Done()))).run_once()
    queue = report.queue("tasks.remove_project_account_users")
    assert (queue.stale, queue.handled, queue.failed) == (1, 1, 0)
    assert report.ok
    assert len(fake.writes_to("PATCH", PAU + "1")) == 1
    assert journal.pending() == 0


def test_a_notification_version_conflict_is_stale(fake, runner):
    fake.put("notifications/suspended_users", suspended(1), suspended(2))
    fake.fault("POST", "/v1/notifications/suspended_users/1", status=409, code="notification_version_conflict")
    report = runner(backend(suspension_changed=Calls(Done()))).run_once()
    queue = report.queue("notifications.suspended_users")
    assert (queue.stale, queue.handled, queue.failed) == (1, 1, 0)
    assert report.ok


def test_an_idempotency_key_conflict_fails_and_drops_the_key(fake, runner, journal):
    fake.put(REMOVE, membership(1))
    fake.fault("PATCH", PAU + "1", status=409, code="idempotency_key_conflict")
    report = runner(backend(disable_membership=Calls(Done()))).run_once()
    assert report.queue("tasks.remove_project_account_users").failed == 1
    assert report.failures[0].error_type == "IdempotencyKeyConflictError"
    assert journal.pending() == 0


@pytest.mark.parametrize("status, code", [(500, "internal_error"), (422, "validation_error"), (404, "not_found")])
def test_other_api_errors_fail_the_item_and_report_the_request_id(fake, runner, status, code):
    fake.put(REMOVE, membership(1), membership(2))
    fake.fault("PATCH", PAU + "1", status=status, code=code)
    report = runner(backend(disable_membership=Calls(Done()))).run_once()
    queue = report.queue("tasks.remove_project_account_users")
    assert (queue.failed, queue.handled) == (1, 1)
    assert report.failures[0].request_id == "req-1"


def test_a_transport_failure_fails_the_item_and_the_pass_goes_on(fake, runner):
    fake.put(REMOVE, membership(1), membership(2))
    fake.fault("PATCH", PAU + "1", raises=httpx.ConnectError("unreachable"))
    report = runner(backend(disable_membership=Calls(Done()))).run_once()
    assert report.failures[0].error_type == "TransportError"
    assert report.queue("tasks.remove_project_account_users").handled == 1


@pytest.mark.parametrize("status, error", [(401, AuthenticationError), (403, PermissionDeniedError)])
def test_credential_errors_end_the_pass(fake, runner, status, error):
    fake.put(REMOVE, membership(1), membership(2))
    fake.fault("PATCH", PAU, status=status, code=None, times=5)
    with pytest.raises(error):
        runner(backend(disable_membership=Calls(Done()))).run_once()
    assert len(fake.writes) == 1


def test_bad_credentials_on_the_first_call_end_the_pass(fake, runner):
    fake.fault("GET", "/v1/me", status=401, code="invalid_credentials")
    with pytest.raises(AuthenticationError):
        runner(backend(disable_membership=Calls(Done()))).run_once()


def test_a_queue_that_cannot_be_read_fails_alone(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    fake.put(REMOVE, membership(1))
    fake.fault("GET", "/v1/tasks/remove_project_account_users", status=500, code="internal_error")
    report = runner(backend(merge_people=Calls(Done()), disable_membership=Calls(Done()))).run_once()
    assert report.queue("notifications.merged_users").handled == 1
    assert report.queue("tasks.remove_project_account_users").failed == 1


@pytest.mark.parametrize(
    "queue, item, method, outcome",
    [
        ("notifications/merged_users", merged(1), "merge_people", RuntimeError),
        ("notifications/suspended_users", suspended(1), "suspension_changed", Skip()),
        ("notifications/merged_users", merged(1), "merge_people", Provisioned()),
    ],
)
def test_nothing_is_acknowledged_after_a_failure_or_a_skip(fake, runner, queue, item, method, outcome):
    fake.put(queue, item)

    def answer(*_args):
        if outcome is RuntimeError:
            raise RuntimeError("no")
        return outcome

    runner(backend(**{method: answer})).run_once()
    assert fake.writes == []


def test_the_acknowledgement_follows_done(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    order = []

    def merge(_notification):
        order.append(("backend", len(fake.writes)))
        return Done()

    runner(backend(merge_people=merge)).run_once()
    assert order == [("backend", 0)]
    assert len(fake.writes) == 1


def test_dry_run_reads_but_never_calls_the_backend_or_writes(fake, runner):
    fake.put("notifications/merged_users", merged(1), merged(2))
    fake.put(REMOVE, membership(1))
    fake.put("tasks/deactivate_project_accounts", account(1))
    calls = Calls(Done())
    report = runner(
        backend(merge_people=calls, disable_membership=calls, deactivate_account=calls, resource_user_states=calls),
        dry_run=True,
    ).run_once()
    assert calls.seen == []
    assert fake.writes == []
    assert not any("decline-preview" in path for path in fake.read_paths())
    assert report.queue("notifications.merged_users").planned == 2
    assert report.queue("tasks.remove_project_account_users").planned == 1
    assert report.queue("resource_user_states.sync").planned == 1
    assert report.handled == 0
    assert report.ok
    assert "planned 2" in report.summary()


def test_a_read_only_key_stops_a_real_pass_before_the_backend_is_called(fake, runner):
    fake.key_access = "read"
    fake.put(REMOVE, membership(1))
    calls = Calls(Done())
    with pytest.raises(ReadOnlyKey, match="read-only"):
        runner(backend(disable_membership=calls)).run_once()
    assert calls.seen == []
    assert fake.writes == []


def test_a_read_only_key_can_dry_run(fake, runner):
    fake.key_access = "read"
    fake.put(REMOVE, membership(1))
    report = runner(backend(disable_membership=Calls(Done())), dry_run=True).run_once()
    assert report.queue("tasks.remove_project_account_users").planned == 1


def test_a_pass_that_finds_another_running_does_nothing(fake, rp, tmp_path):
    fake.put(REMOVE, membership(1))
    calls = Calls(Done())
    path = str(tmp_path / "journal.sqlite3")
    with Journal(path) as other, Journal(path) as mine, other.single_pass():
        with pytest.raises(PassAlreadyRunning, match="another pass is running"):
            SyncRunner(rp, backend(disable_membership=calls), journal=mine).run_once()
    assert calls.seen == []
    assert fake.requests == []


def test_a_dry_run_goes_ahead_while_a_pass_is_running(fake, rp, tmp_path):
    fake.put(REMOVE, membership(1))
    path = str(tmp_path / "journal.sqlite3")
    with Journal(path) as other, Journal(path) as mine, other.single_pass():
        report = SyncRunner(rp, backend(disable_membership=Calls(Done())), journal=mine, dry_run=True).run_once()
    assert report.queue("tasks.remove_project_account_users").planned == 1


def test_the_lock_is_released_when_a_pass_ends_even_by_raising(fake, rp, tmp_path):
    path = str(tmp_path / "journal.sqlite3")
    fake.fault("GET", "/v1/me", status=401, code="invalid_credentials")
    with Journal(path) as first, Journal(path) as second:
        with pytest.raises(AuthenticationError):
            SyncRunner(rp, backend(), journal=first).run_once()
        assert SyncRunner(rp, backend(), journal=second).run_once().ok


def test_a_queue_the_backend_does_not_handle_is_never_fetched(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    fake.put(REMOVE, membership(1))
    report = runner(backend(merge_people=Calls(Done()))).run_once()
    assert "/v1/tasks/remove_project_account_users" not in fake.read_paths()
    assert report.queue("tasks.remove_project_account_users").not_handled
    assert report.queue("notifications.merged_users").handled == 1
    assert len(fake.queues[REMOVE]) == 1


def test_an_empty_queue_is_never_fetched(fake, runner):
    report = runner(backend(merge_people=Calls(Done()), disable_membership=Calls(Done()))).run_once()
    assert "/v1/notifications/merged_users" not in fake.read_paths()
    assert report.queue("notifications.merged_users").empty
    assert report.ok


def test_a_base_backend_handles_nothing(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    report = runner(SiteBackend()).run_once()
    assert all(q.not_handled for q in report.queues)
    assert fake.writes == []


def test_a_backend_that_implements_everything_reaches_every_queue(fake, runner):
    names = [n for n in dir(SiteBackend) if not n.startswith("_")]
    report = runner(backend(**{n: Calls(Done()) for n in names})).run_once()
    assert len(report.queues) == len(names) == 14
    assert not any(q.not_handled for q in report.queues)


def test_a_crashed_write_replays_with_the_same_key_next_pass(fake, runner, journal):
    fake.put(REMOVE, membership(1, revision="rev-1"))
    fake.fault("PATCH", PAU + "1", raises=httpx.ReadTimeout("cut off"))
    engine = runner(backend(disable_membership=Calls(Done())))
    first = engine.run_once()
    assert not first.ok
    assert journal.pending() == 1
    second = engine.run_once()
    assert second.ok
    attempt, replay = fake.writes
    assert attempt.key == replay.key
    assert (attempt.json, attempt.revision) == (replay.json, replay.revision)
    assert journal.pending() == 0


def test_a_server_error_also_replays_with_the_same_key(fake, runner):
    fake.put(REMOVE, membership(1))
    fake.fault("PATCH", PAU + "1", status=500, code="internal_error")
    engine = runner(backend(disable_membership=Calls(Done())))
    engine.run_once()
    engine.run_once()
    assert fake.writes[0].key == fake.writes[1].key


def test_a_changed_intent_gets_a_fresh_key(fake, runner):
    fake.put(REMOVE, membership(1, revision="rev-1"))
    fake.fault("PATCH", PAU + "1", raises=httpx.ReadTimeout("cut off"))
    runner(backend(disable_membership=Calls(Done()))).run_once()
    fake.queues[REMOVE] = [membership(1, revision="rev-2")]
    runner(backend(disable_membership=Calls(Done()))).run_once()
    assert fake.writes[0].key != fake.writes[1].key


def test_a_second_pass_over_an_emptied_api_writes_nothing(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    fake.put("notifications/suspended_users", suspended(1))
    fake.put(REMOVE, membership(1))
    fake.put("tasks/unmapped_users", unmapped_user(5))
    fake.put("tasks/add_project_account_users", membership(2))
    engine = runner(
        backend(
            merge_people=Calls(Done()),
            suspension_changed=Calls(Done()),
            disable_membership=Calls(Done()),
            ensure_person=Calls(PersonMapped(rp_person_id="p", usernames={1: "u"})),
            provision_membership=Calls(Provisioned()),
        )
    )
    first = engine.run_once()
    written = len(fake.writes)
    assert first.handled == 5 and first.ok
    second = engine.run_once()
    assert len(fake.writes) == written
    assert second.handled == 0 and second.ok
    assert all(q.empty or q.not_handled for q in second.queues)
    assert not any(q.handled or q.failed for q in second.queues)


def test_many_items_are_drained_across_pages(fake, runner):
    fake.put("notifications/merged_users", *[merged(i) for i in range(1, 6)])
    calls = Calls(Done())
    report = runner(backend(merge_people=calls), page_size=2).run_once()
    assert len(calls.seen) == 5
    assert report.handled == 5
    assert 2 in fake.page_limits
    assert fake.queues["notifications/merged_users"] == []


def test_only_the_chosen_queues_run(fake, runner):
    fake.put("notifications/merged_users", merged(1))
    fake.put(REMOVE, membership(1))
    both = backend(merge_people=Calls(Done()), disable_membership=Calls(Done()))
    report = runner(both, queues=["tasks.remove_project_account_users"]).run_once()
    assert [q.name for q in report.queues] == ["tasks.remove_project_account_users"]
    assert [w.path for w in fake.writes] == [PAU + "1"]


def test_an_unknown_queue_name_is_refused(rp, journal):
    with pytest.raises(ValueError, match="tasks.nope"):
        SyncRunner(rp, SiteBackend(), journal=journal, queues=["tasks.nope"])


def test_the_summary_names_each_failure(fake, runner):
    fake.put(REMOVE, membership(1))
    report = runner(backend(disable_membership=explode)).run_once()
    text = report.summary()
    assert "tasks.remove_project_account_users: handled 0, skipped 0, stale 0, failed 1" in text
    assert "FAILED tasks.remove_project_account_users project_account_user_id=1: RuntimeError" in text
