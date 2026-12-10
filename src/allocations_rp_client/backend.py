"""The site interface: one method per kind of work only the site can do.

Subclass ``SiteBackend`` and override the methods you need. A method you do not
override means "this queue is not handled": the runner never reads that queue.
Each docstring says what the site must do, which fields matter and which
outcomes the method may return. Any other return value is a failure for that
item. Raise an exception to report a failure; the item stays queued.

Never call the API for queue work from here. The runner owns ordering,
revisions, idempotency keys and acknowledgements.

Task items carry whole records. Account, membership, allocation and action
items have ``project`` (title, ``grant_number``, PI, and ``rp_project_id`` once
you have mapped it). Membership items have ``user`` (name, email,
``central_username`` and ``rp_person_ids``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from allocations_rp_api_sdk import models as m

from .outcomes import (
    Decline,
    Done,
    Hold,
    InProgress,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    Skip,
)


class SiteBackend:
    """Base class for a site's backend. Every method is optional.

    Items you held or marked in progress come back on every pass, so you can
    finish them with ``Done`` (or ``Provisioned``) when the work is done.
    """

    def merge_people(self, notification: m.MergedUserNotification) -> Done | Skip:
        """Two ACCESS people were merged into one.

        ``notification.keep_person_id`` is the person that remains and
        ``delete_person_id`` the one that is gone. ``keep_rp_person_id`` and
        ``delete_rp_person_id`` are your IDs for them when you had mapped both.
        The removed person's mappings and accounts now belong to the kept person
        (``notification.user.rp_person_ids`` lists them all). You do not need to
        merge anything locally; note it if your records care.

        Return ``Done()`` to acknowledge. Acknowledge only after your own update
        succeeded.
        """
        raise NotImplementedError

    def suspension_changed(self, notification: m.SuspendedUserNotification) -> Done | Skip:
        """A person was suspended or reinstated across ACCESS.

        ``notification.suspension_state`` is ``suspended`` or ``reinstated`` and
        ``notification.user`` is the person. A suspended person's accounts also
        arrive in the remove-membership queue, so treat this as advance notice.

        Return ``Done()`` to acknowledge.
        """
        raise NotImplementedError

    def disable_membership(
        self, membership: m.RemoveProjectAccountUserTask
    ) -> Done | Hold | InProgress | Skip:
        """A person's account on a project should be turned off.

        ``membership.user`` is the person, ``membership.project`` the project and
        ``membership.resource_id`` the resource.
        ``membership.reason`` says why (``user suspended``, ``removed from
        project``, ``allocation inactive``). When ``membership.cancel_provisioning``
        is true you never confirmed the account: cancel any unfinished setup and
        disable any partial account. Confirm with ``Done()`` even if no account was
        ever created.

        ``Done()`` records ``disabled``. ``InProgress()`` while cancelling takes
        time. ``Hold(reason)`` keeps the account running (a grace period) and is
        only right for ``allocation inactive``. Holds are sent with
        ``rp_operation=disable`` and hide the task until you answer ``Done()``.
        """
        raise NotImplementedError

    def deactivate_account(
        self, account: m.DeactivateProjectAccountTask
    ) -> Done | Hold | InProgress | Decline | Skip:
        """A project account should be turned off on the resource.

        ``account.resource_id`` and ``account.project_account_id`` identify it, and
        ``account.project`` is the project.
        When ``account.cancel_provisioning`` is true you never confirmed the
        account: cancel any unfinished setup, then confirm.

        ``Done()`` records ``inactive``. ``InProgress()`` while it takes time.
        ``Hold(reason)`` keeps the account running, for example during a grace
        period; the hold is sent with ``rp_operation=deactivate``. ``Decline(reason)``
        says you will never host the project here; the runner first reads the decline
        preview and logs what else it declines.
        """
        raise NotImplementedError

    def update_person(self, notification: m.ModifiedUserNotification) -> Done | Skip:
        """A person's profile changed.

        ``notification.history`` lists each change (``changes`` maps a field to
        its ``old`` and ``new``). ``notification.notification_version`` is the
        version the runner acknowledges.

        Return ``Done()`` once your local copy is updated.
        """
        raise NotImplementedError

    def ensure_person(self, user: m.UnmappedUserResponse) -> PersonMapped | Skip:
        """A person with an account on your resources lacks your ID or a username.

        Create or find the person locally. When ``user.needs_rp_person_id`` is
        true, return your ID as ``rp_person_id``. For each resource in
        ``user.username_needed_for_resources`` return the username you created
        in ``usernames``, keyed by ``resource_id``. A resource you leave out stays
        needed, and the person is offered again next pass.

        This method may run again for the same person, so find or create.
        """
        raise NotImplementedError

    def resource_user_states(
        self, resource: m.ResourceResponse
    ) -> Iterable[m.ResourceUserStateSyncItem | dict[str, Any]] | None:
        """Your list of user states on one of your resources.

        Return every person's state as you have it, each a
        ``ResourceUserStateSyncItem`` (or dict) naming the person by ``person_id``
        or ``rp_person_id``, with ``resource_user_state`` and optional ``comment``.
        ACCESS is brought in line with the list. Return ``None`` or an empty list to skip
        this resource. With ``missing`` set on the runner, people you leave out are
        cleared (``"clear"``) or, if enabled, disabled (``"disable"``), so only set it
        when the list is complete.

        Unlike the queues this runs every pass; an unchanged list changes nothing.
        """
        raise NotImplementedError

    def update_project(self, project: m.ProjectResponse) -> Done | Skip:
        """A project changed.

        ``project.history`` lists each change. ``project.project_users`` and
        ``project.project_accounts`` are present when requested.

        Return ``Done()`` once your local copy is updated.
        """
        raise NotImplementedError

    def ensure_project(self, project: m.UnmappedProjectTask) -> ProjectMapped | Skip:
        """A project on your resources lacks your ID for it.

        ``project.grant_number``, ``title`` and ``pi`` identify it. Create or find
        the project locally and return your ID as
        ``ProjectMapped(rp_project_id)``. This method may run again for the same
        project, so find or create.
        """
        raise NotImplementedError

    def provision_allocation(
        self, allocation: m.AllocationTask
    ) -> Done | Hold | InProgress | Decline | Skip:
        """A new award to set up: a new project on a resource, or a renewal.

        ``allocation.resource_id``, ``start_date``, ``end_date`` and
        ``initial_allocation`` say what to create, and ``allocation.project`` is
        the project it belongs to. It may arrive before
        ``start_date``; provision it then, but do not give users access before
        ``start_date``.

        ``Done()`` records ``provisioned`` and turns a pending project account
        active. ``Hold(reason)`` or ``InProgress()`` while you work. ``Decline(reason)``
        refuses it.
        """
        raise NotImplementedError

    def apply_action(
        self, action: m.ActionTask, resource: m.ActionResourceTask
    ) -> Done | Hold | InProgress | Decline | Skip:
        """A change to an existing allocation, for one of your resources.

        Called once per unanswered entry in ``action.resources``. ``action.project``
        is the project. ``action.operation``
        says what to do: ``allocate``, ``change_allocation`` (a supplement, transfer
        or adjustment), ``change_dates`` (an extension) or ``none``.
        ``resource.allocation_change_amount`` is the change to the current amount,
        negative on the giving side of a transfer and ``None`` for dates only.

        ``Done()`` records ``provisioned``. Hold, InProgress and Decline are as for
        ``provision_allocation``. Actions take no ``rp_operation``.
        """
        raise NotImplementedError

    def activate_account(
        self, account: m.ProjectAccountTask
    ) -> Done | Hold | InProgress | Decline | Skip:
        """A project account should be turned on.

        ``account.resource_id`` and ``account.project_account_id`` identify it, and
        ``account.project`` is the project.
        A pending account you never answered also arrives here when ACCESS has it
        active: answer ``Done()`` even if your local account already matches.

        ``Done()`` records ``active``. ``Hold`` and ``InProgress`` are sent with
        ``rp_operation=activate``. To refuse an account ACCESS has active, call the
        SDK yourself with ``inactive`` and a reason.
        """
        raise NotImplementedError

    def provision_membership(
        self, membership: m.ProjectAccountUserTask
    ) -> Provisioned | Hold | InProgress | Decline | Skip:
        """A person needs an account on a project.

        ``membership.user`` is the person, ``membership.project`` the project and
        ``membership.resource_id`` the resource.
        Create the account, then return ``Provisioned()``. ``provisioned`` needs the
        person's username, mapped earlier by ``ensure_person`` or sent here as
        ``resource_username``; ``rp_person_id`` may ride along too.

        ``Hold(reason)`` and ``InProgress()`` are sent with ``rp_operation=provision``
        (for example while the person finishes training). ``Decline(reason)`` refuses.
        """
        raise NotImplementedError

    def review_exception(self, exception: m.RpStateException) -> object:
        """One of your answers that contradicts ACCESS and awaits ACCESS staff.

        Informational: there is nothing to clear. Log it, alert someone, or ignore
        it. The return value is ignored.
        """
        raise NotImplementedError
