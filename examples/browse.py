"""Look around the API with a few rows from each reading route. Writes nothing."""

from itertools import islice

from allocations_rp_api_sdk import Client


def show(title, rows, line):
    print(f"\n{title}")
    for row in islice(rows, 3):
        print(" ", line(row))


with Client() as rp:
    show("users", rp.users.iter(limit=3), lambda u: f"{u.person_id} {u.central_username}")
    show("projects", rp.projects.iter(limit=3, project_history=True), lambda p: f"{p.project_id} {p.title}")
    show(
        "allocations with their actions",
        rp.allocations.iter(limit=3, additional_actions=True),
        lambda a: f"{a.allocation_id} {a.resource_name} {a.current_allocation}",
    )
    show("resources", rp.resources.iter(limit=3), lambda r: f"{r.resource_id} {r.resource_name}")
    show("publications", rp.publications.iter(limit=3), lambda p: f"{p.publication_id} {getattr(p, 'title', '')}")
    show("resource user summary", rp.resource_user_summary.iter(limit=3), lambda s: f"{s.person_id} {s.resource_id}")
    show("countries", rp.lookups.countries.iter(limit=3), lambda c: f"{c.id} {c.name}")
