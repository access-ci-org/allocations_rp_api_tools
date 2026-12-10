from typing import Callable, Optional, Sequence

from ..config import Context, UsageError

CANDIDATES = 20


class Lookup:
    """How to turn a typed identifier into one record id: tried in order unless --by forces one."""

    def __init__(self, noun: str, namespace: str, id_field: str, strategies: dict[str, tuple[str, Callable]]) -> None:
        self.noun = noun
        self.namespace = namespace
        self.id_field = id_field
        self.strategies = strategies

    def order(self, who: str, by: Optional[str]) -> list[str]:
        if by:
            return [by]
        if who.isdigit():
            return [self.id_field]
        if "@" in who and "email" in self.strategies:
            return ["email"]
        return [name for name in self.strategies if name != self.id_field and name != "email"]

    def resolve(self, ctx: Context, who: str, by: Optional[str], includes: dict) -> int:
        for name in self.order(who, by):
            if name == self.id_field:
                if not who.isdigit():
                    raise UsageError(f"--by {self.id_field} needs a number, got {who!r}")
                return int(who)
            param, matches = self.strategies[name]
            found = list(getattr(ctx.client, self.namespace).list(limit=CANDIDATES, **{param: who}, **includes).data)
            exact = [r for r in found if matches(r, who)]
            found = exact or found
            if len(found) == 1:
                return getattr(found[0], self.id_field)
            if found:
                ctx.emit(found)
                ctx.note(f"error: {len(found)} {self.noun}s match {who!r} by {name}; use the {self.id_field} to pick one")
                raise Ambiguous
        raise NoMatch(f"no {self.noun} matches {who!r}")


class Ambiguous(Exception):
    pass


class NoMatch(Exception):
    pass


def same(attr: str) -> Callable:
    return lambda record, who: str(getattr(record, attr, None) or "").lower() == who.lower()


USERS = Lookup(
    "user",
    "users",
    "person_id",
    {
        "person_id": ("person_id", same("person_id")),
        "central_username": ("central_username", same("central_username")),
        "resource_username": (
            "resource_username",
            lambda r, who: any(a.resource_username == who for a in r.resource_user_accounts or []),
        ),
        "email": ("email", same("email")),
        "rp_person_id": ("rp_person_id", lambda r, who: who in (r.rp_person_ids or [])),
    },
)

PROJECTS = Lookup(
    "project",
    "projects",
    "project_id",
    {
        "project_id": ("project_id", same("project_id")),
        "grant_number": ("grant_number", same("grant_number")),
        "rp_project_id": ("rp_project_id", same("rp_project_id")),
    },
)

USER_INCLUDES = {"resource_user_accounts": True, "resource_user_states": True, "project_account_users": True}
PROJECT_INCLUDES = {"project_accounts": True, "allocations": True, "project_users": True}


def register(commands, common) -> None:
    user = commands.add_parser("user", help="look up one person", parents=[common]).add_subparsers(dest="user_command", metavar="COMMAND", required=True)
    show = user.add_parser("show", help="one screen for a person: profile, state, usernames, memberships", parents=[common])
    show.add_argument("who", metavar="WHO", help="person_id, central username, resource username, email (contains @) or rp_person_id")
    show.add_argument("--by", choices=list(USERS.strategies), help="force how WHO is read")
    show.set_defaults(handler=lambda ctx, args: run_show(ctx, args, USERS, USER_INCLUDES, user_view))
    project = commands.add_parser("project", help="look up one project", parents=[common]).add_subparsers(dest="project_command", metavar="COMMAND", required=True)
    show = project.add_parser("show", help="one screen for a project: PI, accounts, allocations, roster", parents=[common])
    show.add_argument("who", metavar="WHO", help="project_id, grant number or rp_project_id")
    show.add_argument("--by", choices=list(PROJECTS.strategies), help="force how WHO is read")
    show.set_defaults(handler=lambda ctx, args: run_show(ctx, args, PROJECTS, PROJECT_INCLUDES, project_view))


def run_show(ctx: Context, args, lookup: Lookup, includes: dict, view: Callable) -> int:
    try:
        record_id = lookup.resolve(ctx, args.who, args.by, includes)
    except Ambiguous:
        return 1
    except NoMatch as error:
        ctx.note(f"error: {error}")
        return 1
    record = getattr(ctx.client, lookup.namespace).get(record_id, **includes)
    ctx.emit(record, detail=True, view=view)
    return 0


def pick(row: dict, keys: Sequence[str]) -> dict:
    return {k: row.get(k) for k in keys}


def full_name(person: Optional[dict]) -> str:
    if not person:
        return "-"
    name = " ".join(p for p in (person.get("first_name"), person.get("last_name")) if p)
    extras = [x for x in (person.get("central_username"), person.get("email")) if x]
    return f"{name} ({', '.join(extras)})" if extras else name


def user_view(user: dict) -> dict:
    accounts = {a["resource_id"]: a for a in user.get("resource_user_accounts") or []}
    states = {s["resource_id"]: s for s in user.get("resource_user_states") or []}
    resources = []
    for resource_id in dict.fromkeys([*accounts, *states]):
        account, state = accounts.get(resource_id, {}), states.get(resource_id, {})
        resources.append(
            {
                "resource_name": account.get("resource_name") or state.get("resource_name"),
                "resource_username": account.get("resource_username"),
                "resource_user_state": state.get("resource_user_state"),
                "comment": state.get("comment"),
                "updated_at": state.get("updated_at"),
            }
        )
    organization = (user.get("organization") or {}).get("name")
    return {
        "person_id": user["person_id"],
        "name": full_name(user),
        "organization": organization,
        "rp_state": user.get("rp_state"),
        "rp_state_reason": user.get("rp_state_reason"),
        "suspended_centrally": user.get("is_suspended_centrally"),
        "rp_person_ids": user.get("rp_person_ids") or [],
        "notification_version": user.get("notification_version"),
        "resources": resources,
        "project_accounts": [
            pick(m, ("grant_number", "rp_project_id", "resource_name", "role_type", "central_state", "rp_state", "rp_operation", "is_removed"))
            for m in user.get("project_account_users") or []
        ],
    }


def project_view(project: dict) -> dict:
    accounts = project.get("project_accounts") or []
    current = []
    for account in accounts:
        for allocation in account.get("allocations") or []:
            if allocation.get("is_current"):
                amount, charged = allocation.get("current_allocation"), allocation.get("charged_amount")
                current.append(
                    {
                        "resource_name": account.get("resource_name"),
                        "allocation_id": allocation.get("allocation_id"),
                        "start_date": allocation.get("start_date"),
                        "end_date": allocation.get("end_date"),
                        "current_allocation": amount,
                        "charged_amount": charged,
                        "remaining": round(amount - charged, 3) if amount is not None and charged is not None else None,
                    }
                )
    roles: dict[str, int] = {}
    for member in project.get("project_users") or []:
        roles[member.get("role_type") or "-"] = roles.get(member.get("role_type") or "-", 0) + 1
    roster = f"{sum(roles.values())} ({', '.join(f'{n} {role}' for role, n in sorted(roles.items()))})" if roles else "0"
    return {
        "project_id": project["project_id"],
        "grant_number": project.get("grant_number"),
        "title": project.get("title"),
        "grant_type": project.get("grant_type"),
        "pi": full_name(project.get("pi")),
        "organization": (project.get("organization") or {}).get("name"),
        "rp_project_id": project.get("rp_project_id") or "unmapped",
        "notification_version": project.get("notification_version"),
        "roster": roster,
        "accounts": [
            pick(a, ("resource_name", "project_account_id", "central_state", "rp_state", "rp_operation", "current_allocation", "total_charged", "balance", "end_date"))
            for a in accounts
        ],
        "latest_allocations": current,
    }
