"""The generic read surface, discovered from the SDK's resource namespaces.

The tree is found by building a client against a placeholder URL and following
every attribute that is a resource namespace object. Nothing is read from the
network, and a regenerated SDK adds, renames or drops endpoints with no change here.
"""

import inspect
import types
import typing
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterator, Literal, Optional

from allocations_rp_api_sdk import Client
from allocations_rp_api_sdk._sentinels import DefaultLimit, NotGiven
from allocations_rp_api_sdk.resources import _sync

PAGING_PARAMS = ("limit", "offset", "include_total")
OptionKind = Literal["bool", "int", "str", "date"]


@dataclass(frozen=True)
class Option:
    name: str
    kind: OptionKind
    choices: Optional[tuple[str, ...]] = None


@dataclass(frozen=True)
class Endpoint:
    name: str
    path_params: tuple[str, ...]
    list_options: Optional[tuple[Option, ...]]
    get_options: Optional[tuple[Option, ...]]
    get_params: tuple[str, ...]


def classify(annotation: Any) -> tuple[OptionKind, Optional[tuple[str, ...]]]:
    """The CLI kind and enumerated choices of an SDK parameter annotation."""
    members = [a for a in _members(annotation) if a not in (type(None), DefaultLimit, NotGiven)]
    for member in members:
        if typing.get_origin(member) is Literal:
            return "str", tuple(str(v) for v in typing.get_args(member))
    if date in members:
        return "date", None
    for kind, python_type in (("bool", bool), ("int", int), ("str", str)):
        if python_type in members:
            return kind, None
    raise TypeError(f"no CLI kind for annotation {annotation!r}")


def _members(annotation: Any) -> list:
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return [m for a in typing.get_args(annotation) for m in _members(a)]
    return [annotation]


def namespaces(client: Optional[Client] = None) -> Iterator[tuple[str, Any]]:
    """Every resource namespace object as (dotted name, object), parents before children."""
    owns_client = client is None
    client = client or Client("https://placeholder.invalid", "placeholder", "placeholder")
    try:
        yield from _walk(client, "")
    finally:
        if owns_client:
            client.close()


def _walk(parent: Any, prefix: str) -> Iterator[tuple[str, Any]]:
    for attr, value in sorted(vars(parent).items()):
        if not attr.startswith("_") and type(value).__module__ == _sync.__name__:
            yield prefix + attr, value
            yield from _walk(value, prefix + attr + ".")


def parameters(method: Any) -> tuple[list[inspect.Parameter], list[inspect.Parameter]]:
    """(positional, keyword) parameters of an SDK method with annotations resolved."""
    params = list(inspect.signature(method, eval_str=True).parameters.values())
    positional = [p for p in params if p.kind is p.POSITIONAL_OR_KEYWORD]
    keywords = [p for p in params if p.kind is p.KEYWORD_ONLY]
    return positional, keywords


def options_of(method: Any, skip: tuple[str, ...] = ()) -> tuple[Option, ...]:
    _, keywords = parameters(method)
    return tuple(Option(p.name, *classify(p.annotation)) for p in keywords if p.name not in skip)


def discover() -> dict[str, Endpoint]:
    endpoints: dict[str, Endpoint] = {}
    for name, ns in namespaces():
        lister, getter = getattr(ns, "list", None), getattr(ns, "get", None)
        if lister is None and getter is None:
            continue
        endpoints[name] = Endpoint(
            name=name,
            path_params=tuple(p.name for p in parameters(lister)[0]) if lister else (),
            list_options=options_of(lister, PAGING_PARAMS) if lister else None,
            get_options=options_of(getter) if getter else None,
            get_params=tuple(p.name for p in parameters(getter)[0]) if getter else (),
        )
    return endpoints


def resolve(client: Any, name: str) -> Any:
    target = client
    for part in name.split("."):
        target = getattr(target, part)
    return target
