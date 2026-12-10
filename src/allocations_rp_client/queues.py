"""The queue registry: one row per queue, in pass order.

A row says how to read a queue, which backend method handles an item, which
outcomes it accepts and how an outcome becomes a write. The runner walks this
table and has no per-queue branches. Adding a queue is adding a row.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from allocations_rp_api_sdk import revision_of

from .journal import Writer
from .outcomes import (
    Decline,
    Done,
    Hold,
    InProgress,
    Outcome,
    PersonMapped,
    ProjectMapped,
    Provisioned,
    Skip,
    SyncStates,
    always_done,
    sync_outcome,
)

if TYPE_CHECKING:
    from allocations_rp_api_sdk import Client

log = logging.getLogger("allocations_rp_client")


@dataclass(frozen=True)
class Context:
    """What an answer function needs to write."""

    rp: Client
    writer: Writer
    missing: Literal["clear", "disable"] | None = None
    missing_comment: str | None = None


@dataclass(frozen=True)
class Unit:
    """One call to the backend: the arguments it takes and the item its answer is for."""

    item: Any
    args: tuple[Any, ...]
    ids: Mapping[str, Any]


Answer = Callable[[Context, Unit, Outcome], bool]
"""Write the answer for one unit. Returns whether anything was written."""

HELD_STATES = ("on-hold", "in-progress")
SHOW_HELD = {"include_on_hold": True, "include_in_progress": True}
"""Held items are hidden by default. The runner asks for them so a site can move them on."""


def _single(ids: Callable[[Any], Mapping[str, Any]]) -> Callable[[Any], Iterable[Unit]]:
    def units(item: Any) -> Iterable[Unit]:
        return [Unit(item, (item,), ids(item))]

    return units


@dataclass(frozen=True)
class QueueSpec:
    """One queue and everything the runner needs to work it."""

    name: str
    method: str
    accepts: tuple[type, ...]
    units: Callable[[Any], Iterable[Unit]]
    answer: Answer | None
    query: Mapping[str, Any] = field(default_factory=dict)
    mode: str = "drain"
    adapt: Callable[[Any], Outcome] = lambda returned: returned
    read: Callable[[Client, int], Iterator[Any]] | None = None
    every_pass: bool = False

    @property
    def kind(self) -> str:
        return self.name.split(".")[0]

    @property
    def route_suffix(self) -> str:
        return "/" + self.name.replace(".", "/")

    def open(self, rp: Client, page_size: int) -> Iterator[Any]:
        if self.read is not None:
            return self.read(rp, page_size)
        namespace: Any = rp
        for part in self.name.split("."):
            namespace = getattr(namespace, part)
        return getattr(namespace, self.mode)(limit=page_size, **self.query)


def _state(outcome: Outcome, final: str, operation: str | None) -> tuple[str, dict[str, Any]]:
    """Turn an outcome into ``rp_state`` and the optional body fields."""
    held = {} if operation is None else {"rp_operation": operation}
    match outcome:
        case Done():
            return final, {}
        case Provisioned(rp_person_id=person, resource_username=username):
            extra = {"rp_person_id": person, "resource_username": username}
            return final, {k: v for k, v in extra.items() if v is not None}
        case Hold(reason=reason):
            return "on-hold", {**held, "reason": reason}
        case InProgress(reason=reason):
            return "in-progress", {**held, **({} if reason is None else {"reason": reason})}
        case Decline(reason=reason):
            return "declined", {"reason": reason}
    raise TypeError(f"no state for {type(outcome).__name__}")


def _unchanged(current: Any, state: str, extra: Mapping[str, Any]) -> bool:
    """Whether a hold or in-progress answer repeats what the item already records."""
    if state not in HELD_STATES or current.rp_state != state:
        return False
    operation = extra.get("rp_operation")
    if operation is not None and getattr(current, "rp_operation", None) != operation:
        return False
    reason = extra.get("reason")
    return reason is None or reason == current.rp_state_reason


def _answer_membership(ctx: Context, unit: Unit, outcome: Outcome, *, final: str, operation: str) -> bool:
    pau = unit.item
    state, extra = _state(outcome, final, operation)
    if _unchanged(pau, state, extra):
        return False
    revision = revision_of(pau)
    target = (pau.project_account_user_id,)
    ctx.writer.send(
        "project_account_users.update",
        lambda key: ctx.rp.project_account_users.update(
            pau.project_account_user_id,
            rp_state=state,
            expected_revision=revision,
            idempotency_key=key,
            **extra,
        ),
        target=target,
        body={"rp_state": state, **extra},
        revision=revision,
    )
    return True


def _answer_account(ctx: Context, unit: Unit, outcome: Outcome, *, final: str, operation: str) -> bool:
    account = unit.item
    state, extra = _state(outcome, final, operation)
    if _unchanged(account, state, extra):
        return False
    revision = revision_of(account)
    if isinstance(outcome, Decline):
        preview = ctx.rp.project_accounts.decline_preview(account.project_account_id)
        log.warning(
            "declining project account %s also declines %s action resources: %s",
            account.project_account_id,
            preview.affected_count,
            "; ".join(preview.consequences) or "no other consequences",
        )
        revision = preview.source_revision
    ctx.writer.send(
        "project_accounts.update",
        lambda key: ctx.rp.project_accounts.update(
            account.project_account_id,
            rp_state=state,
            expected_revision=revision,
            idempotency_key=key,
            **extra,
        ),
        target=(account.project_account_id,),
        body={"rp_state": state, **extra},
        revision=revision,
    )
    return True


def _patch_action_resource(ctx: Context, current: Any, outcome: Outcome) -> bool:
    action_resource_id, revision = current.action_resource_id, current.write_revision
    state, extra = _state(outcome, "provisioned", None)
    if _unchanged(current, state, extra):
        return False
    if revision is None:
        raise ValueError(f"action resource {action_resource_id} came without a write revision")
    ctx.writer.send(
        "action_resources.update",
        lambda key: ctx.rp.action_resources.update(
            action_resource_id,
            rp_state=state,
            expected_revision=revision,
            idempotency_key=key,
            **extra,
        ),
        target=(action_resource_id,),
        body={"rp_state": state, **extra},
        revision=revision,
    )
    return True


def _answer_allocation(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
    acting = unit.item.allocating_action
    if acting is None:
        raise ValueError(f"allocation {unit.item.allocation_id} has no allocating action to answer")
    return _patch_action_resource(ctx, acting, outcome)


def _answer_action(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
    return _patch_action_resource(ctx, unit.item, outcome)


def _action_units(action: Any) -> Iterable[Unit]:
    for entry in action.resources or []:
        if entry.rp_state == "pending" or entry.rp_state in HELD_STATES:
            ids = {"action_id": action.action_id, "action_resource_id": entry.action_resource_id}
            yield Unit(entry, (action, entry), ids)


def _answer_person(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
    user, rp, writer = unit.item, ctx.rp, ctx.writer
    assert isinstance(outcome, PersonMapped)
    writes = 0
    if user.needs_rp_person_id:
        if not outcome.rp_person_id:
            raise ValueError(f"person {user.person_id} needs an rp_person_id and the outcome has none")
        writer.send(
            "users.maps.create",
            lambda key: rp.users.maps.create(user.person_id, rp_person_id=outcome.rp_person_id, idempotency_key=key),
            target=(user.person_id,),
            body={"rp_person_id": outcome.rp_person_id},
        )
        writes += 1
    for resource in user.username_needed_for_resources or []:
        username = outcome.usernames.get(resource.resource_id)
        if username is None:
            continue
        writer.send(
            "resource_user_accounts.create",
            lambda key, r=resource, name=username: rp.resource_user_accounts.create(
                person_id=user.person_id, resource_id=r.resource_id, resource_username=name, idempotency_key=key
            ),
            body={"person_id": user.person_id, "resource_id": resource.resource_id, "resource_username": username},
        )
        writes += 1
    if not writes:
        raise ValueError(f"person {user.person_id} was not answered: the outcome names nothing the task needs")
    return True


def _answer_project(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
    project = unit.item
    assert isinstance(outcome, ProjectMapped)
    ctx.writer.send(
        "projects.map.create",
        lambda key: ctx.rp.projects.map.create(
            project.project_id, rp_project_id=outcome.rp_project_id, idempotency_key=key
        ),
        target=(project.project_id,),
        body={"rp_project_id": outcome.rp_project_id},
    )
    return True


def _answer_sync(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
    resource = unit.item
    assert isinstance(outcome, SyncStates)
    items = [i if isinstance(i, dict) else i.model_dump(exclude_none=True) for i in outcome.items]
    body: dict[str, Any] = {"items": items, "resource_id": resource.resource_id}
    if ctx.missing is not None:
        body["missing"] = ctx.missing
    if ctx.missing_comment is not None:
        body["missing_comment"] = ctx.missing_comment
    result = ctx.writer.send(
        "resource_user_states.sync",
        lambda key: ctx.rp.resource_user_states.sync(
            items=items,
            resource_id=resource.resource_id,
            missing=ctx.missing,
            missing_comment=ctx.missing_comment,
            idempotency_key=key,
        ),
        body=body,
    )
    if result.counts.errors:
        first = next((i.error for i in result.items if i.error is not None), None)
        raise ValueError(f"{result.counts.errors} user states were rejected; first: {first}")
    return True


def _acknowledge(path: str) -> Answer:
    def answer(ctx: Context, unit: Unit, outcome: Outcome) -> bool:
        namespace: Any = ctx.rp
        for part in path.split("."):
            namespace = getattr(namespace, part)
        namespace.acknowledge(unit.item)
        return True

    return answer


def _ids(**fields: str) -> Callable[[Any], Mapping[str, Any]]:
    return lambda item: {name: getattr(item, attr, None) for name, attr in fields.items()}


_ACCOUNT_OUTCOMES = (Done, Hold, InProgress, Decline, Skip)

QUEUES: tuple[QueueSpec, ...] = (
    QueueSpec(
        "notifications.merged_users",
        "merge_people",
        (Done, Skip),
        _single(_ids(merged_user_id="merged_user_id")),
        _acknowledge("notifications.merged_users"),
    ),
    QueueSpec(
        "notifications.suspended_users",
        "suspension_changed",
        (Done, Skip),
        _single(_ids(suspension_id="suspension_id", person_id="person_id")),
        _acknowledge("notifications.suspended_users"),
    ),
    QueueSpec(
        "tasks.remove_project_account_users",
        "disable_membership",
        (Done, Hold, InProgress, Skip),
        _single(_ids(project_account_user_id="project_account_user_id")),
        functools.partial(_answer_membership, final="disabled", operation="disable"),
        query=SHOW_HELD,
    ),
    QueueSpec(
        "tasks.deactivate_project_accounts",
        "deactivate_account",
        _ACCOUNT_OUTCOMES,
        _single(_ids(project_account_id="project_account_id")),
        functools.partial(_answer_account, final="inactive", operation="deactivate"),
        query=SHOW_HELD,
    ),
    QueueSpec(
        "notifications.modified_users",
        "update_person",
        (Done, Skip),
        _single(_ids(person_id="person_id")),
        _acknowledge("notifications.modified_users"),
        query={"user_history": True},
    ),
    QueueSpec(
        "tasks.unmapped_users",
        "ensure_person",
        (PersonMapped, Skip),
        _single(_ids(person_id="person_id")),
        _answer_person,
    ),
    QueueSpec(
        "resource_user_states.sync",
        "resource_user_states",
        (SyncStates, Skip),
        _single(_ids(resource_id="resource_id")),
        _answer_sync,
        adapt=sync_outcome,
        read=lambda rp, size: (r for r in rp.resources.iter(limit=size) if r.is_active),
        every_pass=True,
    ),
    QueueSpec(
        "notifications.modified_projects",
        "update_project",
        (Done, Skip),
        _single(_ids(project_id="project_id")),
        _acknowledge("notifications.modified_projects"),
        query={"project_history": True},
    ),
    QueueSpec(
        "tasks.unmapped_projects",
        "ensure_project",
        (ProjectMapped, Skip),
        _single(_ids(project_id="project_id")),
        _answer_project,
    ),
    QueueSpec(
        "tasks.new_allocations",
        "provision_allocation",
        _ACCOUNT_OUTCOMES,
        _single(_ids(allocation_id="allocation_id")),
        _answer_allocation,
        query=SHOW_HELD,
    ),
    QueueSpec(
        "tasks.new_actions",
        "apply_action",
        _ACCOUNT_OUTCOMES,
        _action_units,
        _answer_action,
        query=SHOW_HELD,
    ),
    QueueSpec(
        "tasks.reactivate_project_accounts",
        "activate_account",
        _ACCOUNT_OUTCOMES,
        _single(_ids(project_account_id="project_account_id")),
        functools.partial(_answer_account, final="active", operation="activate"),
        query=SHOW_HELD,
    ),
    QueueSpec(
        "tasks.add_project_account_users",
        "provision_membership",
        (Provisioned, Hold, InProgress, Decline, Skip),
        _single(_ids(project_account_user_id="project_account_user_id")),
        functools.partial(_answer_membership, final="provisioned", operation="provision"),
        query=SHOW_HELD,
    ),
    QueueSpec(
        "tasks.exceptions",
        "review_exception",
        (Done, Skip),
        _single(_ids(rp_state_exception_id="rp_state_exception_id")),
        None,
        adapt=always_done,
        mode="iter",
    ),
)

__all__ = ["Context", "QUEUES", "QueueSpec", "Unit"]
