# `rpapi` command line

For a person or an agent doing one thing: look up, report, answer one item, or sync user states from a file. The package README has the full manual. `rpapi COMMAND --help` is the authority on flags.

## Conventions

- Global options go before or after the subcommand: `--env-file PATH`, `-o table|json|jsonl|csv`, `--fields a,b.c`, `--timeout SECONDS`.
- stdout carries only data. Hints, previews and write summaries go to stderr. Parse `-o json` or `-o jsonl`, never the table.
- Without `--all` a list returns one page (`--limit`, default 100).
- Dates take `2027-01-31`, `today`, `+30d` or `-7d`. A leading minus needs the equals form: `--end-before=-7d`.

## Read

```
rpapi whoami
rpapi status
rpapi status --check --tasks-only
rpapi list
rpapi list users --help
rpapi list tasks.unmapped_users --all -o json
rpapi list notifications.modified_users --limit 5 --fields person_id,notification_version
rpapi get users 2 --resource-user-accounts --resource-user-states -o json
rpapi list users.maps 42
rpapi user show jdoe
rpapi user show A-000001P --by rp_person_id
rpapi project show ABC240001 -o json
```

`rpapi list` with no name prints the catalog: every collection, its path parameters, and whether it has `list` and `get`. Start there when you do not know a collection's name.

`user show` reads its argument as a person_id (all digits), an email (has `@`), otherwise it searches the central username, the resource username and the rp_person_id together. Exactly one person must match. More than one exits 1 and lists the candidates, no match exits 1. Pass `--by` when you know which reading it is.

## Write

Every write is one of `set`, `map`, `username`, `ack`, `resource-state`. Each reads the record first, prints the change on stderr, and sends the revision and a fresh idempotency key.

Wherever a write asks for an ACCESS numeric id, give a local identifier instead: an rp_person_id, resource username, central username, email, rp_project_id or grant number. All digits is still the id and sends no lookup. Otherwise every reading is searched and exactly one record must match. Two matches (one name that is a central username and a resource username of different people) exit 1 and write nothing, and so does no match. A resolved name prints `WHO: user ID (name) by READING` on stderr before the write line. `--by` forces one reading, and `--dry-run` still does the lookups.

```
rpapi set account 4021 inactive --reason "allocation ended" --dry-run
rpapi set account ABC240001 bridges2-rm.psc.xsede.org inactive --dry-run
rpapi set membership 9001 provisioned --username jdoe --rp-person-id A-000001P --dry-run
rpapi set membership jdoe ABC240001 bridges2-rm.psc.xsede.org provisioned --dry-run
rpapi set action 77 provisioned --dry-run
rpapi set user jdoe blocked --reason "security hold" --dry-run
rpapi map user jdoe A-000001P
rpapi map project ABC240001 ABC240001P
rpapi username add jdoe bridges2-rm.psc.xsede.org jdoe
rpapi username rm A-000001P bridges2-rm.psc.xsede.org jdoe --by rp_person_id
rpapi username rm 3077
rpapi ack modified-users A-000001P --version 7 --by rp_person_id
rpapi ack modified-projects ABC240001 --version 3
rpapi ack merged-users 3
rpapi resource-state set jdoe bridges2-rm.psc.xsede.org enabled --comment "reinstated" --dry-run
rpapi resource-state set 12345 bridges2-rm.psc.xsede.org disabled --by resource_username --dry-run
```

Only `set action`, `ack merged-users` and `ack suspended-users` take a bare numeric id with no local form, because no local identifier names an action, a merged user record or a suspension. `resource-state set` has no `--username` or `--rp-person-id` option. Use `--by`.

Drop `--dry-run` to write. `set account ... declined` and `username rm` ask for confirmation. Without a terminal and without `--yes` they exit 2 and write nothing.

## Sync a resource's user states from a CSV

```
rpapi resource-state sync bridges2-rm.psc.xsede.org states.csv
rpapi resource-state sync bridges2-rm.psc.xsede.org states.csv --apply
rpapi resource-state sync bridges2-rm.psc.xsede.org enabled-users.csv --missing disable --missing-comment "not in site list"
```

The CSV has a header. Each row fills exactly one of `resource_username`, `person_id`, `rp_person_id`, plus `resource_user_state` and an optional `comment`.

- It is a dry run unless `--apply`. Read the counts and the stderr lines before you apply.
- Item errors print as `line N: code field: message`. `--apply` still writes the rows without errors and exits 1.
- Rows that name the same person are merged: `enabled` wins, then `blocked`, `suspended`, `disabled`.
- `--missing` needs the whole list in one request. It is refused when the file needs more than one request. One request holds up to 20,000 rows and 20,480,000 bytes.

## Reports

```
rpapi list project_accounts --rp-state active --end-after=today --end-before=+30d --all -o csv
rpapi list allocations --central-state active --is-current --end-after=today --end-before=+30d --all -o csv
rpapi list project_users --project-id 2 --all -o csv
rpapi list users --rp-state blocked --all -o csv
```

The README's recipe sections have more, for allocations admins and system administrators.
