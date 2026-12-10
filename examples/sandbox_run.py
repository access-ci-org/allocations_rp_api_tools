"""Walk sandbox scenarios with the runner: python sandbox_run.py [SCENARIO ...]

For each scenario (all of them when none is named), start a run, then repeat:
one runner pass, then advance the run without forcing. The sandbox advances only
when the step's ``wait_for`` checks hold, so a scenario that reaches ``complete``
means the runner answered every step the way the contract expects. When a wait
is not met, the unmet checks and their hints are printed and the scenario stops.
The run is deleted afterwards. Needs a sandbox deployment.

Swap ``Demo`` for your own backend to see how it does on the same scenarios.
"""

import sys

from allocations_rp_api_sdk import APIStatusError, Client
from allocations_rp_client import (
    Done,
    Journal,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    SiteBackend,
    SyncRunner,
)


class Demo(SiteBackend):
    """Says yes to everything."""

    def merge_people(self, notification):
        return Done()

    def suspension_changed(self, notification):
        return Done()

    def disable_membership(self, membership):
        return Done()

    def deactivate_account(self, account):
        return Done()

    def update_person(self, notification):
        return Done()

    def ensure_person(self, user):
        usernames = {r.resource_id: f"u{user.person_id}" for r in user.username_needed_for_resources or []}
        return PersonMapped(rp_person_id=f"local-{user.person_id}", usernames=usernames)

    def update_project(self, project):
        return Done()

    def ensure_project(self, project):
        return ProjectMapped(rp_project_id=f"local-{project.project_id}")

    def provision_allocation(self, allocation):
        return Done()

    def apply_action(self, action, resource):
        return Done()

    def activate_account(self, account):
        return Done()

    def provision_membership(self, membership):
        return Provisioned()

    def review_exception(self, exception):
        print(f"    exception: {exception}")


def walk(rp: Client, scenario: str) -> bool:
    run = rp.sandbox.runs.create(scenario=scenario, seed=1)
    run_id, steps = run.run.id, run.run.step_count
    runner = SyncRunner(rp, Demo(), journal=Journal(":memory:"))
    print(f"{scenario}: {steps} steps")
    try:
        while run.run.status != "complete":
            report = runner.run_once()
            if not report.ok:
                print("  " + report.summary().replace("\n", "\n  "))
                return False
            try:
                run = rp.sandbox.runs.advance(run_id)
            except APIStatusError as error:
                if error.code != "wait_not_met":
                    raise
                current = rp.sandbox.runs.get(run_id)
                step = next(s for s in current.steps if s.state == "current")
                print(f"  step {step.number} ({step.title}): wait not met")
                for check in step.wait_for:
                    if not check.met:
                        hint = check.hint and (check.hint.note or f"{check.hint.method} {check.hint.path}")
                        print(f"    - {check.description}" + (f" [hint: {hint}]" if hint else ""))
                return False
            if run.error is not None:
                print(f"  step {run.error.step} failed: {run.error.message}")
                return False
        print("  complete")
        return True
    finally:
        rp.sandbox.runs.delete(run_id)


if __name__ == "__main__":
    with Client() as rp:
        names = sys.argv[1:] or [s.name for s in rp.sandbox.scenarios.iter()]
        results = {name: walk(rp, name) for name in names}
    print(f"\n{sum(results.values())} of {len(results)} scenarios complete")
    sys.exit(0 if all(results.values()) else 1)
