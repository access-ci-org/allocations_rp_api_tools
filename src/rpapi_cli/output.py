import csv
import json
import sys
from typing import Any, Callable, Iterable, Optional, Sequence, TextIO

from allocations_rp_api_sdk import RPModel
from allocations_rp_api_sdk import models as m

FORMATS = ("table", "json", "jsonl", "csv")
FALLBACK_COLUMNS = 8
MAX_CELL = 48

_USER = (
    "person_id",
    "central_username",
    "first_name",
    "last_name",
    "email",
    "rp_person_ids",
    "rp_state",
    "notification_version",
)
_PROJECT_ACCOUNT = (
    "project_account_id",
    "rp_project_id",
    "resource_name",
    "central_state",
    "rp_state",
    "current_allocation",
    "balance",
    "end_date",
)
_PROJECT_ACCOUNT_USER = (
    "project_account_user_id",
    "rp_project_id",
    "resource_name",
    "central_username",
    "last_name",
    "role_type",
    "central_state",
    "rp_state",
)
_ACTION = (
    "action_id",
    "action_type",
    "operation",
    "grant_number",
    "rp_project_id",
    "start_date",
    "end_date",
    "resources.action_resource_id",
    "resources.resource_name",
    "resources.rp_state",
)

DEFAULT_COLUMNS: dict[type[RPModel], tuple[str, ...]] = {
    m.UserResponse: _USER,
    m.UserDetailResponse: _USER,
    m.ModifiedUserNotification: _USER,
    m.UnmappedUserResponse: (
        "person_id",
        "central_username",
        "first_name",
        "last_name",
        "email",
        "needs_rp_person_id",
        "username_needed_for_resources.resource_name",
    ),
    m.SuspendedUserNotification: (
        "suspension_id",
        "person_id",
        "user.central_username",
        "suspension_state",
        "changed_at",
        "notification_version",
        "comments",
    ),
    m.ProjectResponse: (
        "project_id",
        "grant_number",
        "rp_project_id",
        "title",
        "pi.central_username",
        "pi.last_name",
        "organization.name",
        "notification_version",
    ),
    m.AllocationResponse: (
        "allocation_id",
        "grant_number",
        "rp_project_id",
        "resource_name",
        "start_date",
        "end_date",
        "current_allocation",
        "charged_amount",
        "central_state",
        "is_current",
    ),
    m.AllocationTask: (
        "allocation_id",
        "grant_number",
        "resource_name",
        "allocating_action.action_resource_id",
        "allocating_action.action_type",
        "allocating_action.operation",
        "allocating_action.rp_state",
        "start_date",
        "end_date",
        "current_allocation",
    ),
    m.ActionResponse: _ACTION,
    m.ActionTask: _ACTION,
    m.ProjectAccountResponse: _PROJECT_ACCOUNT,
    m.ProjectAccountTask: _PROJECT_ACCOUNT,
    m.ProjectAccountUserResponse: _PROJECT_ACCOUNT_USER,
    m.ProjectAccountUserTask: _PROJECT_ACCOUNT_USER,
    m.ProjectUserResponse: (
        "project_user_id",
        "rp_project_id",
        "person_id",
        "central_username",
        "first_name",
        "last_name",
        "email",
        "role_type",
    ),
    m.ResourceUserAccountResponse: (
        "resource_user_id",
        "person_id",
        "resource_name",
        "resource_username",
        "rp_person_ids",
    ),
    m.ResourceUserStateResponse: (
        "resource_user_state_id",
        "person_id",
        "resource_name",
        "resource_user_state",
        "comment",
        "updated_at",
        "rp_person_ids",
    ),
    m.ResourceUserSummaryResponse: (
        "person_id",
        "central_username",
        "rp_person_ids",
        "resources.resource_name",
        "resources.resource_user_state",
    ),
    m.ResourceResponse: (
        "resource_id",
        "resource_name",
        "is_active",
        "activation_start_date",
        "activation_end_date",
        "billable_unit_type",
    ),
    m.PublicationResponse: (
        "publication_id",
        "title",
        "publication_year",
        "publication_type",
        "doi",
        "submitter.central_username",
    ),
}

Record = Any


def dump(record: Record) -> Any:
    return record.model_dump(mode="json") if isinstance(record, RPModel) else record


def is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def fallback_columns(data: dict) -> tuple[str, ...]:
    return tuple(k for k, v in data.items() if is_scalar(v))[:FALLBACK_COLUMNS]


def lookup(data: Any, path: str) -> Any:
    """Follow a dotted path; across a list, collect each element's value."""
    head, _, rest = path.partition(".")
    if isinstance(data, list):
        return [lookup(item, path) for item in data]
    if not isinstance(data, dict):
        return None
    value = data.get(head)
    return lookup(value, rest) if rest else value


def cell(value: Any, fmt: str) -> str:
    if value is None:
        return "" if fmt == "csv" else "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        if fmt == "csv":
            return json.dumps(value, separators=(",", ":"))
        if isinstance(value, list) and all(is_scalar(v) for v in value):
            return ",".join(cell(v, fmt) for v in value)
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def shorten(text: str, width: int = MAX_CELL) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def columns_for(record: Record, fields: Optional[Sequence[str]], columns: Optional[Sequence[str]]) -> Sequence[str]:
    if fields:
        return fields
    if columns:
        return columns
    registered = DEFAULT_COLUMNS.get(type(record))
    return registered if registered else fallback_columns(dump(record))


def render_table(rows: list[list[str]], header: Sequence[str], indent: str = "") -> str:
    cells = [[shorten(c) for c in row] for row in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h) for i, h in enumerate(header)]
    lines = [indent + "  ".join(h.upper().ljust(w) for h, w in zip(header, widths)).rstrip()]
    lines += [indent + "  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


def render_detail(data: dict, indent: str = "") -> list[str]:
    """Key/value lines; nested dicts become indented sections, lists of dicts small tables."""
    width = max((len(k) for k, v in data.items() if not isinstance(v, (dict, list)) or is_flat_list(v)), default=0)
    lines: list[str] = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append(f"{indent}{key}:")
            lines += render_detail(value, indent + "  ") or [f"{indent}  -"]
        elif isinstance(value, list) and value and not is_flat_list(value):
            lines.append(f"{indent}{key} ({len(value)}):")
            lines += table_of_dicts(value, indent + "  ")
        else:
            text = shorten(cell(value, "table"), 120) if value != [] else "-"
            lines.append(f"{indent}{key.ljust(width)}  {text}")
    return lines


def is_flat_list(value: Any) -> bool:
    return not isinstance(value, list) or all(is_scalar(v) for v in value)


def table_of_dicts(items: list, indent: str) -> list[str]:
    dicts = [i for i in items if isinstance(i, dict)]
    header: list[str] = []
    for item in dicts:
        for k, v in item.items():
            if k not in header and (is_scalar(v) or is_flat_list(v)):
                header.append(k)
    header = header[:FALLBACK_COLUMNS + 4]
    rows = [[cell(i.get(k), "table") for k in header] for i in dicts]
    return render_table(rows, header, indent).splitlines()


def select(data: Any, fields: Sequence[str]) -> dict:
    return {f: lookup(data, f) for f in fields}


def emit(
    records: Iterable[Record] | Record,
    fmt: str = "table",
    fields: Optional[Sequence[str]] = None,
    columns: Optional[Sequence[str]] = None,
    *,
    detail: bool = False,
    view: Optional[Callable[[dict], dict]] = None,
    out: Optional[TextIO] = None,
) -> int:
    """The only printer. Returns the number of records written."""
    out = out or sys.stdout
    if detail:
        return _emit_detail(records, fmt, fields, columns, view, out)
    iterator = iter(records)
    if fmt == "jsonl":
        count = 0
        for record in iterator:
            data = dump(record)
            out.write(json.dumps(select(data, fields) if fields else data) + "\n")
            count += 1
        return count
    if fmt == "csv":
        return _emit_csv(iterator, fields, columns, out)
    buffered = list(iterator)
    if fmt == "json":
        payload = [select(dump(r), fields) if fields else dump(r) for r in buffered]
        out.write(json.dumps(payload, indent=2) + "\n")
        return len(buffered)
    if buffered:
        cols = columns_for(buffered[0], fields, columns)
        rows = [[cell(lookup(dump(r), c), "table") for c in cols] for r in buffered]
        out.write(render_table(rows, cols) + "\n")
    return len(buffered)


def _emit_csv(iterator, fields, columns, out) -> int:
    writer = csv.writer(out, lineterminator="\n")
    cols = None
    count = 0
    for record in iterator:
        if cols is None:
            cols = columns_for(record, fields, columns)
            writer.writerow(cols)
        data = dump(record)
        writer.writerow([cell(lookup(data, c), "csv") for c in cols])
        count += 1
    return count


def _emit_detail(record, fmt, fields, columns, view, out) -> int:
    data = dump(record)
    if fmt == "json":
        out.write(json.dumps(select(data, fields) if fields else data, indent=2) + "\n")
    elif fmt == "jsonl":
        out.write(json.dumps(select(data, fields) if fields else data) + "\n")
    elif fmt == "csv":
        cols = columns_for(record, fields, columns)
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(cols)
        writer.writerow([cell(lookup(data, c), "csv") for c in cols])
    else:
        shown = select(data, fields) if fields else (view(data) if view else data)
        out.write("\n".join(render_detail(shown)) + "\n")
    return 1
