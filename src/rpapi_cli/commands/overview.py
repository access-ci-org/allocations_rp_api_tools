from .. import catalog
from ..config import Context

STATUS_COLUMNS = ("kind", "queue", "count")


def register(commands, common) -> None:
    whoami = commands.add_parser("whoami", help="site, organization, resources and capabilities (GET /v1/me)", parents=[common])
    whoami.set_defaults(handler=run_whoami)
    status = commands.add_parser("status", help="every task queue and notification with its count", parents=[common])
    status.add_argument("--check", action="store_true", help="silent and exit 0 when nothing waits; print the table and exit 1 when something does")
    status.add_argument("--tasks-only", action="store_true", help="leave out notifications, so --check alerts only on task queues")
    status.set_defaults(handler=run_status)


def run_whoami(ctx: Context, args) -> int:
    client = ctx.client
    site = client.me().model_dump(mode="json")
    site.pop("pagination", None)
    site["resources"] = [r.model_dump(mode="json") for r in client.resources.iter()]
    ctx.emit(site, detail=True, view=whoami_view)
    return 0


def whoami_view(site: dict) -> dict:
    view = dict(site)
    view["capabilities"] = [{"capability": name, "allowed": allowed} for name, allowed in site["capabilities"].items()]
    view["resources"] = [
        {"resource_id": r["resource_id"], "resource_name": r["resource_name"], "is_active": r.get("is_active")} for r in site["resources"]
    ]
    return view


def queue_names(prefix: str) -> list[str]:
    return [name.split(".", 1)[1] for name, e in catalog.discover().items() if name.startswith(prefix + ".") and e.list_options is not None]


def run_status(ctx: Context, args) -> int:
    client = ctx.client
    counts = {("task", s.task): s.count for s in client.tasks.todo().data}
    kinds = [("task", "tasks")]
    if not args.tasks_only:
        counts.update({("notification", s.notification): s.count for s in client.notifications.summary().data})
        kinds.append(("notification", "notifications"))
    for kind, prefix in kinds:
        for name in queue_names(prefix):
            counts.setdefault((kind, name), 0)
    rows = [{"kind": kind, "queue": queue, "count": count} for (kind, queue), count in sorted(counts.items())]
    waiting = any(row["count"] for row in rows)
    if args.check and not waiting:
        return 0
    ctx.emit(rows, columns=STATUS_COLUMNS)
    return 1 if args.check else 0
