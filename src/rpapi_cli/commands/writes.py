import sys
from dataclasses import dataclass

from allocations_rp_api_sdk import NOT_GIVEN, new_idempotency_key, revision_of

from .. import catalog
from ..config import Context, UsageError

FLAG_NAMES = {"rp_operation": "operation", "resource_username": "username"}
NOT_WRITE_FIELDS = ("rp_state", "expected_revision", "idempotency_key")


@dataclass(frozen=True)
class StateTarget:
    namespace: str
    id_param: str
    label: str


STATE_TARGETS = {
    "account": StateTarget("project_accounts", "project_account_id", "account"),
    "membership": StateTarget("project_account_users", "project_account_user_id", "membership"),
    "action": StateTarget("action_resources", "action_resource_id", "action"),
    "user": StateTarget("users", "person_id", "user"),
}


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
        leaf = kinds.add_parser(kind, help=f"set a {target.label}'s rp_state", parents=[common])
        leaf.add_argument("id", type=int, metavar=target.id_param.upper())
        leaf.add_argument("state", metavar="STATE", choices=catalog.classify(state.annotation)[1])
        for field in write_fields(update):
            _, choices = catalog.classify(field.annotation)
            leaf.add_argument(
                "--" + FLAG_NAMES.get(field.name, field.name).replace("_", "-"),
                dest="field_" + field.name,
                choices=choices,
                metavar=None if choices else field.name.upper(),
                default=None,
            )
        leaf.add_argument("--dry-run", action="store_true", help="print the change and stop before writing")
        leaf.add_argument("--yes", action="store_true", help="confirm a destructive change (declining an account)")
        leaf.set_defaults(handler=lambda ctx, args, t=target, u=update: run_set(ctx, args, t, u))


def run_set(ctx: Context, args, target: StateTarget, update) -> int:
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
    user.add_argument("person_id", type=int)
    user.add_argument("rp_person_id")
    user.set_defaults(handler=lambda ctx, args: run_map(ctx, "users.maps", args.person_id, "rp_person_id", args.rp_person_id, "user"))
    project = kinds.add_parser("project", help="map a project to its rp_project_id", parents=[common])
    project.add_argument("project_id", type=int)
    project.add_argument("rp_project_id")
    project.set_defaults(handler=lambda ctx, args: run_map(ctx, "projects.map", args.project_id, "rp_project_id", args.rp_project_id, "project"))


def run_map(ctx: Context, namespace: str, record_id: int, field: str, value: str, noun: str) -> int:
    target = catalog.resolve(ctx.client, namespace)
    result = target.create(record_id, idempotency_key=new_idempotency_key(), **{field: value})
    ctx.emit(result, detail=True)
    ctx.note(f"mapped {noun} {record_id} -> {value}")
    return 0


def register_username(commands, common) -> None:
    parser = commands.add_parser("username", help="record or remove a resource username", parents=[common])
    actions = parser.add_subparsers(dest="action", metavar="ACTION", required=True)
    add = actions.add_parser("add", help="record the username a person has on a resource", parents=[common])
    add.add_argument("person_id", type=int)
    add.add_argument("resource", metavar="RESOURCE", help="resource_id or resource name")
    add.add_argument("username")
    add.set_defaults(handler=run_username_add)
    remove = actions.add_parser("rm", help="delete a recorded resource username", parents=[common])
    remove.add_argument("resource_user_id", type=int)
    remove.add_argument("--yes", action="store_true", help="skip the confirmation")
    remove.set_defaults(handler=run_username_rm)


def resolve_resource_id(ctx: Context, resource: str) -> int:
    if resource.isdigit():
        return int(resource)
    found = [r for r in ctx.client.resources.list(name=resource, limit=100).data if r.resource_name == resource]
    if not found:
        raise UsageError(f"no resource named {resource!r}")
    return found[0].resource_id


def run_username_add(ctx: Context, args) -> int:
    resource_id = resolve_resource_id(ctx, args.resource)
    result = ctx.client.resource_user_accounts.create(
        person_id=args.person_id, resource_id=resource_id, resource_username=args.username, idempotency_key=new_idempotency_key()
    )
    ctx.emit(result, detail=True)
    ctx.note(f"recorded {args.username} on resource {resource_id} for person {args.person_id}")
    return 0


def run_username_rm(ctx: Context, args) -> int:
    accounts = ctx.client.resource_user_accounts
    record = accounts.get(args.resource_user_id)
    ctx.note(f"remove username {record.resource_username} on {record.resource_name} (person {record.person_id}, id {args.resource_user_id})")
    if not confirm("Delete this username?", args.yes):
        raise UsageError("deleting a username needs --yes")
    accounts.delete(args.resource_user_id, expected_revision=revision_of(record), idempotency_key=new_idempotency_key())
    ctx.note(f"deleted username {args.resource_user_id}")
    return 0


def register_ack(commands, common, namespace_of) -> None:
    kinds = {
        name.split(".", 1)[1].replace("_", "-"): name
        for name, namespace in namespace_of.items()
        if name.startswith("notifications.") and hasattr(namespace, "acknowledge")
    }
    parser = commands.add_parser("ack", help="acknowledge one notification (the version you processed is required where the API takes one)", parents=[common])
    parser.add_argument("kind", metavar="KIND", choices=sorted(kinds), help="one of: " + ", ".join(sorted(kinds)))
    parser.add_argument("id", type=int)
    parser.add_argument("--version", type=int, metavar="N", help="notification_version you processed; never read for you")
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
    result = namespace.acknowledge(args.id, **({"notification_version": args.version} if needs else {}))
    ctx.emit(result, detail=True)
    ctx.note(f"acknowledged {args.kind} {args.id}" + ("" if getattr(result, "updated", 1) else " (already acknowledged)"))
    return 0
