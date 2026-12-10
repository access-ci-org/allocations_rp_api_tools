"""Walk every catalog scenario with the runner and let the sandbox's own checks judge it.

The backend answers each item the way the current step's ``wait_for`` asks
(hold, in progress, decline, or done). The sandbox advances only when those
checks hold, so a scenario that reaches ``complete`` means the runner wrote
what the contract expects at every step. A few steps ask the site to change an
account on its own initiative, with no task behind it; the walk makes those
writes with the SDK, as a site would.
"""

from allocations_rp_api_sdk import APIStatusError, revision_of

from allocations_rp_client import (
    Decline,
    Done,
    Hold,
    InProgress,
    Journal,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    SiteBackend,
    SyncRunner,
)

ANSWERS = {"on-hold": Hold("sandbox hold"), "in-progress": InProgress(), "declined": Decline("sandbox decline")}


class StepDriven(SiteBackend):
    """Answers what the current step waits for; anything else is finished."""

    def __init__(self) -> None:
        self.want: dict[tuple[str, int], str] = {}
        self.offered: set[tuple[str, int]] = set()

    def _answer(self, kind, ident, finished):
        self.offered.add((kind, ident))
        return ANSWERS.get(self.want.get((kind, ident)), finished)

    def merge_people(self, notification):
        return Done()

    def suspension_changed(self, notification):
        return Done()

    def update_person(self, notification):
        return Done()

    def update_project(self, project):
        return Done()

    def ensure_person(self, user):
        usernames = {r.resource_id: f"u{user.person_id}" for r in user.username_needed_for_resources or []}
        return PersonMapped(rp_person_id=f"local-{user.person_id}", usernames=usernames)

    def ensure_project(self, project):
        return ProjectMapped(rp_project_id=f"local-{project.project_id}")

    def provision_allocation(self, allocation):
        return self._answer("action_resource", allocation.allocating_action.action_resource_id, Done())

    def apply_action(self, action, entry):
        return self._answer("action_resource", entry.action_resource_id, Done())

    def deactivate_account(self, account):
        return self._answer("account", account.project_account_id, Done())

    def activate_account(self, account):
        return self._answer("account", account.project_account_id, Done())

    def disable_membership(self, membership):
        return self._answer("membership", membership.project_account_user_id, Done())

    def provision_membership(self, membership):
        return self._answer("membership", membership.project_account_user_id, Provisioned())

    def review_exception(self, exception):
        pass


def _current(client, run_id):
    run = client.sandbox.runs.get(run_id)
    return run, next((s for s in run.steps if s.state == "current"), None)


def _advanced(client, run_id) -> bool:
    try:
        client.sandbox.runs.advance(run_id)
        return True
    except APIStatusError as error:
        if error.code != "wait_not_met":
            raise
        return False


def _change_account_on_own_initiative(client, step, offered) -> bool:
    changed = False
    for check in step.wait_for:
        subject, state = check.subject, check.expect.get("rp_state")
        if check.met or subject is None or subject.kind != "account" or state is None:
            continue
        if (subject.kind, subject.id) in offered:
            continue
        account = client.project_accounts.get(subject.id)
        extra = {"reason": "sandbox"} if state in ("inactive", "declined") else {}
        client.project_accounts.update(subject.id, rp_state=state, expected_revision=revision_of(account), **extra)
        changed = True
    return changed


def _walk(client, scenario) -> str | None:
    """None when the scenario completes, else what stopped it."""
    run_id = client.sandbox.runs.create(scenario=scenario, seed=1).run.id
    backend = StepDriven()
    runner = SyncRunner(client, backend, journal=Journal(":memory:"))
    try:
        while True:
            run, step = _current(client, run_id)
            if run.run.status == "complete":
                return None
            backend.want = {(c.subject.kind, c.subject.id): c.expect.get("rp_state") for c in step.wait_for if c.subject}
            backend.offered = set()
            for _ in range(2):
                report = runner.run_once()
                if not report.ok:
                    return f"step {step.number}: {report.summary()}"
                if _advanced(client, run_id):
                    break
            else:
                _, step = _current(client, run_id)
                if _change_account_on_own_initiative(client, step, backend.offered) and _advanced(client, run_id):
                    continue
                _, step = _current(client, run_id)
                unmet = "; ".join(c.description for c in step.wait_for if not c.met)
                return f"step {step.number} ({step.title}): {unmet}"
    finally:
        client.sandbox.runs.delete(run_id)


def test_every_catalog_scenario_completes(client):
    stopped = {s.name: _walk(client, s.name) for s in client.sandbox.scenarios.iter()}
    assert stopped, "the sandbox catalog is empty"
    assert not {name: why for name, why in stopped.items() if why}
