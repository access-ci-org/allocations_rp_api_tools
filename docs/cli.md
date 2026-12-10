# rpapi

A command-line tool for the ACCESS Allocations RP API, built on the [Python SDK](https://github.com/access-ci-org/allocations_rp_api_sdk). It is for RP system admins and allocations admins: see what is waiting, look up a person or project on one screen, answer one task, acknowledge one notification, bulk-set resource user states, and export reports.

The automated loop that works every queue on a schedule is a different tool, [`allocations_rp_client`](client.md), in the same package. `rpapi` is the tool a person uses next to it.

`rpapi` is in beta. Its commands and options can change between versions.

## Install

You need Python 3.11 or newer.

```
uv tool install git+https://github.com/access-ci-org/allocations_rp_api_tools
rpapi --help
```

The [README](../README.md#install) has the other ways to install, and how to run from a checkout.

## Configure

Credentials come from three variables, and only from them:

| Variable      | Meaning                          |
| ------------- | -------------------------------- |
| `RP_API_URL`  | API base URL                     |
| `RP_API_SITE` | your site name                   |
| `RP_API_KEY`  | your site's API key              |

Set them in the environment, or put them in a file of `KEY=VALUE` lines (`#` comments and an optional `export` are fine) and point at it:

```
rpapi --env-file ~/.config/rpapi.env whoami
export RP_API_ENV_FILE=~/.config/rpapi.env     # same thing, for every command
```

Values in the file win over the process environment. Keep the file readable by you only (`chmod 600`). The key is never printed, not even in errors. `rpapi --help` and every subcommand's `--help` work with no credentials.

## Global options

These work before or after the subcommand.

| Option                         | Meaning                                                                                      |
| ------------------------------ | -------------------------------------------------------------------------------------------- |
| `--env-file PATH`              | credentials file (else `$RP_API_ENV_FILE`)                                                   |
| `-o`, `--output FORMAT`        | `table` (default), `json`, `jsonl`, `csv`                                                    |
| `--fields a,b.c`               | columns to print, as dotted paths into the record; replaces the default columns              |
| `--timeout SECONDS`            | request timeout, default 30                                                                  |

Output formats:

- `table`: aligned columns, long values cut with an ellipsis, `-` for null. Commands that show one record (`get`, `user show`, `project show`) print key/value sections instead.
- `json`: one array of full records; a single record prints as one object.
- `jsonl`: one record per line, streamed as pages arrive (works with `--all`).
- `csv`: header plus rows over the chosen columns; nested values are JSON-encoded in the cell.

Everything meant for a person (hints such as `more results: pass --all`, write summaries, previews) goes to stderr, so stdout is always just data.

## Exit codes

| Code | Meaning                                                                                                    |
| ---- | ---------------------------------------------------------------------------------------------------------- |
| 0    | success (and `status --check` with nothing waiting)                                                        |
| 1    | API error, item errors in a sync, ambiguous or empty lookup, `status --check` with work waiting             |
| 2    | usage or configuration error, a refused confirmation, a 401 or 403                                          |

An API error prints one line to stderr, `error: <code>: <message> (request <id>)`, followed by one line per field error. There is no traceback for an API error.

## Reading anything: `list` and `get`

`rpapi list` and `rpapi get` reach every collection and detail route of the SDK. They are discovered from the SDK by introspection, so a regenerated SDK grows the CLI with no code. Filters, sort keys, include flags and their choices all come from the SDK signatures.

```
rpapi list                       # the catalog: every NAME, its path parameters, whether list/get exist
rpapi list users --help          # the filters for one collection
```

```
$ rpapi list resources
RESOURCE_ID  RESOURCE_NAME                  IS_ACTIVE  ACTIVATION_START_DATE  ACTIVATION_END_DATE  BILLABLE_UNIT_TYPE
2903         bridges2-em.psc.xsede.org      true       2020-09-01             -                    Core-hours
2900         bridges2-rm.psc.xsede.org      true       2020-09-01             -                    Core-hours
```

`rpapi list NAME [PATH_PARAMS...] [--filter VALUE ...] [--all] [--limit N] [--offset N] [--total]`

- Filters are `--kebab-case` flags. Booleans are `--flag` and `--no-flag`. Enumerated filters list their choices in `--help` and reject anything else.
- Dates take `2027-01-31`, `today`, or a count of days from today, `+30d` or `-7d`. A leading minus needs the equals form: `--end-before=-7d`.
- Without `--all` you get one page (`--limit`, default 100) and a hint on stderr when more exist. `--total` asks the server for the total count and prints `total: N` on stderr. `--all` follows every page.
- Collections under a parent take the parent id: `rpapi list users.maps 42`, `rpapi list projects.actions 2`.
- Detail routes take their ids positionally and their include flags as options:

```
rpapi get users 2 --resource-user-accounts --resource-user-states
rpapi get projects 2 --project-accounts --allocations -o json
rpapi get users.maps 42 7
```

Queues are collections too: `rpapi list tasks.unmapped_users`, `rpapi list notifications.modified_users`.

## `whoami`

Site, organization, API version, what this key may do, and the site's resources (GET `/v1/me`).

```
$ rpapi whoami
site_name             PSC
organization_name     Pittsburgh Supercomputing Center
api_version           0.1.0
capabilities (11):
  CAPABILITY                         ALLOWED
  view_tasks                         true
  update_project_account_state       true
  ...
resources (8):
  RESOURCE_ID  RESOURCE_NAME                IS_ACTIVE
  2900         bridges2-rm.psc.xsede.org    true
```

## `status [--check] [--tasks-only]`

One table of every task queue and notification with its count. Queues the server omits because they are empty print as 0.

```
$ rpapi status
KIND          QUEUE                        COUNT
notification  modified_users               58755
task          new_allocations              51
task          unmapped_users               21
...
```

`--check` is for cron and monitoring: it prints nothing and exits 0 when every count is 0, and prints the table and exits 1 when anything waits. Notifications count too, so a deployment with a standing backlog of notifications always exits 1. `--tasks-only` leaves notifications out of the table and the exit code, so the check fires only when a task waits.

```
rpapi status --check --tasks-only || mail -s "RP API tasks waiting" rp-admins@example.edu
```

## `user show WHO`

One screen for a person: profile, RP state, central suspension, your mappings, the username on each resource with its resource user state, and project account memberships. This is the helpdesk command, for "why can't jdoe log in?".

```
rpapi user show jdoe
rpapi user show 1001
rpapi user show jdoe@example.edu
rpapi user show A-000001P --by rp_person_id
```

WHO is a person_id when it is all digits, an email when it has `@`, otherwise it is searched as a central username, a resource username and an rp_person_id, all three. One person must match. If the name is one person's central username and another's resource username, the command prints both candidates and exits 1, and no command guesses. No match also exits 1. A name that resolves prints one line on stderr, such as `jdoe: user 1001 (Jane Doe, jdoe) by resource_username`. `--by person_id|central_username|resource_username|email|rp_person_id` forces one reading. `-o json` gives the full record.

```
$ rpapi user show jdoe
person_id             1001
name                  Jane Doe (jdoe, jdoe@example.edu)
organization          Example University
rp_state              normal
suspended_centrally   false
rp_person_ids         A-000001P
resources (3):
  RESOURCE_NAME              RESOURCE_USERNAME  RESOURCE_USER_STATE  COMMENT
  bridges2-rm.psc.xsede.org  jdoe               disabled             inactive since 2024-08-27
```

## `project show WHO`

One screen for a project: title, PI, mapping, accounts per resource with their states, current allocations with used and remaining amounts, and the roster size. WHO is a project_id (digits), a grant number, or an rp_project_id. A grant number and an rp_project_id are both searched, and one project must match. `--by project_id|grant_number|rp_project_id` forces one.

```
$ rpapi project show ABC240001
project_id     2
grant_number   ABC240001
pi             Sam Roe (sroe, sroe@example.edu)
rp_project_id  ABC240001P
roster         149 (1 allocation_manager, 2 co_pi, 1 pi, 145 user)
accounts (4):
  RESOURCE_NAME              PROJECT_ACCOUNT_ID  CENTRAL_STATE  RP_STATE  CURRENT_ALLOCATION  TOTAL_CHARGED  BALANCE  END_DATE
  bridges2-rm.psc.xsede.org  5012                inactive       inactive  900000.0            1299548.571    ...      2022-09-30
latest_allocations (4):
  ...
```

An unmapped project shows `unmapped` as its rp_project_id.

## Writes

Every write goes through `set`, `map`, `username`, `ack` or `resource-state`. There is no generic update command. Each write that changes an existing record reads it first, prints what it will do on stderr, and sends the revision it just read in `Expected-Revision`, plus a fresh `Idempotency-Key`. A 409 means someone else changed the record: re-run to read it again.

### Your own identifiers

Wherever a write asks for an ACCESS numeric id, you can give your own identifier instead: an rp_person_id, a resource username, a central username, an email, an rp_project_id or a grant number. The positional word count picks the form. The numeric forms work as before and send no lookup, because some people and projects have no mapping yet.

How a typed WHO is read:

- All digits is the id (person_id, project_id). To use digits as a username, add `--by`.
- A person with `@` is read as an email only.
- Anything else is searched under every reading at once. People: central username, resource username, rp_person_id. Projects: grant number, rp_project_id. Exactly one record must match. Two readings that find two different people (one's central username is another's resource username) print both and exit 1 with nothing written.
- No match exits 1 with nothing written.
- `--by` forces one reading. Its choices are people `person_id|central_username|resource_username|email|rp_person_id` and projects `project_id|grant_number|rp_project_id`.
- Where a RESOURCE is also on the line, a resource username is looked up on that resource only. `username add` does not do this, since the person may have no username there yet.

A name that resolves prints one stderr line before the write line, for example `jdoe: user 1001 (Jane Doe, jdoe) by resource_username`. The write line still names the numeric id, so you see what the names turned into. `--dry-run` does the lookups and sends no write.

### `set KIND ... STATE`

Moves one record to a new `rp_state`.

| KIND         | Forms                                                                                | STATE choices (from the SDK)                                         | Options                                                      |
| ------------ | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------- | ------------------------------------------------------------ |
| `account`    | `PROJECT_ACCOUNT_ID STATE` or `PROJECT RESOURCE STATE [--by]`                        | active, inactive, declined, on-hold, in-progress                     | `--operation activate\|deactivate`, `--reason`               |
| `membership` | `PROJECT_ACCOUNT_USER_ID STATE` or `WHO PROJECT RESOURCE STATE [--by] [--project-by]` | provisioned, disabled, declined, on-hold, in-progress, suspended     | `--operation provision\|disable`, `--reason`, `--username`, `--rp-person-id` |
| `action`     | `ACTION_RESOURCE_ID STATE` (no local identifier names an action)                      | pending, on-hold, in-progress, provisioned, declined                 | `--reason`                                                   |
| `user`       | `WHO STATE [--by]` (WHO may be a person_id)                                           | normal, blocked, suspended                                           | `--reason`                                                   |

PROJECT is read as a project (see above, `--by` for `account`, `--project-by` for `membership`). RESOURCE is an id or an exact name. An account is the one account of that project on that resource, and a membership is the one membership of that person on that project and resource. None found, or more than one, prints the candidates and exits 1. An unknown STATE word exits 2.

`--operation` goes only with `on-hold` and `in-progress`, where the API requires it: it says which work is waiting. With any other state the API answers 422.

```
$ rpapi set account 4021 inactive --reason "allocation ended"
account 4021: active -> inactive (reason=allocation ended)
updated account 4021

$ rpapi set account ABC240001 bridges2-rm.psc.xsede.org inactive --dry-run
ABC240001: project 2 (ABC240001, Demo allocation) by grant_number
account 4021: active -> inactive
dry run: nothing written

$ rpapi set user jdoe blocked --reason "security hold"
$ rpapi set membership jdoe ABC240001 bridges2-rm.psc.xsede.org provisioned --username jdoe
$ rpapi set membership jdoe ABC240001 bridges2-rm.psc.xsede.org on-hold --operation provision --reason "waiting for training"
```

`--dry-run` stops after the first line and sends nothing.

Declining an account also declines its open actions, so `set account ... declined` fetches the decline preview, prints how many action resources it affects and the consequences, and then asks. Pass `--yes` to answer in advance; on a terminal without it you get a `y/N` prompt on stderr; otherwise it exits 2 and writes nothing. The write uses the preview's revision.

```
$ rpapi set account 5012 declined --dry-run
account 5012: inactive -> declined
declining affects 0 action resources {'pending': 0, 'on-hold': 0, 'in-progress': 0}
action resources: none
  Records the account as declined and declines its pending, on-hold and in-progress action resources with the same reason.
dry run: nothing written
```

### `map user|project WHO VALUE`

WHO is usually a central username, an email or a grant number, since the mapping does not exist yet. A person_id or project_id works too.

```
rpapi map user jdoe A-000001P
rpapi map project ABC240001 ABC240001P
rpapi map user 1001 A-000001P
```

### `username add|rm`

```
rpapi username add jdoe bridges2-rm.psc.xsede.org jdoe          # WHO RESOURCE USERNAME; RESOURCE: id or exact name
rpapi username rm A-000001P bridges2-rm.psc.xsede.org jdoe --yes  # WHO RESOURCE USERNAME, WHO searched on that resource
rpapi username rm 3077 --yes                                    # RESOURCE_USER_ID; reads the revision, then deletes
```

`username rm` finds the one username record of that person on that resource whose username matches exactly. It prints what it will delete and refuses without `--yes` (or a `y` at a terminal).

### `ack KIND WHO [--version N] [--by]`

KIND is `modified-users`, `modified-projects`, `merged-users` or `suspended-users`. `modified-users` takes a person and `modified-projects` takes a project, each by the same readings as above. `merged-users` and `suspended-users` take the notification's own id (a merged_user_id, a suspension_id), which no local identifier names, so they stay numeric. `modified-users`, `modified-projects` and `suspended-users` need `--version`, the `notification_version` you processed. The tool never reads the current version and acknowledges it for you, because that would acknowledge changes nobody looked at; without `--version` it exits 2 and sends no request. `merged-users` takes none.

```
rpapi ack modified-users A-000001P --version 7 --by rp_person_id
rpapi ack modified-projects ABC240001 --version 3
rpapi ack merged-users 3
```

### `resource-state set WHO RESOURCE STATE`

```
rpapi resource-state set jdoe bridges2-rm.psc.xsede.org enabled --comment "reinstated"
rpapi resource-state set A-000001P 2900 blocked --by rp_person_id --dry-run
rpapi resource-state set 12345 bridges2-rm.psc.xsede.org disabled --by resource_username
```

WHO is read as above, and a resource username is looked up on RESOURCE only. All digits is a person_id, so a numeric rp_person_id or username needs `--by rp_person_id` or `--by resource_username`. The write names the resolved person_id. RESOURCE is an id or a name. It looks up the existing state first so a replacement carries its revision; a new state is created without one. `--dry-run` prints the change and stops.

### `resource-state sync RESOURCE FILE`

Makes a resource's user states match a CSV. The common use is a file of only your enabled users: `--missing disable` then disables everyone on the resource who is not in the file and is currently enabled, and keeps their records. FILE is a CSV with a header, or `-` for stdin. Columns: one identifier of `resource_username`, `person_id`, `rp_person_id` per row (a column may be empty on a row, but exactly one must be filled), `resource_user_state`, and optionally `comment`.

```
resource_username,resource_user_state,comment
jdoe,disabled,inactive since 2024-08-27
asmith,enabled,
```

It is a dry run unless you pass `--apply`. A dry run sends `dry_run=true` (nothing is written) and prints the counts. `--apply` runs the dry run over the whole file first, then the real sync. One request holds up to 20,000 rows and 20,480,000 bytes, which is what the API takes. A longer file goes in as few requests as it needs. `--max-request-bytes N` lowers the byte limit, for a network that puts a proxy with a smaller limit in front of you. A 413 from such a proxy says to lower it. Across requests the server cannot see that two rows name the same person, so such rows are not merged and the later request's row wins; the CLI warns when it splits a file. The file is checked before any request, and a bad row stops everything with its line number.

```
$ rpapi resource-state sync bridges2-rm.psc.xsede.org states.csv
dry run: nothing written; pass --apply to write
line 4: not_found resource_username: Person not found for site.
resource_id    2900
resource_name  bridges2-rm.psc.xsede.org
dry_run        true
items          3
created        0
updated        1
unchanged      1
merged         0
cleared        0
disabled       0
errors         1
```

Disable everyone who is not in an enabled-users file (dry run first, then `--apply`):

```
$ rpapi resource-state sync bridges2-rm.psc.xsede.org enabled-users.csv --missing disable
dry run: nothing written; pass --apply to write
would disable person_id=41 (A-000041P): was enabled
would disable person_id=42: was enabled
resource_id    2900
resource_name  bridges2-rm.psc.xsede.org
dry_run        true
items          118
created        0
updated        0
unchanged      118
merged         0
cleared        0
disabled       2
errors         0
```

Item errors go to stderr as `line N: code field: message`. When the dry run reports item errors, `--apply` still goes on and writes the rows that had no errors; the rows with errors are skipped. The exit code is then 1, so a script can tell that some rows were not applied. Read the errors before you rely on the result.

`--missing disable` sets everyone on the resource who is not in the file and is `enabled` to `disabled`, and keeps their records. Suspended, blocked and disabled people are left alone. Add `--missing-comment TEXT` to record why on each person it disables; without it, each disabled person's existing comment is cleared, as a CSV row without a comment does. `--missing-comment` without `--missing disable` is a usage error (exit 2).

`--missing clear` deletes the state record of everyone on the resource who is not in the file, whatever their state. Use it only to remove states written for people who were never on the resource. To mark people who left, use `--missing disable`.

Both values list every affected person on stderr (`would disable` or `would clear` in a dry run, `disabled` or `cleared` after `--apply`) and count them in `disabled` or `cleared`. If the server could not identify a person in the file it changes nobody and says why, so a stale identifier never disables or clears someone.

`--missing` only makes sense for a whole list in one request, so it is refused when the file needs more than one request, which is a file of more than 20,000 rows. With `--missing disable` the file needs only the people who are enabled, so a resource with 50,000 people of whom 18,000 are enabled fits in one request. Files saved by Excel or PowerShell as UTF-8 (with a byte-order mark) are read as they are. Rows that name the same person (for example two usernames of one person) are merged by the server: `enabled` wins, then `blocked`, `suspended`, `disabled`, and the earliest row wins a tie, with its comment. The other rows are counted in `merged`, and each person gets one stderr line such as `lines 2, 5 name person 1234; applied line 2 (enabled)`. Merging only happens within one request.

## Recipes for allocations admins

Allocations and project accounts both filter on their dates: `--start-after`, `--start-before`, `--end-after` and `--end-before`, each inclusive. An allocation's dates are its request's. A project account's start is its first allocation's start (`initial_start_date`), and its end is its current allocation's end.

Project accounts ending in the next 30 days, one row per project and resource, with the balance left:

```
rpapi list project_accounts --rp-state active --end-after=today --end-before=+30d --all -o csv > ending-soon.csv
```

The same for allocations, one row per request:

```
rpapi list allocations --central-state active --is-current --end-after=today --end-before=+30d --all -o csv > allocations-ending-soon.csv
```

`--is-current` picks each account's active allocation, or its last active one when none is active, so a renewal that hasn't started yet is not current. It does not mean the allocation is still running; `--end-after=today` does that. Without it, allocations that already ended but are still active centrally come too.

Allocations that ran at any time during a reporting period, here July to September 2026. An allocation overlaps the period when it starts before the period ends and ends after it starts:

```
rpapi list allocations --start-before=2026-09-30 --end-after=2026-07-01 --all -o csv > 2026-q3.csv
```

New since the start of the quarter. Allocations include renewals; project accounts count only accounts whose first allocation started then:

```
rpapi list allocations --start-after=2026-10-01 --all -o csv
rpapi list project_accounts --start-after=2026-10-01 --all -o csv
```

Allocations for one resource, with every field the server sends:

```
rpapi list allocations --resource-name bridges2-rm.psc.xsede.org --all -o json > bridges2-rm.json
```

Pick your own columns:

```
rpapi list allocations --all -o csv --fields grant_number,resource_name,end_date,current_allocation,charged_amount
```

A project roster:

```
rpapi list project_users --project-id 2 --all -o csv > roster-ABC240001.csv
```

Accounts still waiting on you, and who is blocked:

```
rpapi list tasks.deactivate_project_accounts --all -o csv > to-deactivate.csv
rpapi list users --rp-state blocked --all -o csv
```

A project's full detail as JSON, for a report or a ticket: `rpapi project show ABC240001 -o json`.

## Recipes for system administrators

Watch the queues from cron and get mail only when work waits (cron mails any output, and `--check` prints nothing when idle). Add `--tasks-only` if notifications pile up between runs of your sync:

```
*/15 * * * *  RP_API_ENV_FILE=/etc/rpapi.env rpapi status --check --tasks-only
```

Helpdesk, "why can't jdoe log in?":

```
rpapi user show jdoe
```

Look at the RP state, central suspension, the username and state on each resource, and the project memberships with their `rp_state`.

Find who has an unmapped account that blocks provisioning:

```
rpapi list tasks.unmapped_users --all -o csv
rpapi map user jdoe A-000001P
```

Reconcile a resource's user states from your own system of record, checking before writing:

```
rpapi resource-state sync bridges2-rm.psc.xsede.org states.csv          # dry run, read the counts
rpapi resource-state sync bridges2-rm.psc.xsede.org states.csv --apply
```

Acknowledge a processed notification (use the version you processed):

```
rpapi list notifications.modified_users --limit 5 --fields person_id,notification_version
rpapi ack modified-users A-000001P --version 7 --by rp_person_id
```
