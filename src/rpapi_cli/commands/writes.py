import sys
from dataclasses import dataclass
from typing import Callable

from allocations_rp_api_sdk import NOT_GIVEN, new_idempotency_key, revision_of

from .. import catalog
from ..config import Context, UsageError
from .lookup import CANDIDATES, PROJECTS, USERS, Lookup, add_by, only, resolve_resource_id

FLAG_NAMES = {"rp_operation": "operation", "resource_username": "username"}
NOT_WRITE_FIELDS = ("rp_state", "expected_revision", "idempotency_key")


def number(word: str, what: str) -> int:
    if not word.isdigit():
        raise UsageError(f"{what} must be a number, got {word!r}")
    return int(word)


def find_user(ctx: Context, words: list[str], args) -> int:
    return USERS.resolve(ctx, words[0], args.by)


def find_account(ctx: Context, words: list[str], args) -> int:
    if len(words) == 1:
        return number(words[0], "PROJECT_ACCOUNT_ID")
    project, resource = words
    resource_id = resolve_resource_id(ctx, resource)
    project_id = PROJECTS.resolve(ctx, project, args.by)
    rows = list(ctx.client.project_accounts.list(project_id=project_id, resource_id=resource_id, limit=CANDIDATES).data)
    return only(rows, "account", f"project {project_id} on resource {resource_id}").project_account_id


def find_membership(ctx: Context, words: list[str], args) -> int:
    if len(words) == 1:
        return number(words[0], "PROJECT_ACCOUNT_USER_ID")
    who, project, resource = words
    resource_id = resolve_resource_id(ctx, resource)
    project_id = PROJECTS.resolve(ctx, project, args.project_by)
    person_id = USERS.resolve(ctx, who, args.by, scope={"resource_id": resource_id})
    rows = list(ctx.client.project_account_users.list(person_id=person_id, project_id=project_id, resource_id=resource_id, limit=CANDIDATES).data)
    return only(rows, "membership", f"person {person_id} on project {project_id}, resource {resource_id}").project_account_user_id


def find_action(ctx: Context, words: list[str], args) -> int:
    return number(words[0], "ACTION_RESOURCE_ID")


@dataclass(frozen=True)
class StateTarget:
    """One kind of record whose rp_state `set` moves. forms maps the number of words before STATE to its usage."""

    namespace: str
    id_param: str
    label: str
    forms: dict[int, str]
    find: Callable
    lookups: dict[str, Lookup]  # option -> the lookup it reads, for the kinds that take local identifiers


STATE_TARGETS = {
    "account": StateTarget("project_accounts", "project_account_id", "account",
                           {1: "PROJECT_ACCOUNT_ID", 2: "PROJECT RESOURCE"}, find_account, {"--by": PROJECTS}),
    "membership": StateTarget("project_account_users", "project_account_user_id", "membership",
                              {1: "PROJECT_ACCOUNT_USER_ID", 3: "WHO PROJECT RESOURCE"}, find_membership,
                              {"--by": USERS, "--project-by": PROJECTS}),
    "action": StateTarget("action_resources", "action_resource_id", "action", {1: "ACTION_RESOURCE_ID"}, find_action, {}),
    "user": StateTarget("users", "person_id", "user", {1: "WHO"}, find_user, {"--by": USERS}),
}
BY_WHAT = {"--by": "WHO", "--project-by": "PROJECT"}


def confirm(prompt: str, yes: bool) -> bool:
    """True when --yes was given or a person at a terminal answers y; otherwise the caller must refuse."""
    if yes:
        return True
    if sys.stdin.isatty():
        print(f"{prompt} [y/N] ", end="", file=sys.stderr, flush=True)
        answer = sys.stdin.readline()
        if not answer:
            print(file=sys.stderr)
        return answer.strip().lower() in ("y", "yes")
    return False


def register(commands, common) -> None:
    namespace_of = dict(catalog.namespaces())
    register_set(commands, common, namespace_of)
    register_map(commands, common)
    register_username(commands, common)
    register_ack(commands, common, namespace_of)


def write_fields(update) -> list:
    _, keywords = catalog.parameters(update)
    return [p for p in keywords if p.default is NOT_GIVEN and p.name not in NOT_WRITE_FIELDS]


def register_set(commands, common, namespace_of) -> None:
    parser = commands.add_parser("set", help="move one record to a new rp_state (reads first, then PATCHes)", parents=[common])
    kinds = parser.add_subparsers(dest="kind", metavar="KIND", required=True)
    for kind, target in STATE_TARGETS.items():
        update = namespace_of[target.namespace].update
        _, keywords = catalog.parameters(update)
        state = next(p for p in keywords if p.name == "rp_state")
        choices = catalog.classify(state.annotation)[1]
        usage = " | ".join(f"rpapi set {kind} {form} STATE" for form in target.forms.values())
        leaf = kinds.add_parser(
            kind, help=f"set a {target.label}'s rp_state", parents=[common], usage=f"{usage} [options]",
            epilog=f"STATE is one of: {', '.join(choices)}. All digits is the {target.id_param}; "
            "otherwise the words are looked up and the write names the id they resolved to.",
        )
        leaf.set_defaults(state_choices=choices)
        leaf.add_argument("words", nargs="+", metavar="WORD", help=" or ".join(target.forms.values()) + ", then STATE")
        for option, lookup in target.lookups.items():
            add_by(leaf, lookup, option, BY_WHAT[option])
        for field in write_fields(update):
            _, field_choices = catalog.classify(field.annotation)
            leaf.add_argument(
                "--" + FLAG_NAMES.get(field.name, field.name).replace("_", "-"),
                dest="field_" + field.name,
                choices=field_choices,
                metavar=None if field_choices else field.name.upper(),
                default=None,
            )
        leaf.add_argument("--dry-run", action="store_true", help="print the change and stop before writing")
        leaf.add_argument("--yes", action="store_true", help="confirm a destructive change (declining an account)")
        leaf.set_defaults(handler=lambda ctx, args, t=target, u=update: run_set(ctx, args, t, u))


def run_set(ctx: Context, args, target: StateTarget, update) -> int:
    *words, state = args.words
    if state not in args.state_choices:
        raise UsageError(f"STATE must be one of: {', '.join(args.state_choices)} (got {state!r})")
    if len(words) not in target.forms:
        raise UsageError("expected " + " or ".join(f"{form} STATE" for form in target.forms.values()))
    if len(words) == 1 and target.label != "user":
        refused = [option for option in target.lookups if getattr(args, option.lstrip("-").replace("-", "_")) is not None]
        if refused:
            raise UsageError(f"{', '.join(refused)} only goes with the {target.forms[max(target.forms)]} form")
    args.id = target.find(ctx, words, args)
    args.state = state
    namespace = getattr(ctx.client, target.namespace)
    record = namespace.get(args.id)
    extras = {f.name: getattr(args, "field_" + f.name) for f in write_fields(update) if getattr(args, "field_" + f.name) is not None}
    summary = f"{target.label} {args.id}: {getattr(record, 'rp_state', None)} -> {args.state}"
    if extras:
        summary += " (" + ", ".join(f"{k}={v}" for k, v in extras.items()) + ")"
    ctx.note(summary)
    revision = revision_of(record)
    if target.label == "account" and args.state == "declined":
        preview = namespace.decline_preview(args.id)
        ctx.note(f"declining affects {preview.affected_count} action resources {dict(preview.counts_by_state)}")
        ctx.note("action resources: " + (", ".join(str(i) for i in preview.affected_action_resource_ids) or "none"))
        for line in preview.consequences:
            ctx.note(f"  {line}")
        if not args.dry_run and not confirm("Decline this account?", args.yes):
            raise UsageError("declining an account needs --yes")
        revision = preview.source_revision
    if args.dry_run:
        ctx.note("dry run: nothing written")
        return 0
    result = namespace.update(args.id, rp_state=args.state, expected_revision=revision, idempotency_key=new_idempotency_key(), **extras)
    ctx.emit(result, detail=True)
    ctx.note(f"updated {target.label} {args.id}")
    return 0


def register_map(commands, common) -> None:
    parser = commands.add_parser("map", help="record the RP's own id for a person or project", parents=[common])
    kinds = parser.add_subparsers(dest="kind", metavar="KIND", required=True)
    user = kinds.add_parser("user", help="map a person to their rp_person_id", parents=[common])
    user.add_argument("who", metavar="WHO", help="person_id, central username, resource username or email; it has no rp_person_id yet")
    user.add_argument("rp_person_id")
    add_by(user, USERS)
    user.set_defaults(handler=lambda ctx, args: run_map(ctx, "users.maps", USERS, args, "rp_person_id", "user"))
    project = kinds.add_parser("project", help="map a project to its rp_project_id", parents=[common])
    project.add_argument("who", metavar="WHO", help="project_id or grant number; it has no rp_project_id yet")
    project.add_argument("rp_project_id")
    add_by(project, PROJECTS)
    project.set_defaults(handler=lambda ctx, args: run_map(ctx, "projects.map", PROJECTS, args, "rp_project_id", "project"))


def run_map(ctx: Context, namespace: str, lookup: Lookup, args, field: str, noun: str) -> int:
    record_id = lookup.resolve(ctx, args.who, args.by)
    value = getattr(args, field)
    target = catalog.resolve(ctx.client, namespace)
    result = target.create(record_id, idempotency_key=new_idempotency_key(), **{field: value})
    ctx.emit(result, detail=True)
    ctx.note(f"mapped {noun} {record_id} -> {value}")
    return 0


def register_username(commands, common) -> None:
    parser = commands.add_parser("username", help="record or remove a resource username", parents=[common])
    actions = parser.add_subparsers(dest="action", metavar="ACTION", required=True)
    add = actions.add_parser("add", help="record the username a person has on a resource", parents=[common])
    add.add_argument("who", metavar="WHO", help="person_id, central username, email, rp_person_id or a username they already have on one of your resources")
    add.add_argument("resource", metavar="RESOURCE", help="resource_id or resource name")
    add.add_argument("username")
    add_by(add, USERS)
    add.set_defaults(handler=run_username_add)
    remove = actions.add_parser(
        "rm", help="delete a recorded resource username", parents=[common],
        usage="rpapi username rm (RESOURCE_USER_ID | WHO RESOURCE USERNAME) [options]",
    )
    remove.add_argument("words", nargs="+", metavar="WORD", help="RESOURCE_USER_ID, or WHO RESOURCE USERNAME")
    add_by(remove, USERS)
    remove.add_argument("--yes", action="store_true", help="skip the confirmation")
    remove.set_defaults(handler=run_username_rm)


def run_username_add(ctx: Context, args) -> int:
    resource_id = resolve_resource_id(ctx, args.resource)
    person_id = USERS.resolve(ctx, args.who, args.by)
    result = ctx.client.resource_user_accounts.create(
        person_id=person_id, resource_id=resource_id, resource_username=args.username, idempotency_key=new_idempotency_key()
    )
    ctx.emit(result, detail=True)
    ctx.note(f"recorded {args.username} on resource {resource_id} for person {person_id}")
    return 0


def find_username(ctx: Context, words: list[str], by) -> int:
    if len(words) == 1:
        if by is not None:
            raise UsageError("--by only goes with the WHO RESOURCE USERNAME form")
        return number(words[0], "RESOURCE_USER_ID")
    if len(words) != 3:
        raise UsageError("expected RESOURCE_USER_ID or WHO RESOURCE USERNAME")
    who, resource, username = words
    resource_id = resolve_resource_id(ctx, resource)
    person_id = USERS.resolve(ctx, who, by, scope={"resource_id": resource_id})
    rows = ctx.client.resource_user_accounts.list(person_id=person_id, resource_id=resource_id, resource_username=username, limit=CANDIDATES).data
    exact = [r for r in rows if r.resource_username == username]
    return only(exact, "username", f"person {person_id} named {username!r} on resource {resource_id}").resource_user_id


def run_username_rm(ctx: Context, args) -> int:
    resource_user_id = find_username(ctx, args.words, args.by)
    accounts = ctx.client.resource_user_accounts
    record = accounts.get(resource_user_id)
    ctx.note(f"remove username {record.resource_username} on {record.resource_name} (person {record.person_id}, id {resource_user_id})")
    if not confirm("Delete this username?", args.yes):
        raise UsageError("deleting a username needs --yes")
    accounts.delete(resource_user_id, expected_revision=revision_of(record), idempotency_key=new_idempotency_key())
    ctx.note(f"deleted username {resource_user_id}")
    return 0


ACK_LOOKUPS = {"modified-users": USERS, "modified-projects": PROJECTS}


def register_ack(commands, common, namespace_of) -> None:
    kinds = {
        name.split(".", 1)[1].replace("_", "-"): name
        for name, namespace in namespace_of.items()
        if name.startswith("notifications.") and hasattr(namespace, "acknowledge")
    }
    parser = commands.add_parser(
        "ack", help="acknowledge one notification (the version you processed is required where the API takes one)", parents=[common],
        epilog="WHO is a local identifier for modified-users (a person) and modified-projects (a project); all digits is the id. "
        "Other kinds take the notification's own id, which no local identifier names.",
    )
    parser.add_argument("kind", metavar="KIND", choices=sorted(kinds), help="one of: " + ", ".join(sorted(kinds)))
    parser.add_argument("who", metavar="WHO", help="the person or project (modified-users, modified-projects), else the notification id")
    parser.add_argument("--version", type=int, metavar="N", help="notification_version you processed; never read for you")
    parser.add_argument("--by", default=None, help="how to read WHO: users " + "|".join(USERS.strategies) + "; projects " + "|".join(PROJECTS.strategies))
    parser.set_defaults(handler=lambda ctx, args: run_ack(ctx, args, kinds[args.kind]))


def takes_version(namespace) -> bool:
    return any(p.name == "notification_version" for p in catalog.parameters(namespace.acknowledge)[1])


def run_ack(ctx: Context, args, dotted: str) -> int:
    namespace = catalog.resolve(ctx.client, dotted)
    needs = takes_version(namespace)
    if needs and args.version is None:
        raise UsageError(f"ack {args.kind} needs --version: the notification_version you processed")
    if not needs and args.version is not None:
        raise UsageError(f"ack {args.kind} takes no --version")
    lookup = ACK_LOOKUPS.get(args.kind)
    if lookup is None:
        if args.by is not None:
            raise UsageError(f"ack {args.kind} takes a notification id, so --by does not apply")
        record_id = number(args.who, f"the {args.kind} notification id")
    else:
        if args.by is not None and args.by not in lookup.strategies:
            raise UsageError(f"--by for ack {args.kind} must be one of: {', '.join(lookup.strategies)}")
        record_id = lookup.resolve(ctx, args.who, args.by)
    result = namespace.acknowledge(record_id, **({"notification_version": args.version} if needs else {}))
    ctx.emit(result, detail=True)
    ctx.note(f"acknowledged {args.kind} {record_id}" + ("" if getattr(result, "updated", 1) else " (already acknowledged)"))
    return 0
