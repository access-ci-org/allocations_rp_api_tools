# `allocations_rp_client`: the site's scheduled integration

Use this to build the program that works every queue on a schedule. The site writes one class. The runner does the ordering, the revisions, the idempotency keys, the acknowledgements and the locking.

## Start from the template

1. Copy `examples/process_queues.py` and `examples/config.toml`.
2. Fill in `SiteSystem` and the `# SITE:` lines with calls into the site's own account system (LDAP, Slurm, a local database).
3. Run `python process_queues.py --dry-run`, then `python process_queues.py`, against a sandbox.
4. Schedule it every few minutes. A pass exits 0, or 1 if any item failed.

Do not rewrite the loop. Fill in the methods.

## Rules for a `SiteBackend` method

- Read the method's docstring in `backend.py` first. It says what the site must do and which fields of the item matter.
- Do the site's work, then return an outcome. The runner writes the answer. A method never calls the API to answer its own item.
- Make the site work safe to repeat. A crash between the site work and the answer means the next pass offers the same item again.
- Return `Skip(reason)` when you cannot decide. It writes nothing and the item stays queued.
- Raise when the site work failed. The item is marked failed, nothing is acknowledged, and the pass goes on.
- Delete a method the site does not need. Its queue is then never read.
- Implement a few methods first. An unfilled stub raises, so it is safe.

| Outcome | Use when |
| --- | --- |
| `Done()` | the work is finished |
| `PersonMapped(rp_person_id, usernames)` | `ensure_person`: the person exists locally |
| `ProjectMapped(rp_project_id)` | `ensure_project` |
| `Provisioned(rp_person_id, resource_username)` | `provision_membership` |
| `Hold(reason)`, `InProgress(reason)` | the work waits on something. The item returns every pass |
| `Decline(reason)` | the site refuses. For an account this also declines its open actions |
| `Skip(reason)` | no decision yet |

Each queue accepts only some outcomes. The table under "Backend methods" in the client README lists them, and an outcome the queue does not accept fails the item.

## Resource user states

`resource_user_states(resource)` runs on every pass. Return the full list of states for that resource, or `None` to leave it alone. `[sync] missing` in `config.toml` decides what happens to people you left out: unset leaves them, `"disable"` disables the enabled ones, `"clear"` deletes their records. Start with it unset.

## Running it

- The API key comes from the environment variable named by `[api] api_key_env`. It never goes in `config.toml`.
- One pass at a time. A second pass raises `PassAlreadyRunning` and the template exits 0. Keep the journal on a local disk.
- A read-only key is enough for `--dry-run` and `check_site.py`. A real pass with one stops with `ReadOnlyKey`.
- Authentication and permission errors stop the pass. Every other error fails one item and the pass goes on. See "Error policy" in the README.

## Test against a sandbox

`examples/sandbox_run.py` creates a run for each scenario, makes one runner pass per step, and advances only when the step's checks hold. Swap in the site's backend to prove it end to end:

```
python sandbox_run.py
python sandbox_run.py new_project
```

A scenario that completes without forcing a step is the proof that the backend answers correctly.

## One-off scripts

`examples/` has a script for each by-hand job: `check_site.py`, `map_user.py`, `acknowledge_notification.py`, `decline_account.py`, `set_resource_user_state.py`, `sync_resource_user_states.py`, `block_user.py`, `browse.py`. Copy the closest one before you write SDK code from nothing. For a single manual change, `rpapi` is usually shorter.
