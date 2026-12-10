# allocations-rp-client: design

## Goal

Give Resource Providers what amieclient gave AMIE sites: a library and a
template they copy and fill in. The SDK (`access-allocations-rp-api-sdk`) already maps every RP API
route to a typed method, so this package does not wrap routes again. It adds
the part every site would otherwise write by hand: work every task and
notification queue in a safe order, answer each item the way the contract
requires, and leave one small, clearly marked interface for the site's own
work.

This implements `rp_api/reference_implementation/PLAN.md`, updated to the
contract as the user guide's "Keeping your site in sync" page now describes
it. The CLI from that plan (`init`, `check`, `status`, `run`) is out of scope
here. The `rpapi` command in `src/rpapi_cli` is a separate tool on the SDK.

Distribution `allocations-rp-api-tools`, import `allocations_rp_client`,
Python 3.11+ (for `tomllib`). Runtime dependency: `access-allocations-rp-api-sdk` only.

## Shape

```python
from allocations_rp_api_sdk import Client
from allocations_rp_client import SiteBackend, SyncRunner, Journal, PersonMapped, Done

class MySite(SiteBackend):
    def ensure_person(self, user):
        uid = local_db.find_or_create(user)                    # SITE: site work
        return PersonMapped(rp_person_id=uid, usernames={r.resource_id: user.central_username
                                                         for r in user.username_needed_for_resources or []})
    def update_person(self, notification):
        local_db.update(notification)                          # SITE: site work
        return Done()

with Client() as rp:
    report = SyncRunner(rp, MySite(), journal=Journal("rp_client.sqlite3")).run_once()
    print(report.summary())
```

The site never calls the API for queue work. The runner owns ordering,
revisions, idempotency keys and acknowledgements, so they are right in one
place.

## Data shapes

### Outcomes (`outcomes.py`)

Frozen dataclasses. A backend method returns one; the runner turns it into the
write.

| Outcome | Meaning |
| --- | --- |
| `Done()` | The work is finished. The queue's final answer (table below). |
| `PersonMapped(rp_person_id, usernames)` | Unmapped user handled. `rp_person_id: str \| None` (sent only when `needs_rp_person_id`), `usernames: Mapping[int, str]` resource_id to username. |
| `ProjectMapped(rp_project_id)` | Unmapped project handled. |
| `Provisioned(rp_person_id=None, resource_username=None)` | Membership created; mapping and username may ride on the same PATCH. |
| `Hold(reason)` | `on-hold`, with the queue's `rp_operation` where it has one. |
| `InProgress(reason=None)` | `in-progress`, likewise. |
| `Decline(reason)` | `declined`. |
| `Skip(reason=None)` | Write nothing; the item stays queued for the next pass. |

The API hides `on-hold` and `in-progress` items by default. Task queues and
`tasks.todo` are read with `include_on_hold` and `include_in_progress`, so a
held item is offered to the backend on every pass and the site can finish it.
An outcome that repeats the item's recorded hold (same state, operation and
reason) writes nothing and counts as skipped.

Each queue accepts a fixed set of outcomes. Anything else is a failure for that
item, reported with the queue and IDs, never a guess.

### Queue registry (`queues.py`)

One table of `QueueSpec` rows, in pass order. A row names the queue, how to
read it, the backend method, the outcomes it accepts, the `rp_operation` for
holds, and the function that answers it. The runner has no per-queue branches;
adding a queue is adding a row.

| # | Queue | Backend method | Accepts | Answer |
| --- | --- | --- | --- | --- |
| 1 | `notifications.merged_users` | `merge_people(n)` | Done, Skip | acknowledge (no body) |
| 2 | `notifications.suspended_users` | `suspension_changed(n)` | Done, Skip | acknowledge with version |
| 3 | `tasks.remove_project_account_users` | `disable_membership(pau)` | Done, Hold, InProgress, Skip | PATCH `/project_account_users/{id}` `disabled`; holds use `rp_operation=disable` |
| 4 | `tasks.deactivate_project_accounts` | `deactivate_account(acct)` | Done, Hold, InProgress, Decline, Skip | PATCH `/project_accounts/{id}` `inactive`; holds use `deactivate` |
| 5 | `notifications.modified_users` (`user_history=True`) | `update_person(n)` | Done, Skip | acknowledge with version |
| 6 | `tasks.unmapped_users` | `ensure_person(u)` | PersonMapped, Skip | `users.maps.create` if `needs_rp_person_id`; `resource_user_accounts.create` per `username_needed_for_resources` entry the outcome names |
| 7 | `resource_user_states` sync | `resource_user_states(resource)` | iterable of sync items, or `None` to skip | `resource_user_states.sync` per site resource, `missing` and `missing_comment` from settings |
| 8 | `notifications.modified_projects` (`project_history=True`) | `update_project(p)` | Done, Skip | acknowledge with version |
| 9 | `tasks.unmapped_projects` | `ensure_project(p)` | ProjectMapped, Skip | `projects.map.create` |
| 10 | `tasks.new_allocations` | `provision_allocation(a)` | Done, Hold, InProgress, Decline, Skip | PATCH `/action_resources/{allocating_action.action_resource_id}` with its `write_revision`; `provisioned` also turns the pending account active |
| 11 | `tasks.new_actions` | `apply_action(action, resource)` once per unanswered `resources[]` entry | Done, Hold, InProgress, Decline, Skip | PATCH `/action_resources/{entry.action_resource_id}` |
| 12 | `tasks.reactivate_project_accounts` | `activate_account(acct)` | Done, Hold, InProgress, Decline, Skip | PATCH `/project_accounts/{id}` `active`; holds use `activate` |
| 13 | `tasks.add_project_account_users` | `provision_membership(pau)` | Provisioned, Hold, InProgress, Decline, Skip | PATCH `/project_account_users/{id}` `provisioned`; holds use `provision` |
| 14 | `tasks.exceptions` | `review_exception(exc)` | return value ignored | none; read-only report, read with `iter` |

Removals and suspensions come first so access is taken away before anything is
granted; identities and projects come before the accounts and memberships that
need them.

`Decline` on a project account first reads `decline_preview`, logs its
`consequences`, and sends the preview itself as `expected_revision`.

### Backend (`backend.py`)

`SiteBackend` is a base class with one method per row above. Each default
raises `NotImplementedError` and its docstring is the `SITE:` guidance: what the
site must do, which fields of the item matter, which outcomes it may return.
The runner skips a queue whose method the subclass did not override, without
reading it, and reports it as "not handled". A site can start with users only.

### Writes and idempotency (`journal.py`)

Every write that takes an `Idempotency-Key` goes through one `Writer`. It
fingerprints the intent (SDK operation, path arguments, body, resolved
revision), asks the `Journal` for that fingerprint's key (creating a UUID the
first time), sends the write with it, and deletes the row on success. A crash or
transport failure leaves the row, so the next pass sends the same intent with
the same key and the server replays instead of applying twice. Rows older than
23 hours are pruned on open (keys expire after 24). `Journal(":memory:")` for
tests; a file path for real runs; stdlib `sqlite3`.

Acknowledgements take no key; the notification version makes them safe to
repeat.

`Journal.single_pass()` is the pass lock: a non-blocking `flock` on
`<journal>.lock`, held for one real pass. A second pass raises
`PassAlreadyRunning` before it reads anything, so the site's own work is never
done twice at once. The system releases the lock when the holder exits. An
in-memory journal and a dry run take no lock. Windows has no `flock`, so
passes there are not locked.

### Runner (`runner.py`)

`SyncRunner(rp, backend, *, journal, page_size=100, queues=None, dry_run=False, missing=None, missing_comment=None)`
and `run_once() -> PassReport`.

1. `rp.me()`: credentials and RP API process; caches page limits.
2. `rp.tasks.todo()` and `rp.notifications.summary()`; skip queues they report
   empty.
3. For each enabled, implemented queue in order, `drain` it (the SDK re-reads
   from offset 0 and steps past items left in place, so skipped or failing
   items never loop), call the backend per unit, check the outcome, write.

Per-item error policy, one table in the runner:

| Event | Result | Pass continues? |
| --- | --- | --- |
| Backend raises | `failed` | yes |
| Outcome not accepted by the queue | `failed` | yes |
| `Skip` | `skipped` | yes |
| `RevisionConflictError`, `NotificationVersionConflictError` | `stale` (fresh copy next pass; never re-read and overwrite) | yes |
| `IdempotencyKeyConflictError` | `failed`; the journal row is dropped | yes |
| Other `APIStatusError`, `TransportError` | `failed` | yes |
| `AuthenticationError`, `PermissionDeniedError` | raised from `run_once` | no |
| Another pass holds the journal's lock | `PassAlreadyRunning` raised from `run_once` before any read | no |
| `me().key_access == "read"` on a real pass | `ReadOnlyKey` raised from `run_once` before any backend call | no |

`dry_run=True` reads the queues and reports `planned` units without calling the
backend or writing.

`PassReport` holds per-queue counts (`handled`, `skipped`, `stale`, `failed`,
`planned`, `not_handled`), each failure with queue, item IDs, error and
`request_id`, and `ok` (no failures). One log line per item on the
`allocations_rp_client` logger.

### Settings (`config.py`)

`load_settings(path) -> Settings` parses a TOML file at the boundary into a
frozen dataclass: `[api]` (`base_url`, `site`, `api_key_env`, default
`RP_API_KEY`; the key itself never sits in the file), `[sync]` (`page_size`,
`journal`, `queues`, `missing`, `missing_comment`), `[backend]` (`class = "module:Name"`,
`options` passed to its constructor). `Settings.client()`, `.backend()` and
`.runner(client)` build the pieces.

`site_status(rp) -> SiteStatus` returns `me`, the todo list and the
notification summary: the data behind a future `status` command.

## Examples

Mirroring amieclient's `examples/`:

- `examples/process_queues.py`: the template. A `SiteBackend` subclass with
  every method present and every site-specific step marked `# SITE:`, then one
  pass from `config.toml`. This is the `process_packets.py` analog.
- `examples/config.toml`
- Single-purpose scripts, each a few lines on the SDK: `check_site.py`,
  `map_user.py`, `acknowledge_notification.py`, `decline_account.py` (preview,
  then decline), `set_resource_user_state.py`, `sync_resource_user_states.py`
  (dry run, then apply), `block_user.py`, `browse.py` (users, projects,
  allocations with history, lookups, resources, publications, resource user
  summary), `sandbox_run.py` (start a scenario, run one pass, advance).

The README carries a coverage table: every SDK operation, and whether the runner
or an example exercises it.

## Testing

- Unit, through the public surface: a real SDK `Client` on an
  `httpx.MockTransport`/respx router that serves queue pages and records
  writes. Assert what the API receives: method, path, body,
  `Expected-Revision`, `Idempotency-Key`, and that an acknowledgement is sent
  only after the backend returned `Done`.
- One test per error-policy row, the dry run, an unimplemented queue, and crash
  replay (a transport failure on the first pass, the same key on the second).
- Opt-in end to end against a sandbox deployment (`RP_API_INTEGRATION=1`): a
  catalog scenario, a demo backend, two passes. The first clears the queues and
  the second finds nothing.

## Out of scope

CLI (`src/rpapi_cli`), async runner, per-resource filtering,
answering `inactive` with a reason to refuse a reactivation (sites can call the
SDK directly), run history.

## Deviations

Where the API contradicted this document, the code follows the API.

- A sync that returns no states (`None` or an empty list) is a `Skip`, not an empty sync. An empty list would clear or disable every person when `missing` is set.
- A sync result with `counts.errors` above zero is a failure, so a half-applied list is not reported as done.
- `Decline` on an account sends the `source_revision` from the decline preview as `Expected-Revision`, not the item's own revision.
- `new_actions` answers the `resources[]` entries that are `pending`, `on-hold` or `in-progress`. Entries already provisioned or declined are skipped.
- Held items are hidden by default, so the runner requests them (found walking the sandbox `holds` scenario, which stalled at its second step without them).
- Resources that are inactive are skipped for the user-state sync.
- `Settings.backend()` adds the config file's directory to `sys.path` so `module:Class` resolves beside the file.
- The unaccepted-outcome case raises `OutcomeRejected` inside the runner and is reported as `failed`.
- The sync queue runs on every pass. A demo backend that must show an empty second pass leaves `resource_user_states` and `review_exception` unimplemented.
