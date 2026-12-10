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

`user show` reads its argument as a person_id (all digits), an email (has `@`), then a central username, a resource username, an rp_person_id. More than one match exits 1 and lists the candidates. Pass `--by` when you know which it is.

## Write

Every write is one of `set`, `map`, `username`, `ack`, `resource-state`. Each reads the record first, prints the change on stderr, and sends the revision and a fresh idempotency key.

```
rpapi set account 4021 inactive --reason "allocation ended" --dry-run
rpapi set membership 9001 provisioned --username jdoe --rp-person-id A-000001P --dry-run
rpapi set action 77 provisioned --dry-run
rpapi set user 1001 blocked --reason "security hold" --dry-run
rpapi map user 1001 A-000001P
rpapi map project 2 ABC240001P
rpapi username add 1001 bridges2-rm.psc.xsede.org jdoe
rpapi username rm 3077
rpapi ack modified-users 1001 --version 7
rpapi ack merged-users 3
rpapi resource-state set 1001 bridges2-rm.psc.xsede.org enabled --comment "reinstated" --dry-run
rpapi resource-state set --username jdoe bridges2-rm.psc.xsede.org disabled --dry-run
```

Drop `--dry-run` to write. `set account ID declined` and `username rm` ask for confirmation. Without a terminal and without `--yes` they exit 2 and write nothing.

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
