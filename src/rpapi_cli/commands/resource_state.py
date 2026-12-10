import csv
import io
import json
import sys
from dataclasses import dataclass
from typing import Iterator, Optional

from allocations_rp_api_sdk import APIStatusError, new_idempotency_key, revision_of

from ..config import Context, UsageError
from .lookup import USERS, Ambiguous, NoMatch

MAX_SYNC_ITEMS = 20_000
MAX_SYNC_BODY_BYTES = 20_480_000
REQUEST_OVERHEAD_BYTES = 256
IDENTIFIERS = ("resource_username", "person_id", "rp_person_id")
COUNT_KEYS = ("created", "updated", "unchanged", "merged", "cleared", "disabled", "errors")


@dataclass(frozen=True)
class MissingPolicy:
    """What the server does to people on the resource whom the file leaves out."""

    option: str
    body: dict


def missing_policy(value: Optional[str], comment: Optional[str]) -> Optional[MissingPolicy]:
    if value is None:
        return None
    return MissingPolicy(f"--missing {value}", {"missing": value, **({"missing_comment": comment} if comment else {})})


def register(commands, common) -> None:
    parser = commands.add_parser("resource-state", help="set or bulk-sync resource user states", parents=[common])
    actions = parser.add_subparsers(dest="action", metavar="ACTION", required=True)

    one = actions.add_parser(
        "set",
        help="set one person's state on a resource (reads the existing state first)",
        parents=[common],
        usage="rpapi resource-state set [options] (PERSON_ID | --username U | --rp-person-id X) RESOURCE STATE",
    )
    one.add_argument("words", nargs="+", metavar="[PERSON_ID] RESOURCE STATE", help="the person (when not given by option), RESOURCE (id or name) and STATE")
    one.add_argument("--username", metavar="U", help="identify the person by resource username")
    one.add_argument("--rp-person-id", metavar="X", help="identify the person by rp_person_id")
    one.add_argument("--comment", metavar="C")
    one.add_argument("--dry-run", action="store_true", help="show the change and stop before writing")
    one.set_defaults(handler=run_set)

    sync = actions.add_parser("sync", help="make a resource's user states match a CSV (dry run unless --apply)", parents=[common])
    sync.add_argument("resource", metavar="RESOURCE", help="resource_id or name")
    sync.add_argument("file", metavar="FILE", help="CSV with a header; '-' reads stdin")
    sync.add_argument(
        "--missing", choices=("clear", "disable"),
        help="what to do with everyone on the resource who is not in FILE. disable: set the enabled ones to disabled and keep their rows "
        "(suspended, blocked and disabled people are left alone). clear: delete their state records (only for states written for people who were never on the resource)",
    )
    sync.add_argument("--missing-comment", metavar="TEXT", help="comment recorded on each person --missing disable disables")
    sync.add_argument("--apply", action="store_true", help="really write (runs the dry run first)")
    sync.add_argument(
        "--max-request-bytes", type=int, default=MAX_SYNC_BODY_BYTES, metavar="N",
        help=f"split the file into requests of at most N bytes (default {MAX_SYNC_BODY_BYTES:,}, the most the API takes; "
        f"a request also holds at most {MAX_SYNC_ITEMS:,} items)",
    )
    sync.set_defaults(handler=run_sync)


def resource_selector(resource: str) -> dict:
    return {"resource_id": int(resource)} if resource.isdigit() else {"resource_name": resource}


def run_set(ctx: Context, args) -> int:
    by_option = {k: v for k, v in (("resource_username", args.username), ("rp_person_id", args.rp_person_id)) if v}
    needed = 2 if by_option else 3
    if len(by_option) > 1:
        raise UsageError("give one of PERSON_ID, --username, --rp-person-id")
    if len(args.words) != needed:
        raise UsageError(
            "expected RESOURCE STATE with --username/--rp-person-id" if by_option else "expected PERSON_ID RESOURCE STATE (or --username/--rp-person-id)"
        )
    if not by_option:
        if not args.words[0].isdigit():
            raise UsageError(f"PERSON_ID must be a number, got {args.words[0]!r}")
        by_option = {"person_id": int(args.words[0])}
    who = ", ".join(f"{k}={v}" for k, v in by_option.items())
    if "person_id" not in by_option:
        (name, value), = by_option.items()
        try:
            by_option = {"person_id": USERS.resolve(ctx, value, name, {})}
        except Ambiguous:
            return 1
        except NoMatch as error:
            ctx.note(f"error: {error}")
            return 1
        who += f" (person_id={by_option['person_id']})"
    resource, state = args.words[-2], args.words[-1]
    where = resource_selector(resource)
    states = ctx.client.resource_user_states
    existing = list(states.list(limit=2, **where, **by_option).data)
    if len(existing) > 1:
        raise UsageError(f"more than one existing state matches {who} on {resource}")
    revision: Optional[str] = None
    previous = "none"
    if existing:
        current = states.get(existing[0].resource_user_state_id)
        revision, previous = revision_of(current), current.resource_user_state
    ctx.note(f"{who} on {resource}: {previous} -> {state}")
    if args.dry_run:
        ctx.note("dry run: nothing written")
        return 0
    extras = {"comment": args.comment} if args.comment is not None else {}
    result = states.set(
        resource_user_state=state, **where, **by_option, **extras, expected_revision=revision, idempotency_key=new_idempotency_key()
    )
    ctx.emit(result, detail=True)
    return 0


@dataclass
class Row:
    line: int
    item: dict


def open_csv(path: str):
    if path != "-":
        return open(path, newline="", encoding="utf-8-sig")
    if hasattr(sys.stdin, "buffer"):
        return io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8-sig", newline="")
    return sys.stdin


def read_rows(path: str) -> list[Row]:
    stream = None
    try:
        stream = open_csv(path)
        reader = csv.DictReader(stream)
        header = [h.strip() for h in reader.fieldnames or []]
        reader.fieldnames = header
        if "resource_user_state" not in header or not any(i in header for i in IDENTIFIERS):
            raise UsageError(f"{path}: header must have resource_user_state and one of {', '.join(IDENTIFIERS)}")
        return list(parse_rows(reader))
    except OSError as error:
        raise UsageError(f"cannot read {path}: {error.strerror or error}") from None
    except UnicodeDecodeError:
        raise UsageError(f"{path}: not UTF-8 text; save it as CSV UTF-8") from None
    except csv.Error as error:
        raise UsageError(f"{path}: not a readable CSV: {error}") from None
    finally:
        if stream is None or stream is sys.stdin:
            pass
        elif path == "-":
            stream.detach()
        else:
            stream.close()


def parse_rows(reader: csv.DictReader) -> Iterator[Row]:
    for record in reader:
        line = reader.line_num
        values = {k: (v or "").strip() for k, v in record.items() if k}
        if any("\x00" in v for v in values.values()):
            raise UsageError(f"line {line}: contains a NUL byte; is this a text CSV?")
        if not any(values.values()):
            continue
        given = [k for k in IDENTIFIERS if values.get(k)]
        if len(given) != 1:
            raise UsageError(f"line {line}: give exactly one of {', '.join(IDENTIFIERS)}")
        if not values.get("resource_user_state"):
            raise UsageError(f"line {line}: resource_user_state is empty")
        key = given[0]
        if key == "person_id" and not values[key].isdigit():
            raise UsageError(f"line {line}: person_id must be a number")
        item = {key: int(values[key]) if key == "person_id" else values[key]}
        item["resource_user_state"] = values["resource_user_state"]
        if values.get("comment"):
            item["comment"] = values["comment"]
        yield Row(line, item)


def chunks(rows: list[Row], max_bytes: int, missing: Optional[MissingPolicy] = None) -> list[list[Row]]:
    """Split rows into requests whose JSON bodies stay under max_bytes and the API's item limit."""
    batches: list[list[Row]] = []
    batch: list[Row] = []
    overhead = REQUEST_OVERHEAD_BYTES + (len(json.dumps(missing.body)) if missing else 0)
    used = overhead
    for row in rows:
        size = len(json.dumps(row.item)) + 2
        if batch and (used + size > max_bytes or len(batch) == MAX_SYNC_ITEMS):
            batches.append(batch)
            batch, used = [], overhead
        batch.append(row)
        used += size
    if batch:
        batches.append(batch)
    return batches


def merge_notes(chunk: list[Row], items) -> list[str]:
    """One line per person whose rows the server merged: the lines involved and the row it applied."""
    by_person: dict = {}
    for item in items:
        if item.person_id is not None and item.error is None:
            by_person.setdefault(item.person_id, []).append(item)
    notes = []
    for person_id, same in by_person.items():
        applied = [i for i in same if i.outcome != "merged"]
        if len(applied) == len(same) or not applied:
            continue
        lines = sorted(chunk[i.index].line for i in same)
        winner = chunk[applied[0].index]
        notes.append((lines[0], f"lines {', '.join(map(str, lines))} name person {person_id}; "
                                f"applied line {winner.line} ({winner.item['resource_user_state']})"))
    return [note for _, note in sorted(notes)]


def sync_pass(ctx: Context, batches: list[list[Row]], selector: dict, missing: Optional[MissingPolicy], dry_run: bool):
    totals = dict.fromkeys(COUNT_KEYS, 0)
    errors: list[str] = []
    merged: list[str] = []
    resource: dict = {}
    reason = None
    cleared: list = []
    disabled: list = []
    for chunk in batches:
        try:
            result = ctx.client.resource_user_states.sync(
                items=[r.item for r in chunk],
                **selector,
                dry_run=dry_run,
                **(missing.body if missing else {}),
                **({} if dry_run else {"idempotency_key": new_idempotency_key()}),
            )
        except APIStatusError as error:
            if error.status != 413:
                raise
            raise UsageError(
                f"the server or a proxy in front of it refused a {len(chunk):,}-item request as too large; pass a smaller --max-request-bytes"
            ) from None
        resource = {"resource_id": result.resource_id, "resource_name": result.resource_name}
        reason = result.missing_skipped_reason or reason
        cleared.extend(result.cleared)
        disabled.extend(result.disabled)
        for key in COUNT_KEYS:
            totals[key] += getattr(result.counts, key, 0) or 0
        for item in result.items:
            if item.error is not None:
                line = chunk[item.index].line
                errors.append(f"line {line}: {item.error.code} {item.error.field}: {item.error.message}")
        merged.extend(merge_notes(chunk, result.items))
    return resource, totals, errors, merged, reason, cleared, disabled


def run_sync(ctx: Context, args) -> int:
    rows = read_rows(args.file)
    if not rows:
        raise UsageError(f"{args.file}: no rows to sync")
    limit = args.max_request_bytes
    if not 1024 <= limit <= MAX_SYNC_BODY_BYTES:
        raise UsageError(f"--max-request-bytes must be between 1,024 and {MAX_SYNC_BODY_BYTES:,}")
    if args.missing_comment is not None and args.missing != "disable":
        raise UsageError("--missing-comment only goes with --missing disable")
    missing = missing_policy(args.missing, args.missing_comment)
    batches = chunks(rows, limit, missing)
    if len(batches) > 1:
        if missing:
            raise UsageError(
                f"{missing.option} needs the whole list in one request, but {len(rows):,} rows need {len(batches)} requests "
                f"of at most {MAX_SYNC_ITEMS:,} items and {limit:,} bytes"
            )
        ctx.note(f"sending {len(rows):,} rows in {len(batches)} requests; rows for one person in different requests are not merged, and the later request's row wins")
    selector = resource_selector(args.resource)
    resource, totals, errors, merged, reason, cleared, disabled = sync_pass(ctx, batches, selector, missing, dry_run=True)
    if args.apply:
        ctx.note(f"dry run: {format_counts(totals)}")
        resource, totals, errors, merged, reason, cleared, disabled = sync_pass(ctx, batches, selector, missing, dry_run=False)
    else:
        ctx.note("dry run: nothing written; pass --apply to write")
    for message in errors + merged:
        print(message, file=sys.stderr)
    for people, would, done in ((cleared, "would clear", "cleared"), (disabled, "would disable", "disabled")):
        for person in people:
            who = f"person_id={person.person_id}" + (f" ({', '.join(person.rp_person_ids)})" if person.rp_person_ids else "")
            print(f"{done if args.apply else would} {who}: was {person.previous_state}", file=sys.stderr)
    if reason:
        ctx.note(f"{missing.option} changed nothing: {reason}")
    ctx.emit({**resource, "dry_run": not args.apply, "items": len(rows), **totals}, detail=True)
    return 1 if errors else 0


def format_counts(totals: dict) -> str:
    return " ".join(f"{k}={v}" for k, v in totals.items())
