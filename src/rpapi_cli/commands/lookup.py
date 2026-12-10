from typing import Callable, Optional, Sequence

from ..config import Context, UsageError

CANDIDATES = 20


class LookupFailure(Exception):
    """A typed identifier that names no record or more than one; main prints it and exits 1."""

    def __init__(self, message: str, candidates: Sequence = ()) -> None:
        super().__init__(message)
        self.candidates = list(candidates)


class Ambiguous(LookupFailure):
    pass


class NoMatch(LookupFailure):
    pass


def only(records: Sequence, noun: str, described: str) -> object:
    """The one record, or NoMatch or Ambiguous (with the candidates) when there is not exactly one."""
    if not records:
        raise NoMatch(f"no {noun} for {described}")
    if len(records) > 1:
        raise Ambiguous(f"{len(records)} {noun}s for {described}; use the id form to pick one", records)
    return records[0]


def add_by(parser, lookup: "Lookup", flag: str = "--by", what: str = "WHO") -> None:
    """The one wording of the option that forces how a WHO positional is read."""
    parser.add_argument(
        flag,
        dest=flag.lstrip("-").replace("-", "_"),
        choices=list(lookup.strategies),
        default=None,
        help=f"read {what} as this and nothing else (default: all digits is the {lookup.id_field}, "
        f"otherwise try every reading and need exactly one match)",
    )


class Lookup:
    """How to turn a typed identifier into one record id: every reading is tried unless --by forces one."""

    def __init__(self, noun: str, namespace: str, id_field: str, strategies: dict[str, str], label: Callable) -> None:
        self.noun = noun
        self.namespace = namespace
        self.id_field = id_field
        self.strategies = strategies
        self.label = label

    def readings(self, who: str, by: Optional[str]) -> list[str]:
        if by:
            return [by]
        if who.isdigit():
            return [self.id_field]
        if "@" in who and "email" in self.strategies:
            return ["email"]
        return [name for name in self.strategies if name != self.id_field and name != "email"]

    def resolve(self, ctx: Context, who: str, by: Optional[str], includes: Optional[dict] = None, scope: Optional[dict] = None) -> int:
        """The record id WHO names. Every reading in play is searched and the matches are united, so a name that is
        one person's central username and another's resource username is ambiguous instead of the first reading's."""
        names = self.readings(who, by)
        if names == [self.id_field]:
            if not who.isdigit():
                raise UsageError(f"--by {self.id_field} needs a number, got {who!r}")
            return int(who)
        found: dict = {}
        for name in names:
            filters = {self.strategies[name]: who, **(includes or {}), **((scope or {}) if name == "resource_username" else {})}
            for record in getattr(ctx.client, self.namespace).list(limit=CANDIDATES, **filters).data:
                found.setdefault(getattr(record, self.id_field), (record, []))[1].append(name)
        if not found:
            raise NoMatch(f"no {self.noun} matches {who!r}")
        if len(found) > 1:
            hits = ", ".join(f"{self.id_field} {i} by {' and '.join(r)}" for i, (_, r) in found.items())
            raise Ambiguous(f"{len(found)} {self.noun}s match {who!r} ({hits}); use the {self.id_field} to pick one", [r for r, _ in found.values()])
        (record_id, (record, readings)), = found.items()
        ctx.note(f"{who}: {self.noun} {record_id} ({self.label(record)}) by {readings[0]}")
        return record_id


def user_label(user) -> str:
    name = " ".join(p for p in (getattr(user, "first_name", None), getattr(user, "last_name", None)) if p)
    return ", ".join(p for p in (name, getattr(user, "central_username", None)) if p) or "-"


def project_label(project) -> str:
    return ", ".join(p for p in (getattr(project, "grant_number", None), getattr(project, "title", None)) if p) or "-"


def resolve_resource_id(ctx: Context, resource: str) -> int:
    if resource.isdigit():
        return int(resource)
    found = [r for r in ctx.client.resources.list(name=resource, limit=100).data if r.resource_name == resource]
    if not found:
        raise UsageError(f"no resource named {resource!r}")
    return found[0].resource_id


# Reading -> the list filter that finds it. The API matches each of these in full, so its answer is the match.
USERS = Lookup(
    "user", "users", "person_id",
    {"person_id": "person_id", "central_username": "central_username", "resource_username": "resource_username",
     "email": "email", "rp_person_id": "rp_person_id"},
    user_label,
)

PROJECTS = Lookup(
    "project", "projects", "project_id",
    {"project_id": "project_id", "grant_number": "grant_number", "rp_project_id": "rp_project_id"},
    project_label,
)

USER_INCLUDES = {"resource_user_accounts": True, "resource_user_states": True, "project_account_users": True}
PROJECT_INCLUDES = {"project_accounts": True, "allocations": True, "project_users": True}


def register(commands, common) -> None:
    user = commands.add_parser("user", help="look up one person", parents=[common]).add_subparsers(dest="user_command", metavar="COMMAND", required=True)
    show = user.add_parser("show", help="one screen for a person: profile, state, usernames, memberships", parents=[common])
    show.add_argument("who", metavar="WHO", help="person_id, central username, resource username, email (contains @) or rp_person_id")
    add_by(show, USERS)
    show.set_defaults(handler=lambda ctx, args: run_show(ctx, args, USERS, USER_INCLUDES, user_view))
    project = commands.add_parser("project", help="look up one project", parents=[common]).add_subparsers(dest="project_command", metavar="COMMAND", required=True)
    show = project.add_parser("show", help="one screen for a project: PI, accounts, allocations, roster", parents=[common])
    show.add_argument("who", metavar="WHO", help="project_id, grant number or rp_project_id")
    add_by(show, PROJECTS)
    show.set_defaults(handler=lambda ctx, args: run_show(ctx, args, PROJECTS, PROJECT_INCLUDES, project_view))


def run_show(ctx: Context, args, lookup: Lookup, includes: dict, view: Callable) -> int:
    record_id = lookup.resolve(ctx, args.who, args.by, includes)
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
