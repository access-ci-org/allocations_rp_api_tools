# `allocations_rp_api_sdk`: the Python SDK

Use it for what `rpapi` and the client runner do not cover. Install `access-allocations-rp-api-sdk` and import `allocations_rp_api_sdk`. Every route is one method. `docs/reference.md` lists them all, and it is generated from the OpenAPI spec, so look a method up there before you guess its name.

```python
from allocations_rp_api_sdk import Client, new_idempotency_key

with Client() as rp:                      # RP_API_URL, RP_API_SITE, RP_API_KEY
    site = rp.me()
    print(site.site_name, site.key_access)
```

`AsyncClient` has the same methods: await the calls, and use `async for` with `iter` and `drain`.

## Read

```python
page = rp.users.list(limit=50, name="smith", include_total=True)   # one page
for project in rp.projects.iter(project_history=False):            # every record
    ...
project = rp.projects.get(789)                                     # path parameters are positional
```

Filters, sort keys and include flags are keyword arguments with the API's own names. Use `iter` for a whole collection. Do not build offsets by hand.

## Write

```python
record = rp.project_accounts.get(5)
rp.project_accounts.update(5, rp_state="active", expected_revision=record,
                           idempotency_key=new_idempotency_key())
```

- Every `update` and `delete` requires `expected_revision`. Pass the record you read, or its revision string. A create needs none.
- `RevisionConflictError` (409): read again, decide whether the change still applies, write again. The SDK never does this for you.
- In anything that can be re-run, create the idempotency key, store it, then make the first attempt. After a crash, reuse the stored key. A reused key with a different body is `IdempotencyKeyConflictError`.
- A field you leave out is not sent. An explicit `None` is sent as `null`.

## Work a queue

```python
for task in rp.tasks.unmapped_users.drain():
    rp.users.maps.create(task.person_id, rp_person_id=lookup(task))

for note in rp.notifications.modified_users.drain():
    process(note)
    rp.notifications.modified_users.acknowledge(note)   # the record carries id and version
```

Use `drain()` on a queue, never `iter()` or offsets, because answering an item removes it. Run it on a schedule. A queue item carries its own `write_revision`, so pass the item as `expected_revision`. If you are writing more than one of these loops, use the client runner.

## Errors

```python
from allocations_rp_api_sdk import APIStatusError, RPAPIError

try:
    ...
except APIStatusError as error:
    print(error.status, error.code, error.message, error.field_errors, error.request_id)
```

- Branch on `error.code`, not on the message.
- GETs and keyed writes are retried on connection errors, 429 and 503. A write without a key is retried only when the service refused it untouched. Do not add a retry loop.
- A `TransportError` on a write without a key means the write may have been applied. Read the record before you repeat it.
- `ReadOnlyKeyError` means this key cannot write. Stop and tell the user.

## Sandbox

The `sandbox` namespace exists only on a sandbox deployment and is a 404 elsewhere.

```python
scenario = rp.sandbox.scenarios.list().data[0]
run = rp.sandbox.runs.create(scenario=scenario.name, seed=1)
for step in run.steps:
    print(step.number, step.state, step.expect, step.wait_for)
# do the site's work with the normal API, guided by each step's wait_for
run = rp.sandbox.runs.advance(run.run.id)
rp.sandbox.runs.delete(run.run.id)
```

Runs are limited per site and expire. Delete every run you create. Do not pass `force=True` to `advance` in a test, because a forced step proves nothing.

## Detail

The SDK's `docs/` directory: `reference.md`, `revisions.md`, `idempotency.md`, `paging.md`, `notifications.md`, `errors.md`, `retries.md`, `sandbox.md`.
