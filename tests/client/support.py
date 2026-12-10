"""A fake Allocations RP API behind an ``httpx.MockTransport``.

Tests drive a real SDK ``Client`` against it. The fake serves queue pages,
records every write with its headers, and empties a queue when an item is
answered, so a second pass can prove it finds nothing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
from allocations_rp_api_sdk import Client

BASE = "https://rp.test"
SITE = "site-1"
ENTRY = "2026-01-02T03:04:05Z"


@dataclass(frozen=True)
class Write:
    method: str
    path: str
    json: Any
    revision: str | None
    key: str | None


@dataclass
class Fault:
    method: str
    path: str
    status: int = 0
    code: str | None = None
    raises: Exception | None = None
    times: int = 1


def site_document(key_access: str = "full") -> dict:
    capabilities = {
        name: True
        for name in (
            "view_tasks view_notifications acknowledge_notifications edit_user_mappings "
            "edit_project_mappings record_usernames update_user_rp_state update_resource_user_state "
            "update_project_account_state update_project_account_user_state update_action_resource_state"
        ).split()
    }
    return {
        "data": {
            "site_name": SITE,
            "organization_id": 1,
            "organization_name": "Test Site",
            "notification_process": "allocations_rp_api",
            "api_version": "v1",
            "key_access": key_access,
            "capabilities": capabilities,
            "pagination": {},
        }
    }


def merged(id=1, **extra):
    return {"merged_user_id": id, "merged_at": ENTRY, "keep_person_id": 10, "delete_person_id": 11, **extra}


def suspended(id=1, version=3, state="suspended", **extra):
    return {
        "suspension_id": id,
        "notification_version": version,
        "person_id": 20 + id,
        "suspension_state": state,
        "changed_at": ENTRY,
        **extra,
    }


def modified_user(person_id=1, version=5, **extra):
    return {"person_id": person_id, "notification_version": version, **extra}


def modified_project(project_id=1, version=7, **extra):
    return {"project_id": project_id, "notification_version": version, **extra}


def membership(id=1, revision="rev-m1", **extra):
    return {"project_account_user_id": id, "project_account_id": 5, "resource_id": 1, "write_revision": revision, **extra}


def account(id=1, revision="rev-a1", **extra):
    return {"project_account_id": id, "resource_id": 1, "write_revision": revision, **extra}


def unmapped_user(person_id=1, needs_id=True, resources=(1,), **extra):
    return {
        "person_id": person_id,
        "needs_rp_person_id": needs_id,
        "username_needed_for_resources": [{"resource_id": r} for r in resources],
        **extra,
    }


def unmapped_project(project_id=1, **extra):
    return {"project_id": project_id, "notification_version": 1, **extra}


def allocation(allocation_id=1, action_resource_id=100, revision="rev-r1", **extra):
    return {
        "allocation_id": allocation_id,
        "request_id": 9,
        "project_id": 3,
        "resource_id": 1,
        "start_date": "2026-01-01",
        "initial_end_date": "2026-12-31",
        "end_date": "2026-12-31",
        "initial_allocation": 1000.0,
        "current_allocation": 1000.0,
        "charged_amount": 0.0,
        "central_state": "active",
        "is_current": True,
        "project_account": {"project_account_id": 5, "rp_state": "pending"},
        "allocating_action": {
            "action_id": 40,
            "action_resource_id": action_resource_id,
            "action_type": "New",
            "rp_state": "pending",
            "write_revision": revision,
        },
        **extra,
    }


def action_entry(action_resource_id=200, revision="rev-e1", state="pending", **extra):
    return {
        "action_resource_id": action_resource_id,
        "kind": "action",
        "resource_id": 1,
        "rp_state": state,
        "write_revision": revision,
        **extra,
    }


def action(action_id=1, entries=None, **extra):
    return {
        "action_id": action_id,
        "action_type": "Supplement",
        "operation": "change_allocation",
        "request_id": 9,
        "project_id": 3,
        "resources": entries if entries is not None else [action_entry()],
        **extra,
    }


def state_exception(id=1, **extra):
    return {"rp_state_exception_id": id, "kind": "x", "resource_id": 1, "resource_name": "res1", "created_at": ENTRY, **extra}


def resource(resource_id=1, active=True):
    return {
        "resource_id": resource_id,
        "resource_name": f"res{resource_id}",
        "cider_resource_id": f"cider{resource_id}",
        "is_active": active,
        "activation_start_date": "2020-01-01",
        "activation_end_date": None,
        "billable_unit_type": "SU",
    }


ITEM_ID = {
    "merged_users": "merged_user_id",
    "suspended_users": "suspension_id",
    "modified_users": "person_id",
    "modified_projects": "project_id",
}


class FakeRP:
    def __init__(self) -> None:
        self.queues: dict[str, list[dict]] = {}
        self.resources = [resource(1)]
        self.writes: list[Write] = []
        self.requests: list[tuple[str, str]] = []
        self.queries: dict[str, dict[str, str]] = {}
        self.faults: list[Fault] = []
        self.previews: dict[int, dict] = {}
        self.sync_result: dict | None = None
        self.sync_bodies: list[dict] = []
        self.page_limits: list[int] = []
        self.key_access = "full"

    def put(self, queue: str, *items: dict) -> None:
        self.queues.setdefault(queue, []).extend(items)

    def fault(self, method: str, path: str, **options: Any) -> None:
        self.faults.append(Fault(method, path, **options))

    def client(self, **options: Any) -> Client:
        transport = httpx.MockTransport(self._handle)
        options.setdefault("max_retries", 0)
        return Client(BASE, SITE, "secret-key", http_client=httpx.Client(transport=transport), **options)

    def writes_to(self, method: str, pattern: str) -> list[Write]:
        return [w for w in self.writes if w.method == method and re.search(pattern, w.path)]

    def read_paths(self) -> list[str]:
        return [path for method, path in self.requests if method == "GET"]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.requests.append((method, path))
        if method != "GET":
            body = json.loads(request.content) if request.content else None
            self.writes.append(
                Write(method, path, body, request.headers.get("expected-revision"), request.headers.get("idempotency-key"))
            )
        for fault in self.faults:
            if fault.method == method and path.startswith(fault.path) and fault.times > 0:
                fault.times -= 1
                if fault.raises:
                    raise fault.raises
                return httpx.Response(fault.status, json={"code": fault.code, "message": "injected", "request_id": "req-1"})
        if method == "GET":
            self.queries[path] = dict(request.url.params)
            return self._read(request, path)
        return self._write(method, path, self.writes[-1].json)

    def _page(self, request: httpx.Request, items: list[dict]) -> httpx.Response:
        params = request.url.params
        offset, limit = int(params.get("offset", 0)), int(params.get("limit", 1000))
        self.page_limits.append(limit)
        page = items[offset : offset + limit]
        pagination = {"limit": limit, "offset": offset, "returned": len(page), "has_more": offset + limit < len(items)}
        return httpx.Response(200, json={"data": page, "pagination": pagination, "links": {"next": None, "previous": None}})

    def _read(self, request: httpx.Request, path: str) -> httpx.Response:
        if path == "/v1/me":
            return httpx.Response(200, json=site_document(self.key_access))
        if path == "/v1/resources":
            return self._page(request, self.resources)
        if path == "/v1/tasks/todo":
            return self._page(request, self._summary("tasks", "task"))
        if path == "/v1/notifications/summary":
            return self._page(request, self._summary("notifications", "notification"))
        if found := re.fullmatch(r"/v1/project_accounts/(\d+)/decline-preview", path):
            return httpx.Response(200, json={"data": self.previews[int(found.group(1))]})
        if found := re.fullmatch(r"/v1/(tasks|notifications)/(\w+)", path):
            return self._page(request, self.queues.get(f"{found.group(1)}/{found.group(2)}", []))
        return httpx.Response(404, json={"code": "not_found", "message": path})

    def _summary(self, kind: str, label: str) -> list[dict]:
        return [
            {label: name.split("/")[1], "path": f"/v1/{name}", "count": len(items)}
            for name, items in self.queues.items()
            if name.startswith(kind + "/") and items
        ]

    def _remove(self, queue: str, field_name: str, value: int) -> None:
        self.queues[queue] = [i for i in self.queues.get(queue, []) if i.get(field_name) != value]

    def _write(self, method: str, path: str, body: Any) -> httpx.Response:
        ok = lambda data: httpx.Response(200, json={"data": data})  # noqa: E731
        if found := re.fullmatch(r"/v1/project_account_users/(\d+)", path):
            pau = int(found.group(1))
            for queue in ("tasks/add_project_account_users", "tasks/remove_project_account_users"):
                self._remove(queue, "project_account_user_id", pau)
            return ok({"project_account_user_id": pau})
        if found := re.fullmatch(r"/v1/project_accounts/(\d+)", path):
            acct = int(found.group(1))
            for queue in ("tasks/deactivate_project_accounts", "tasks/reactivate_project_accounts"):
                self._remove(queue, "project_account_id", acct)
            return ok({"project_account_id": acct})
        if found := re.fullmatch(r"/v1/action_resources/(\d+)", path):
            return self._answer_action_resource(int(found.group(1)), body)
        if found := re.fullmatch(r"/v1/users/(\d+)/map", path):
            person = int(found.group(1))
            for item in self.queues.get("tasks/unmapped_users", []):
                if item["person_id"] == person:
                    item["needs_rp_person_id"] = False
            self._prune_users()
            return ok({"people_map_id": 1, "person_id": person, "rp_person_id": body["rp_person_id"], "is_primary": True})
        if path == "/v1/resource_user_accounts":
            for item in self.queues.get("tasks/unmapped_users", []):
                if item["person_id"] == body["person_id"]:
                    item["username_needed_for_resources"] = [
                        r for r in item["username_needed_for_resources"] if r["resource_id"] != body["resource_id"]
                    ]
            self._prune_users()
            return ok({"resource_user_id": 1, **body})
        if found := re.fullmatch(r"/v1/projects/(\d+)/map", path):
            project = int(found.group(1))
            self._remove("tasks/unmapped_projects", "project_id", project)
            return ok({"project_map_id": 1, "project_id": project, "rp_project_id": body["rp_project_id"]})
        if found := re.fullmatch(r"/v1/notifications/(\w+)/(\d+)", path):
            leaf, ident = found.group(1), int(found.group(2))
            self._remove(f"notifications/{leaf}", ITEM_ID[leaf], ident)
            return ok({ITEM_ID[leaf]: ident, "updated": 1})
        if path == "/v1/resource_user_states/sync":
            self.sync_bodies.append(body)
            return ok(self.sync_result or self._sync_result(body))
        return httpx.Response(404, json={"code": "not_found", "message": f"{method} {path}"})

    def _prune_users(self) -> None:
        self.queues["tasks/unmapped_users"] = [
            i
            for i in self.queues.get("tasks/unmapped_users", [])
            if i["needs_rp_person_id"] or i["username_needed_for_resources"]
        ]

    def _answer_action_resource(self, ident: int, body: dict) -> httpx.Response:
        self.queues["tasks/new_allocations"] = [
            a for a in self.queues.get("tasks/new_allocations", []) if a["allocating_action"]["action_resource_id"] != ident
        ]
        remaining = []
        for act in self.queues.get("tasks/new_actions", []):
            for entry in act["resources"]:
                if entry["action_resource_id"] == ident:
                    entry["rp_state"] = body["rp_state"]
            if any(e["rp_state"] == "pending" for e in act["resources"]):
                remaining.append(act)
        self.queues["tasks/new_actions"] = remaining
        data = {"action_resource_id": ident, "kind": "action", "resource_id": 1, "rp_state": body["rp_state"],
                "action_id": 1, "action_type": "Supplement"}
        return httpx.Response(200, json={"data": data})

    def _sync_result(self, body: dict) -> dict:
        count = len(body["items"])
        return {
            "resource_id": body["resource_id"],
            "resource_name": "res",
            "dry_run": False,
            "counts": {"created": count, "updated": 0, "unchanged": 0, "cleared": 0, "disabled": 0, "errors": 0},
            "items": [],
            "cleared": [],
            "disabled": [],
        }


def backend(**methods):
    """A ``SiteBackend`` subclass whose named methods are the given functions (called without ``self``)."""
    from allocations_rp_client import SiteBackend

    def bind(function):
        return lambda self, *args: function(*args)

    return type("TestBackend", (SiteBackend,), {name: bind(f) for name, f in methods.items()})()


class Calls:
    """Records backend calls and answers with a fixed outcome."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.seen: list[tuple] = []

    def __call__(self, *args):
        self.seen.append(args)
        return self.outcome
