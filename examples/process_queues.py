"""Work every Allocations RP API queue for one site. Copy this file and fill in the `# SITE:` blanks.

Each method of `MySite` is one kind of work only your site can do. Leave a method
out (delete it or keep the default) and the runner never reads that queue. Each
method returns an outcome. The runner turns it into the right API write.

Run one pass:      python process_queues.py
See the plan only: python process_queues.py --dry-run

A pass handles what is waiting now and exits. Run it on a schedule, every few
minutes. If the last pass is still running, the new one says so and exits.

Until you fill in `SiteSystem` every handled item fails and nothing is acknowledged,
so the template is safe to run.
"""

import logging
import sys
from pathlib import Path

from allocations_rp_client import (
    Decline,
    Done,
    Hold,
    InProgress,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    PassAlreadyRunning,
    SiteBackend,
    load_settings,
)


class SiteSystem:
    """SITE: your site's own systems. Replace each body with calls to your database, LDAP or scheduler."""

    def find_or_create_person(self, user):
        """SITE: find the person by `user.central_username` or `user.email`, else create them. Return your ID."""
        raise NotImplementedError("SITE: find or create the person")

    def create_username(self, user, resource_id):
        """SITE: create the person's login on this resource and return the username."""
        raise NotImplementedError("SITE: create the username")

    def find_or_create_project(self, project):
        """SITE: find the project by `project.grant_number`, else create it. Return your ID."""
        raise NotImplementedError("SITE: find or create the project")

    def update_person(self, notification):
        """SITE: copy the changed profile fields (`notification.history`) to your records."""
        raise NotImplementedError("SITE: update the person")

    def update_project(self, project):
        """SITE: copy the changed project fields (`project.history`) to your records."""
        raise NotImplementedError("SITE: update the project")

    def create_allocation(self, allocation):
        """SITE: create the allocation for `allocation.project` on `allocation.resource_id`, for the dates and amount given."""
        raise NotImplementedError("SITE: create the allocation")

    def change_allocation(self, action, resource):
        """SITE: apply `action.operation` to the allocation of `action.project`: an amount change, new dates, or both."""
        raise NotImplementedError("SITE: change the allocation")

    def set_account_active(self, account, active):
        """SITE: turn the account of `account.project` on or off on `account.resource_id`.

        When turning it off, cancel unfinished setup if `account.cancel_provisioning` is true.
        """
        raise NotImplementedError("SITE: switch the account")

    def create_membership(self, membership):
        """SITE: give `membership.user` an account on `membership.project`. Return their username on the resource."""
        raise NotImplementedError("SITE: create the membership")

    def disable_membership(self, membership):
        """SITE: turn off the account `membership.user` has on `membership.project`. Cancel unfinished setup when `membership.cancel_provisioning`."""
        raise NotImplementedError("SITE: disable the membership")

    def record_merge(self, notification):
        """SITE: note that `notification.delete_person_id` is now `notification.keep_person_id`."""
        raise NotImplementedError("SITE: record the merge")

    def note_suspension(self, notification):
        """SITE: note the person's suspension or reinstatement (`notification.suspension_state`)."""
        raise NotImplementedError("SITE: note the suspension")

    def user_states(self, resource):
        """SITE: return a list of `{"person_id": ..., "resource_user_state": "allowed"}` for the resource, or None."""
        return None


class MySite(SiteBackend):
    def __init__(self):
        self.site = SiteSystem()

    # -- notifications and removals: access is taken away before anything is granted --

    def merge_people(self, notification):
        self.site.record_merge(notification)  # SITE: site work
        return Done()

    def suspension_changed(self, notification):
        self.site.note_suspension(notification)  # SITE: site work
        return Done()

    def disable_membership(self, membership):
        self.site.disable_membership(membership)  # SITE: site work
        # SITE: return InProgress() while cancelling takes time, or Hold("reason") for a grace period
        return Done()

    def deactivate_account(self, account):
        self.site.set_account_active(account, False)  # SITE: site work
        # SITE: return Hold("reason") to keep it running for now, or Decline("reason") to refuse the project
        return Done()

    # -- people and projects: identities come before the accounts that need them --

    def update_person(self, notification):
        self.site.update_person(notification)  # SITE: site work
        return Done()

    def ensure_person(self, user):
        person_id = self.site.find_or_create_person(user)  # SITE: site work
        usernames = {
            resource.resource_id: self.site.create_username(user, resource.resource_id)  # SITE: site work
            for resource in user.username_needed_for_resources or []
        }
        return PersonMapped(rp_person_id=str(person_id), usernames=usernames)

    def resource_user_states(self, resource):
        return self.site.user_states(resource)  # SITE: site work

    def update_project(self, project):
        self.site.update_project(project)  # SITE: site work
        return Done()

    def ensure_project(self, project):
        project_id = self.site.find_or_create_project(project)  # SITE: site work
        return ProjectMapped(rp_project_id=str(project_id))

    # -- allocations, accounts and memberships --

    def provision_allocation(self, allocation):
        self.site.create_allocation(allocation)  # SITE: site work
        # SITE: do not give users access before allocation.start_date
        return Done()

    def apply_action(self, action, resource):
        self.site.change_allocation(action, resource)  # SITE: site work
        return Done()

    def activate_account(self, account):
        self.site.set_account_active(account, True)  # SITE: site work
        return Done()

    def provision_membership(self, membership):
        username = self.site.create_membership(membership)  # SITE: site work
        # SITE: return Hold("reason") while the person finishes training or paperwork
        return Provisioned(resource_username=username)

    def review_exception(self, exception):
        # SITE: log it or alert someone. ACCESS staff clear exceptions; there is nothing to answer.
        logging.getLogger("process_queues").warning("exception %s: %s", exception.kind, exception.reason)


def main(argv):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = load_settings(Path(__file__).with_name("config.toml"))
    with settings.client() as rp:
        runner = settings.runner(rp, MySite(**settings.backend_options), dry_run="--dry-run" in argv)
        try:
            report = runner.run_once()
        except PassAlreadyRunning as running:
            print(running, file=sys.stderr)
            return 0
    print(report.summary())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
