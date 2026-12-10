import re
from pathlib import Path

import pytest

from rpapi_cli import catalog

# A copy of docs/reference.md from the SDK release that uv.lock names. The wheel
# does not carry it. Copy it again from that release when you raise the SDK version.
REFERENCE = Path(__file__).parent / "sdk_reference.md"
ROUTE = re.compile(r"`rp\.([a-z_][a-z_.]*)\.(list|get)\(([a-z_, ]*)\)`")


def documented() -> dict[str, dict[str, tuple[str, ...]]]:
    found: dict[str, dict[str, tuple[str, ...]]] = {}
    for name, method, params in ROUTE.findall(REFERENCE.read_text()):
        found.setdefault(name, {})[method] = tuple(p.strip() for p in params.split(",") if p.strip())
    return found


def test_reference_is_readable_and_substantial():
    assert len(documented()) > 40


def test_every_documented_list_or_get_namespace_is_discovered():
    assert set(catalog.discover()) == set(documented())


def test_list_and_get_presence_and_path_params_match_the_documented_routes():
    endpoints = catalog.discover()
    for name, methods in documented().items():
        endpoint = endpoints[name]
        assert (endpoint.list_options is not None) == ("list" in methods), name
        assert (endpoint.get_options is not None) == ("get" in methods), name
        if "list" in methods:
            assert endpoint.path_params == methods["list"], name
        if "get" in methods:
            assert endpoint.get_params == methods["get"], name


def test_nested_and_queue_namespaces_are_reached():
    endpoints = catalog.discover()
    assert endpoints["users.maps"].path_params == ("person_id",)
    assert endpoints["users.maps"].get_params == ("person_id", "people_map_id")
    assert endpoints["projects.map"].list_options is None and endpoints["projects.map"].get_options is not None
    for queue in ("tasks.unmapped_users", "notifications.modified_users"):
        assert endpoints[queue].list_options is not None and endpoints[queue].get_options is None


def test_paging_parameters_are_not_options():
    for endpoint in catalog.discover().values():
        assert not {"limit", "offset", "include_total"} & {o.name for o in endpoint.list_options or ()}


def test_options_are_classified_with_choices_from_literals():
    users = {o.name: o for o in catalog.discover()["users"].list_options}
    assert users["rp_state"].choices == ("normal", "blocked", "suspended")
    assert users["rp_state"].kind == "str"
    assert users["is_suspended_centrally"].kind == "bool"
    allocations = {o.name: o for o in catalog.discover()["allocations"].list_options}
    assert allocations["end_before"].kind == "date" and allocations["is_current"].kind == "bool"
    assert users["project_id"].kind == "int"


def test_every_documented_endpoint_has_a_cli_command(run):
    for name, methods in documented().items():
        for verb in methods:
            result = run(verb, name, "--help")
            assert result.code == 0 and f"rpapi {verb} {name}" in result.out, (verb, name)


def test_unknown_kind_is_rejected():
    with pytest.raises(TypeError):
        catalog.classify(list)
