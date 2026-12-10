import argparse
import sys
from datetime import date, timedelta
from typing import Optional, Sequence

from allocations_rp_api_sdk import APIStatusError, ConfigurationError, RPAPIError

from . import catalog, output
from .commands import lookup, overview, resource_state, writes
from .config import Context, UsageError

DEFAULT_PAGE = 100
AUTH_STATUSES = (401, 403)


def parse_date(text: str) -> str:
    """ISO date, today, or +Nd / -Nd counted from today."""
    if text == "today":
        return date.today().isoformat()
    if len(text) > 2 and text[0] in "+-" and text[-1] == "d" and text[1:-1].isdigit():
        days = int(text[1:-1])
        return (date.today() + timedelta(days=days if text[0] == "+" else -days)).isoformat()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not YYYY-MM-DD, today, +Nd or -Nd") from None


def flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def add_option(parser: argparse.ArgumentParser, option: catalog.Option) -> None:
    dest = "opt_" + option.name
    if option.kind == "bool":
        parser.add_argument(flag(option.name), dest=dest, action=argparse.BooleanOptionalAction, default=None)
        return
    converter = {"int": int, "str": str, "date": parse_date}[option.kind]
    metavar = "YYYY-MM-DD|today|+Nd" if option.kind == "date" else option.name.upper()
    parser.add_argument(
        flag(option.name),
        dest=dest,
        type=converter,
        choices=option.choices,
        metavar=None if option.choices else metavar,
        default=None,
    )


def common_options(suppress: bool) -> argparse.ArgumentParser:
    """Global options, accepted both before and after the subcommand."""
    parent = argparse.ArgumentParser(add_help=False)

    def default(real):
        return argparse.SUPPRESS if suppress else real

    parent.add_argument("--env-file", metavar="PATH", default=default(None), help="KEY=VALUE file with RP_API_URL, RP_API_SITE, RP_API_KEY (else $RP_API_ENV_FILE)")
    parent.add_argument("-o", "--output", choices=output.FORMATS, default=default("table"), help="output format (default: table)")
    parent.add_argument("--fields", metavar="A,B.C", default=default(None), help="comma-separated columns (dotted paths into the record), overriding the defaults")
    parent.add_argument("--timeout", type=float, metavar="SECONDS", default=default(30.0), help="request timeout (default: 30)")
    return parent


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="rpapi",
        description="Work with the ACCESS Allocations RP API from the command line.",
        parents=[common_options(suppress=False)],
        epilog="Credentials come only from RP_API_URL, RP_API_SITE and RP_API_KEY (environment or --env-file).",
    )
    commands = root.add_subparsers(dest="command", metavar="COMMAND", required=True)
    common = common_options(suppress=True)
    add_generic(commands, common, catalog.discover())
    overview.register(commands, common)
    lookup.register(commands, common)
    writes.register(commands, common)
    resource_state.register(commands, common)
    return root


def path_type(namespace, method: str, param: str):
    positional, _ = catalog.parameters(getattr(namespace, method))
    annotation = next(p.annotation for p in positional if p.name == param)
    return int if catalog.classify(annotation)[0] == "int" else str


def add_generic(commands, common, endpoints: dict[str, catalog.Endpoint]) -> None:
    namespace_of = dict(catalog.namespaces())
    listing = commands.add_parser("list", help="list any collection (no NAME prints the catalog)", parents=[common])
    listing.set_defaults(handler=lambda ctx, args: show_catalog(ctx, endpoints))
    list_names = listing.add_subparsers(dest="endpoint", metavar="NAME")
    getting = commands.add_parser("get", help="get one record of any collection", parents=[common])
    getting.set_defaults(handler=lambda ctx, args: show_catalog(ctx, endpoints))
    get_names = getting.add_subparsers(dest="endpoint", metavar="NAME")
    for endpoint in endpoints.values():
        namespace = namespace_of[endpoint.name]
        if endpoint.list_options is not None:
            leaf = list_names.add_parser(endpoint.name, help=f"list {endpoint.name}", parents=[common])
            for param in endpoint.path_params:
                leaf.add_argument(param, type=path_type(namespace, "list", param))
            for option in endpoint.list_options:
                add_option(leaf, option)
            leaf.add_argument("--all", action="store_true", help="follow every page")
            leaf.add_argument("--limit", type=int, help=f"page size (default {DEFAULT_PAGE} without --all)")
            leaf.add_argument("--offset", type=int)
            leaf.add_argument("--total", action="store_true", help="ask for the total count")
            leaf.set_defaults(handler=lambda ctx, args, e=endpoint: run_list(ctx, args, e))
        if endpoint.get_options is not None:
            leaf = get_names.add_parser(endpoint.name, help=f"get one {endpoint.name} record", parents=[common])
            for param in endpoint.get_params:
                leaf.add_argument(param, type=path_type(namespace, "get", param))
            for option in endpoint.get_options:
                add_option(leaf, option)
            leaf.set_defaults(handler=lambda ctx, args, e=endpoint: run_get(ctx, args, e))


def show_catalog(ctx: Context, endpoints: dict[str, catalog.Endpoint]) -> int:
    rows = [
        {
            "name": e.name,
            "path_params": " ".join(e.path_params),
            "list": e.list_options is not None,
            "get": e.get_options is not None,
            "get_params": " ".join(e.get_params),
        }
        for e in endpoints.values()
    ]
    ctx.emit(rows, columns=("name", "path_params", "list", "get", "get_params"))
    return 0


def option_values(args: argparse.Namespace, options) -> dict:
    values = {o.name: getattr(args, "opt_" + o.name) for o in options}
    return {k: v for k, v in values.items() if v is not None}


def run_list(ctx: Context, args, endpoint: catalog.Endpoint) -> int:
    target = catalog.resolve(ctx.client, endpoint.name)
    path = [getattr(args, p) for p in endpoint.path_params]
    kwargs = option_values(args, endpoint.list_options)
    if args.offset is not None:
        kwargs["offset"] = args.offset
    if args.all:
        if args.limit is not None:
            kwargs["limit"] = args.limit
        ctx.emit(target.iter(*path, **kwargs))
        return 0
    page = target.list(*path, limit=args.limit or DEFAULT_PAGE, include_total=True if args.total else None, **kwargs)
    ctx.emit(page.data)
    if args.total:
        ctx.note(f"total: {page.pagination.total}")
    if page.has_more:
        ctx.note(f"more results: pass --all (next offset {page.pagination.offset + page.pagination.returned})")
    return 0


def run_get(ctx: Context, args, endpoint: catalog.Endpoint) -> int:
    target = catalog.resolve(ctx.client, endpoint.name)
    record = target.get(*[getattr(args, p) for p in endpoint.get_params], **option_values(args, endpoint.get_options))
    ctx.emit(record, detail=True)
    return 0


def report_api_error(error: APIStatusError) -> None:
    head = f"error: {error.code or error.status}: {error.message}"
    if error.request_id:
        head += f" (request {error.request_id})"
    print(head, file=sys.stderr)
    for field in error.field_errors:
        where = ".".join(str(part) for part in field.location)
        print(f"  {where}: {field.message} ({field.code})", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    fields = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
    ctx = Context(args.env_file, args.output, fields, args.timeout)
    try:
        return args.handler(ctx, args) or 0
    except (UsageError, ConfigurationError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except lookup.LookupFailure as error:
        if error.candidates:
            ctx.emit(error.candidates)
        print(f"error: {error}", file=sys.stderr)
        return 1
    except APIStatusError as error:
        report_api_error(error)
        return 2 if error.status in AUTH_STATUSES else 1
    except RPAPIError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130
    finally:
        ctx.close()


if __name__ == "__main__":
    sys.exit(main())
