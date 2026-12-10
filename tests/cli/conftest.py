import json
from dataclasses import dataclass

import httpx
import pytest
import respx

from rpapi_cli.cli import main

BASE = "https://rp.test"
SITE = "site-1"
KEY = "secret-key-123"


@dataclass
class Result:
    code: int
    out: str
    err: str


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("RP_API_URL", BASE)
    monkeypatch.setenv("RP_API_SITE", SITE)
    monkeypatch.setenv("RP_API_KEY", KEY)
    monkeypatch.delenv("RP_API_ENV_FILE", raising=False)


@pytest.fixture
def api():
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


@pytest.fixture
def run(capsys):
    def invoke(*argv) -> Result:
        try:
            code = main([str(a) for a in argv])
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
        captured = capsys.readouterr()
        return Result(code, captured.out, captured.err)

    return invoke


def envelope(items, *, has_more=False, next_link=None, total=None, offset=0):
    return {
        "data": items,
        "pagination": {"limit": 100, "offset": offset, "returned": len(items), "has_more": has_more, "total": total},
        "links": {"next": next_link, "previous": None},
    }


def reply(body, status=200):
    return httpx.Response(status, json=body)


def error_body(code, message, status, field_errors=(), request_id="req-1"):
    return httpx.Response(
        status,
        json={"code": code, "message": message, "field_errors": list(field_errors), "request_id": request_id},
    )


@dataclass
class Sent:
    method: str
    path: str
    query: dict
    body: dict | None
    headers: httpx.Headers


def sent(router) -> list[Sent]:
    found = []
    for call in router.calls:
        request = call.request
        body = json.loads(request.content) if request.content else None
        found.append(Sent(request.method, request.url.path, dict(request.url.params), body, request.headers))
    return found


def writes(router) -> list[Sent]:
    return [s for s in sent(router) if s.method != "GET"]


def user(person_id=2, **fields):
    return {"person_id": person_id, "central_username": f"user{person_id}", "first_name": "Kim", "last_name": "Olsen",
            "email": f"user{person_id}@example.edu", "rp_person_ids": [f"L{person_id}"], "notification_version": 0,
            "rp_state": "normal", **fields}
