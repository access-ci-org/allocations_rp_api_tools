# allocations-rp-client

A library and a template for Resource Providers. It does for the Allocations RP API what `amieclient` did for AMIE. You copy one file, fill in the `# SITE:` blanks with your site's own work, and run it.

The [Python SDK](https://pypi.org/project/access-allocations-rp-api-sdk/) already maps every route to a typed method, so this package does not wrap routes again. It works every task and notification queue in a safe order, answers each item the way the contract requires, and leaves one small interface for the part only your site can do.

Python 3.11 or newer. The only runtime dependency is the SDK, `access-allocations-rp-api-sdk` (imported as `allocations_rp_api_sdk`). See [client-design.md](client-design.md) for the reasoning.

The client is in beta. Its interface can change between versions.

## Install

The library is part of the `allocations-rp-api-tools` package, with the `rpapi` command. It is not on PyPI, so install it from the repository. The SDK is installed for you.

```
uv add git+https://github.com/access-ci-org/allocations_rp_api_tools
pip install git+https://github.com/access-ci-org/allocations_rp_api_tools
```

The template and the scripts below are in [`examples/`](../examples/). Clone the repository to get them. To run them and the tests from the clone:

```
git clone https://github.com/access-ci-org/allocations_rp_api_tools.git
cd allocations_rp_api_tools
uv sync
uv run pytest tests/client
```

Run the scripts with `uv run python ...` or from the `.venv` that `uv sync` made.

## Quick start

Copy `examples/process_queues.py` and `examples/config.toml`. Fill in `SiteSystem` and the `# SITE:` lines. Then set your key and run a pass.

```
export RP_API_KEY=...
python process_queues.py --dry-run   # show the plan, write nothing
python process_queues.py             # one real pass
```

The unfilled template is safe. Each stub raises, so the item fails and nothing is acknowledged. A method you delete is never run, and its queue is never read. A site can start with one or two methods and add the rest later.

A pass handles what is waiting now and exits with status 0, or 1 if any item failed. Run it on a schedule, every few minutes. Anything a pass left behind is still queued for the next one.

Only one pass runs at a time. A pass locks `<journal>.lock` beside the journal file. A pass that finds the lock held raises `PassAlreadyRunning` before it reads anything, and the template prints that and exits with status 0. The system drops the lock when the process ends, so a crashed pass never leaves it behind. Keep the journal on a local disk, since file locks are unreliable on some network filesystems. A dry run takes no lock.

To try it without touching real data, point `RP_API_URL` at a sandbox deployment and run `examples/sandbox_run.py`. A read-only API key is enough for `--dry-run` and for `check_site.py`. A real pass with one stops with `ReadOnlyKey` before any of your methods is called.

The same thing in code.

```python
from allocations_rp_api_sdk import Client
from allocations_rp_client import Done, Journal, PersonMapped, SiteBackend, SyncRunner

class MySite(SiteBackend):
    def ensure_person(self, user):
        uid = local_db.find_or_create(user)  # SITE: site work
        usernames = {r.resource_id: user.central_username for r in user.username_needed_for_resources or []}
        return PersonMapped(rp_person_id=uid, usernames=usernames)

    def update_person(self, notification):
        local_db.update(notification)  # SITE: site work
        return Done()

with Client() as rp:
    report = SyncRunner(rp, MySite(), journal=Journal("rp_client.sqlite3")).run_once()
    print(report.summary())
```

## Backend methods

The runner calls these in this order. Queues you leave unimplemented are never fetched. Each method's docstring in `backend.py` says what the site must do and which fields of the item matter.

| Queue | Method | Accepted outcomes |
| --- | --- | --- |
| `notifications.merged_users` | `merge_people(n)` | Done, Skip |
| `notifications.suspended_users` | `suspension_changed(n)` | Done, Skip |
| `tasks.remove_project_account_users` | `disable_membership(pau)` | Done, Hold, InProgress, Skip |
| `tasks.deactivate_project_accounts` | `deactivate_account(acct)` | Done, Hold, InProgress, Decline, Skip |
| `notifications.modified_users` | `update_person(n)` | Done, Skip |
| `tasks.unmapped_users` | `ensure_person(user)` | PersonMapped, Skip |
| user states, every pass | `resource_user_states(resource)` | a list of states, or None |
| `notifications.modified_projects` | `update_project(p)` | Done, Skip |
| `tasks.unmapped_projects` | `ensure_project(p)` | ProjectMapped, Skip |
| `tasks.new_allocations` | `provision_allocation(a)` | Done, Hold, InProgress, Decline, Skip |
| `tasks.new_actions` | `apply_action(action, resource)` | Done, Hold, InProgress, Decline, Skip |
| `tasks.reactivate_project_accounts` | `activate_account(acct)` | Done, Hold, InProgress, Decline, Skip |
| `tasks.add_project_account_users` | `provision_membership(pau)` | Provisioned, Hold, InProgress, Decline, Skip |
| `tasks.exceptions` | `review_exception(e)` | None, Done, Skip |

Access is removed before it is granted, and identities exist before the accounts that need them.

## Outcomes

| Outcome | Meaning |
| --- | --- |
| `Done()` | The work is finished. The runner answers the item. |
| `PersonMapped(rp_person_id, usernames)` | Maps the person and creates a username per resource. |
| `ProjectMapped(rp_project_id)` | Maps the project. |
| `Provisioned(rp_person_id, resource_username)` | The membership exists. The mapping and username ride on the same write. |
| `Hold(reason)` | Sets `on-hold`, with the right `rp_operation`. |
| `InProgress(reason)` | Sets `in-progress`. |
| `Decline(reason)` | Sets `declined`. For an account the runner first reads the decline preview and logs the consequences. |
| `Skip(reason)` | Writes nothing. The item stays queued. |

The API hides held and in-progress items unless asked. The runner always asks, so every pass offers them to your backend again. Return `Done` (or `Provisioned`) when the work is finished. Returning the same `Hold` or `InProgress` again writes nothing, as does `Skip`.

A notification is acknowledged only after the backend returned `Done`. It is never acknowledged after a failure.

## Error policy

| Event | Result | Pass goes on |
| --- | --- | --- |
| Backend raises | failed | yes |
| Outcome not accepted by that queue | failed | yes |
| Idempotency key reused with a different body | failed | yes |
| Any other API error status | failed | yes |
| Transport error | failed, key kept for replay | yes |
| Revision or notification version conflict | stale, the next pass sees fresh data | yes |
| `Skip` | skipped | yes |
| Authentication or permission error | raised from `run_once` | no |
| Another pass holds the lock | `PassAlreadyRunning` raised from `run_once`, before anything is read | no |
| Read-only API key on a real pass | `ReadOnlyKey` raised from `run_once`, before any backend call | no |
| A queue read fails | that queue fails alone | yes |

Writes carry an `Idempotency-Key` kept in a sqlite journal. After a crash the next pass reuses the key and the API replays the original result. Keys last 24 hours, so the journal drops rows older than 23.

`drain` reads each queue from offset 0 and yields each entity once. Each write uses the item's own revision as `Expected-Revision`.

## Configuration

`examples/config.toml` shows every key. The API key is read from the environment variable named by `api_key_env`. It never goes in the file.

| Section | Key | Meaning |
| --- | --- | --- |
| `[api]` | `base_url`, `site`, `api_key_env` | Connection. `RP_API_URL` and `RP_API_SITE` also work. |
| `[sync]` | `page_size`, `journal`, `queues`, `missing`, `missing_comment` | Page size, journal path (the pass lock sits beside it), optional queue subset, and what a user-state sync does with people you left out: `missing = "disable"` disables the enabled ones (with an optional `missing_comment`), `"clear"` deletes their states. Unset leaves them alone. The old `clear_missing` key is a config error. |
| `[backend]` | `class`, `options` | `module:Class` and its keyword arguments. |

`load_settings(path)` returns `Settings`. Use `.client()`, `.backend()` and `.runner(client, backend, dry_run=)`. The template builds `MySite` itself and passes it `[backend] options`. `[backend] class` is for code that calls `.backend()`.

## Examples

All are in `examples/` and compile under `python -m py_compile`.

| File | What it does |
| --- | --- |
| `process_queues.py` | The template. Copy it and fill in the `# SITE:` blanks. |
| `config.toml` | Settings for the template. |
| `check_site.py` | Shows identity and every queue with work. |
| `map_user.py` | Records your ID for a person. |
| `acknowledge_notification.py` | Acknowledges one notification. |
| `decline_account.py` | Previews a decline, then declines with `--yes`. |
| `set_resource_user_state.py` | Sets one person's state on a resource. |
| `sync_resource_user_states.py` | Sends a whole state list, dry run first. |
| `block_user.py` | Blocks or unblocks a person. |
| `browse.py` | Reads a few rows from each reading route. |
| `sandbox_run.py` | Walks sandbox scenarios with a yes-to-everything backend, never forcing a step, and prints the checks a step still waits for. Swap in your backend to try it. |

## Tests

`uv run pytest tests/client` runs the unit tests. They use a real SDK `Client` on a mocked transport and assert the method, path, body, `Expected-Revision` and `Idempotency-Key` of every write.

`tests/client/integration/` is opt-in. Set `RP_API_INTEGRATION=1`, `RP_API_URL`, `RP_API_SITE` and `RP_API_KEY`. `test_sandbox.py` runs two passes over a new project. `test_scenarios.py` walks every catalog scenario: its backend answers what each step's `wait_for` asks, and the sandbox advances only when those checks hold, so the scenario completing is the pass. Account changes a site makes on its own initiative (deactivate, decline, take back) go through the SDK, as they would at a site.

## SDK coverage

Every operation in the SDK reference is either run by the runner, shown in an example, or not used.

| SDK operation | Use |
| --- | --- |
| `me()` | runner, start of each pass, and `check_site.py` |
| `tasks.todo()`, `notifications.summary()` | runner and `check_site.py` |
| `tasks.unmapped_users`, `unmapped_projects`, `new_allocations`, `new_actions`, `deactivate_project_accounts`, `reactivate_project_accounts`, `add_project_account_users`, `remove_project_account_users`, `exceptions` | runner queues |
| `notifications.modified_users`, `modified_projects`, `merged_users`, `suspended_users` (read and acknowledge) | runner queues. `acknowledge_notification.py` for one by hand |
| `users.maps.create` | runner (`ensure_person`) and `map_user.py` |
| `projects.map.create` | runner (`ensure_project`) |
| `resource_user_accounts.create` | runner (`ensure_person` usernames) |
| `project_account_users.update` | runner (membership queues) |
| `project_accounts.update`, `project_accounts.decline_preview` | runner and `decline_account.py` |
| `action_resources.update` | runner (allocation and action queues) |
| `resource_user_states.sync` | runner (every pass) and `sync_resource_user_states.py` |
| `resource_user_states.set`, `.get`, `.iter` | `set_resource_user_state.py` |
| `users.update`, `users.get` | `block_user.py` |
| `users.iter`, `projects.iter`, `allocations.iter`, `resources.iter`, `publications.iter`, `resource_user_summary.iter`, `lookups.countries.iter` | `browse.py` |
| `sandbox.runs.create`, `.advance`, `.get`, `.delete`, `sandbox.scenarios.iter` | `sandbox_run.py` and the integration tests |
| `sandbox.scenarios.get`, `sandbox.personas.list`, `.save`, `.delete` | not used. They choose who a run's people are (`cast`). The scenario walk uses the defaults. |
| `actions.*`, `allocations.get`, `projects.get`, `projects.actions`, `projects.allocations`, `projects.publications`, `project_accounts` reads, `project_account_users` reads, `project_users`, `publications.get`, `resources.get`, `resource_user_accounts` reads, `users.maps` reads | not used. They are reads for reporting. The queues already carry the data the runner needs. Call the SDK directly. |
| `action_resources.get`, `resource_user_summary` beyond `browse.py` | not used. The queue items carry the revision. |
| `lookups.*` other than countries | not used. Static reference data. Call the SDK directly. |
| `projects.map.get`, `.update`, `.delete`; `users.maps.update`, `.delete`; `resource_user_accounts.update`, `.delete`; `resource_user_states.delete` | not used. Corrections by hand. Call the SDK directly. |
| `*.write_actions(...)` | not used. The runner already knows which write each queue allows. |
| `sandbox.events`, `sandbox.runs.list`, `.delete_all`, `.add_event` | not used. Sandbox setup beyond the scenario walk. |
