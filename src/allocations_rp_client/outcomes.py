"""What a backend method returns. The runner turns each outcome into the API write."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Union

from allocations_rp_api_sdk.models import ResourceUserStateSyncItem


@dataclass(frozen=True)
class Done:
    """The work is finished. The queue's final answer (see the README table)."""


@dataclass(frozen=True)
class PersonMapped:
    """An unmapped user is handled.

    ``rp_person_id`` is your ID for the person. It is sent only when the user's
    ``needs_rp_person_id`` is true. ``usernames`` maps a ``resource_id`` to the
    username you created there; only the resources the user still needs a username on are sent.
    """

    rp_person_id: str | None = None
    usernames: Mapping[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProjectMapped:
    """An unmapped project is handled. ``rp_project_id`` is your ID for it."""

    rp_project_id: str


@dataclass(frozen=True)
class Provisioned:
    """A membership exists. The mapping and username may ride on the same PATCH."""

    rp_person_id: str | None = None
    resource_username: str | None = None


@dataclass(frozen=True)
class Hold:
    """Not yet. Sent as ``on-hold``, with the queue's ``rp_operation`` where it has one.

    The item is offered again on every pass. The same hold again writes nothing.
    """

    reason: str


@dataclass(frozen=True)
class InProgress:
    """Being worked on. Sent as ``in-progress``, with the queue's ``rp_operation`` where it has one.

    The item is offered again on every pass. The same answer again writes nothing.
    """

    reason: str | None = None


@dataclass(frozen=True)
class Decline:
    """Will not be done. Sent as ``declined`` with the reason."""

    reason: str


@dataclass(frozen=True)
class Skip:
    """Write nothing. The item stays queued and is offered again on the next pass."""

    reason: str | None = None


@dataclass(frozen=True)
class SyncStates:
    """The site's user states for one resource, built from what ``resource_user_states`` returns."""

    items: tuple[ResourceUserStateSyncItem | dict[str, Any], ...]


Outcome = Union[Done, PersonMapped, ProjectMapped, Provisioned, Hold, InProgress, Decline, Skip, SyncStates]


def sync_outcome(returned: Iterable[ResourceUserStateSyncItem | dict[str, Any]] | None) -> Outcome:
    """Read the return value of ``resource_user_states``.

    ``None`` skips. An empty list also skips: with ``missing`` set it would clear or
    disable every person, and a site that means that should say so with a real list.
    """
    if returned is None:
        return Skip()
    items = tuple(returned)
    if not items:
        return Skip("empty list")
    return SyncStates(items)


def always_done(_returned: object) -> Outcome:
    """The return value is ignored (``review_exception``)."""
    return Done()
