---
name: allocations-rp-api
description: Work with the ACCESS Allocations RP API as a Resource Provider. Use when the task involves the `rpapi` command, the `allocations_rp_client` queue runner, the `allocations_rp_api_sdk` Python SDK, RP_API_URL / RP_API_SITE / RP_API_KEY, or RP work such as mapping users and projects, provisioning allocations and project accounts, answering task queues, acknowledging notifications, or syncing resource user states.
---

# ACCESS Allocations RP API

The API gives a Resource Provider (RP) site its work as task queues and notifications, and takes the site's answers as writes. Three tools sit on top of it. Use the highest one that does the job, and never write raw HTTP.

| The job | Use | Read |
| --- | --- | --- |
| Look something up, export a report, answer one item by hand, bulk-set user states from a CSV | `rpapi` command line | [references/cli.md](references/cli.md) |
| Build or change the site's scheduled integration that works every queue | `allocations_rp_client` (`SiteBackend` + `SyncRunner`) | [references/client.md](references/client.md) |
| Anything the two above do not cover: custom reads, corrections, sandbox control | `allocations_rp_api_sdk` | [references/sdk.md](references/sdk.md) |

## Get the tools

The CLI, the client and this skill come from one repository, <https://github.com/access-ci-org/allocations_rp_api_tools>. They are in beta, so a command or method named here can change. When this skill and `rpapi --help` or the code disagree, trust the code.

Check with `rpapi --help` and `python -c "import allocations_rp_client"`. If either is missing, install the package, which needs Python 3.11 or newer. It holds both, and it brings the SDK from PyPI.

```
uv tool install git+https://github.com/access-ci-org/allocations_rp_api_tools    # the rpapi command on PATH
uv add git+https://github.com/access-ci-org/allocations_rp_api_tools             # the client and the SDK in a uv project
pip install git+https://github.com/access-ci-org/allocations_rp_api_tools        # the same, with pip
```

The client's template and example scripts are not installed with the package. Clone the repository and copy them from `examples/`:

```
git clone https://github.com/access-ci-org/allocations_rp_api_tools.git
```

For the SDK alone, `pip install access-allocations-rp-api-sdk` or `uv add access-allocations-rp-api-sdk`.

## Before anything else

1. Credentials are `RP_API_URL`, `RP_API_SITE` and `RP_API_KEY`, from the environment or an env file (`rpapi --env-file PATH`, or `RP_API_ENV_FILE`). Never print the key, pass it on a command line, or write it into a file you create.
2. Run `rpapi whoami`. It shows the site, the capabilities of this key, and the resources. From Python, `rp.me()` does the same, and `rp.me().key_access` is `"full"` or `"read"`.
3. Find out whether you are on a sandbox: `rpapi list sandbox.scenarios` succeeds on a sandbox deployment and is a 404 anywhere else. If the user has not said which deployment this is, check, and say which one you found before any write.

## Rules for writes

- Develop and test against a sandbox deployment. Write to production only when the user asked for that write.
- Dry run first, every time one exists: `rpapi set ... --dry-run`, `rpapi resource-state set ... --dry-run`, `rpapi resource-state sync` (a dry run unless `--apply`), `python process_queues.py --dry-run`. Show the user the dry-run output before the real write on production.
- A write to an existing record needs the revision you just read. A 409 `write_revision_conflict` means the record changed. Read it again and decide again. Do not loop on it.
- A write you may have to repeat (scripts, schedulers, anything that can crash) carries an idempotency key that you stored before the first attempt. `rpapi` and the client runner do this for you. With the SDK it is your job.
- Acknowledge a notification only after its work is done at the site, and with the `notification_version` you processed. Never read the current version only to acknowledge it.
- Check the stderr line that names what a typed name resolved to, before a production write. A name that two people share exits 1, so pass the id or `--by` and do not retry with a guess.
- Declining a project account also declines its open actions. Read the decline preview first (`rpapi set account ID declined --dry-run`).
- In a user-state sync, `missing: disable` disables enabled people who are not in the list and keeps their records. `missing: clear` deletes records. Use `clear` only for states written for people who were never on the resource.
- Pass `--yes` only when the user approved that exact change.

## What the site is asked to do

Tasks wait until the site answers them. Notifications wait until the site acknowledges them. `rpapi status` shows every queue with its count.

Work the queues in this order, which removes access before it grants it and creates identities before the accounts that need them:

1. `notifications.merged_users`, `notifications.suspended_users`
2. `tasks.remove_project_account_users`, `tasks.deactivate_project_accounts`
3. `notifications.modified_users`, `tasks.unmapped_users`, then the resource user states
4. `notifications.modified_projects`, `tasks.unmapped_projects`
5. `tasks.new_allocations`, `tasks.new_actions`, `tasks.reactivate_project_accounts`
6. `tasks.add_project_account_users`
7. `tasks.exceptions`

The client runner already works them in this order. Reach for it before you write a loop of your own.

A site's answer to a task is an `rp_state`. `on-hold` and `in-progress` keep the item open, and the item comes back on every pass until it is finished or declined. `rpapi set --help` and the SDK's `Literal` types list the states each kind accepts.

Answering an item removes it from its queue, so paging a queue by offset skips items. Use the SDK's `drain()` or the client runner, on a schedule. One pass is not a promise that the queue is empty.

## Errors

`rpapi` exits 0 on success, 1 on an API or item error (and for `status --check` with work waiting), and 2 on a usage, configuration, 401 or 403 error. An API error is one stderr line: `error: <code>: <message> (request <id>)`. Quote the request id when you report a problem.

In Python every error derives from `RPAPIError`. Branch on `error.code`. Stop on `AuthenticationError`, `PermissionDeniedError` and `ReadOnlyKeyError` and tell the user, since a retry cannot help. The SDK already retries what is safe to retry, so do not wrap calls in a retry loop of your own.

## Where the detail lives

Prefer these sources to this skill. They are generated from the code or tested against it.

- `rpapi --help`, `rpapi list` (the catalog of every collection) and `rpapi list NAME --help` (its filters). The CLI is built from the SDK by introspection, so its help is always current.
- The method docstrings in `allocations_rp_client/backend.py` and the scripts in the client's `examples/` directory, at <https://github.com/access-ci-org/allocations_rp_api_tools>. `docs/cli.md` and `docs/client.md` there are the full guides.
- SDK docs: `docs/reference.md` (every route and its method), `revisions.md`, `idempotency.md`, `paging.md`, `notifications.md`, `errors.md`, `retries.md`, `sandbox.md`, at <https://github.com/access-ci-org/allocations_rp_api_sdk/tree/main/docs>.
- The API user guide served by the deployment: <https://rp-api-dev.access-ci.org/guide/user_guide/> (workflows, requests, responses, sandbox).
