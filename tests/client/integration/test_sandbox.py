"""Run the runner against a sandbox deployment.

RP_API_INTEGRATION=1 RP_API_URL=... RP_API_SITE=... RP_API_KEY=... uv run pytest tests/integration
"""

from allocations_rp_client import Done, Journal, PersonMapped, ProjectMapped, Provisioned, SiteBackend, SyncRunner


class DemoBackend(SiteBackend):
    """Answers the queues a new project produces. It leaves user states and exceptions alone."""

    def ensure_person(self, user):
        usernames = {r.resource_id: f"demo{user.person_id}" for r in user.username_needed_for_resources or []}
        return PersonMapped(rp_person_id=f"demo-{user.person_id}", usernames=usernames)

    def ensure_project(self, project):
        return ProjectMapped(rp_project_id=f"demo-{project.project_id}")

    def provision_allocation(self, allocation):
        return Done()

    def activate_account(self, account):
        return Done()

    def provision_membership(self, membership):
        return Provisioned()

    def update_person(self, notification):
        return Done()

    def update_project(self, project):
        return Done()

    def merge_people(self, notification):
        return Done()

    def suspension_changed(self, notification):
        return Done()


def test_two_passes_over_a_new_project(client):
    run = client.sandbox.runs.create(scenario="new_project", seed=1)
    try:
        runner = SyncRunner(client, DemoBackend(), journal=Journal(":memory:"))
        first = runner.run_once()
        assert first.ok, first.summary()
        assert first.handled > 0, first.summary()
        second = runner.run_once()
        assert second.handled == 0, second.summary()
        assert second.ok, second.summary()
    finally:
        client.sandbox.runs.delete(run.run.id)
