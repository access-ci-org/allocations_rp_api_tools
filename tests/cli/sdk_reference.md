# API reference

Generated from `spec/openapi.json` by `scripts/generate.py`: do not edit.

Every route maps to one method. Path parameters are positional; everything else is keyword-only.
`rp` is a `Client` or an `AsyncClient` (await the calls on the async client; iterate with `async for`).
Collections also have `iter`, and work queues also have `drain`.

| HTTP route | SDK method | Needs |
| --- | --- | --- |
| `GET /v1/action_resources/{action_resource_id}` | `rp.action_resources.get(action_resource_id)` |  |
| `PATCH /v1/action_resources/{action_resource_id}` | `rp.action_resources.update(action_resource_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/actions` | `rp.actions.list()` / `iter` |  |
| `GET /v1/actions/{action_id}` | `rp.actions.get(action_id)` |  |
| `GET /v1/allocations` | `rp.allocations.list()` / `iter` |  |
| `GET /v1/allocations/{allocation_id}` | `rp.allocations.get(allocation_id)` |  |
| `GET /v1/academic_degree_types` | `rp.lookups.academic_degree_types.list()` / `iter` |  |
| `GET /v1/action_types` | `rp.lookups.action_types.list()` / `iter` |  |
| `GET /v1/countries` | `rp.lookups.countries.list()` / `iter` |  |
| `GET /v1/fields_of_science` | `rp.lookups.fields_of_science.list()` / `iter` |  |
| `GET /v1/grant_types` | `rp.lookups.grant_types.list()` / `iter` |  |
| `GET /v1/ineligible_domains` | `rp.lookups.ineligible_domains.list()` / `iter` |  |
| `GET /v1/merged_organizations` | `rp.lookups.merged_organizations.list()` / `iter` |  |
| `GET /v1/academic_status_codes` | `rp.lookups.academic_status_codes.list()` / `iter` |  |
| `GET /v1/organizations` | `rp.lookups.organizations.list()` / `iter` |  |
| `GET /v1/organization_types` | `rp.lookups.organization_types.list()` / `iter` |  |
| `GET /v1/request_types` | `rp.lookups.request_types.list()` / `iter` |  |
| `GET /v1/resource_user_state_types` | `rp.lookups.resource_user_state_types.list()` / `iter` |  |
| `GET /v1/rp_account_state_types` | `rp.lookups.rp_account_state_types.list()` / `iter` |  |
| `GET /v1/rp_action_state_types` | `rp.lookups.rp_action_state_types.list()` / `iter` |  |
| `GET /v1/rp_user_state_types` | `rp.lookups.rp_user_state_types.list()` / `iter` |  |
| `GET /v1/states` | `rp.lookups.states.list()` / `iter` |  |
| `GET /v1/user_role_types` | `rp.lookups.user_role_types.list()` / `iter` |  |
| `GET /v1/projects/{project_id}/map` | `rp.projects.map.get(project_id)` |  |
| `POST /v1/projects/{project_id}/map` | `rp.projects.map.create(project_id)` | `idempotency_key` optional |
| `PATCH /v1/projects/{project_id}/map` | `rp.projects.map.update(project_id)` | `expected_revision`, `idempotency_key` optional |
| `DELETE /v1/projects/{project_id}/map` | `rp.projects.map.delete(project_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/projects/{project_id}` | `rp.projects.get(project_id)` |  |
| `GET /v1/projects` | `rp.projects.list()` / `iter` |  |
| `GET /v1/projects/{project_id}/actions` | `rp.projects.actions.list(project_id)` / `iter` |  |
| `GET /v1/projects/{project_id}/allocations` | `rp.projects.allocations.list(project_id)` / `iter` |  |
| `GET /v1/projects/{project_id}/publications` | `rp.projects.publications.list(project_id)` / `iter` |  |
| `GET /v1/project_accounts` | `rp.project_accounts.list()` / `iter` |  |
| `GET /v1/project_accounts/{project_account_id}` | `rp.project_accounts.get(project_account_id)` |  |
| `PATCH /v1/project_accounts/{project_account_id}` | `rp.project_accounts.update(project_account_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/project_account_users/{project_account_user_id}` | `rp.project_account_users.get(project_account_user_id)` |  |
| `PATCH /v1/project_account_users/{project_account_user_id}` | `rp.project_account_users.update(project_account_user_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/project_account_users` | `rp.project_account_users.list()` / `iter` |  |
| `GET /v1/project_users` | `rp.project_users.list()` / `iter` |  |
| `GET /v1/publications` | `rp.publications.list()` / `iter` |  |
| `GET /v1/publications/{publication_id}` | `rp.publications.get(publication_id)` |  |
| `GET /v1/resource_user_accounts/{resource_user_id}` | `rp.resource_user_accounts.get(resource_user_id)` |  |
| `PATCH /v1/resource_user_accounts/{resource_user_id}` | `rp.resource_user_accounts.update(resource_user_id)` | `expected_revision`, `idempotency_key` optional |
| `DELETE /v1/resource_user_accounts/{resource_user_id}` | `rp.resource_user_accounts.delete(resource_user_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/resource_user_accounts` | `rp.resource_user_accounts.list()` / `iter` |  |
| `POST /v1/resource_user_accounts` | `rp.resource_user_accounts.create()` | `idempotency_key` optional |
| `GET /v1/resource_user_states/{resource_user_state_id}` | `rp.resource_user_states.get(resource_user_state_id)` |  |
| `DELETE /v1/resource_user_states/{resource_user_state_id}` | `rp.resource_user_states.delete(resource_user_state_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/resource_user_states` | `rp.resource_user_states.list()` / `iter` |  |
| `PUT /v1/resource_user_states` | `rp.resource_user_states.set()` | `expected_revision` (replacing), `idempotency_key` optional |
| `POST /v1/resource_user_states/sync` | `rp.resource_user_states.sync()` | `idempotency_key` optional |
| `GET /v1/resource_user_summary` | `rp.resource_user_summary.list()` / `iter` |  |
| `GET /v1/tasks/todo` | `rp.tasks.todo()` |  |
| `GET /v1/tasks/unmapped_projects` | `rp.tasks.unmapped_projects.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/new_allocations` | `rp.tasks.new_allocations.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/new_actions` | `rp.tasks.new_actions.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/deactivate_project_accounts` | `rp.tasks.deactivate_project_accounts.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/reactivate_project_accounts` | `rp.tasks.reactivate_project_accounts.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/unmapped_users` | `rp.tasks.unmapped_users.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/add_project_account_users` | `rp.tasks.add_project_account_users.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/remove_project_account_users` | `rp.tasks.remove_project_account_users.list()` / `iter` / `drain` |  |
| `GET /v1/tasks/exceptions` | `rp.tasks.exceptions.list()` / `iter` / `drain` |  |
| `GET /v1/notifications/summary` | `rp.notifications.summary()` |  |
| `GET /v1/notifications/modified_users` | `rp.notifications.modified_users.list()` / `iter` / `drain` |  |
| `POST /v1/notifications/modified_users/{person_id}` | `rp.notifications.modified_users.acknowledge(person_id)` |  |
| `GET /v1/notifications/modified_projects` | `rp.notifications.modified_projects.list()` / `iter` / `drain` |  |
| `POST /v1/notifications/modified_projects/{project_id}` | `rp.notifications.modified_projects.acknowledge(project_id)` |  |
| `GET /v1/notifications/merged_users` | `rp.notifications.merged_users.list()` / `iter` / `drain` |  |
| `POST /v1/notifications/merged_users/{merged_user_id}` | `rp.notifications.merged_users.acknowledge(merged_user_id)` |  |
| `GET /v1/notifications/suspended_users` | `rp.notifications.suspended_users.list()` / `iter` / `drain` |  |
| `POST /v1/notifications/suspended_users/{suspension_id}` | `rp.notifications.suspended_users.acknowledge(suspension_id)` |  |
| `GET /v1/users/{person_id}/map/{people_map_id}` | `rp.users.maps.get(person_id, people_map_id)` |  |
| `PATCH /v1/users/{person_id}/map/{people_map_id}` | `rp.users.maps.update(person_id, people_map_id)` | `expected_revision`, `idempotency_key` optional |
| `DELETE /v1/users/{person_id}/map/{people_map_id}` | `rp.users.maps.delete(person_id, people_map_id)` | `expected_revision`, `idempotency_key` optional |
| `GET /v1/users/{person_id}/maps` | `rp.users.maps.list(person_id)` / `iter` |  |
| `GET /v1/users` | `rp.users.list()` / `iter` |  |
| `GET /v1/users/{person_id}` | `rp.users.get(person_id)` |  |
| `PATCH /v1/users/{person_id}` | `rp.users.update(person_id)` | `expected_revision`, `idempotency_key` optional |
| `POST /v1/users/{person_id}/map` | `rp.users.maps.create(person_id)` | `idempotency_key` optional |
| `GET /v1/resources` | `rp.resources.list()` / `iter` |  |
| `GET /v1/resources/{resource_id}` | `rp.resources.get(resource_id)` |  |
| `GET /v1/me` | `rp.me()` |  |
| `GET /v1/users/{person_id}/write-actions` | `rp.users.write_actions(person_id)` |  |
| `GET /v1/users/{person_id}/map/{people_map_id}/write-actions` | `rp.users.maps.write_actions(person_id, people_map_id)` |  |
| `GET /v1/projects/{project_id}/map/write-actions` | `rp.projects.map.write_actions(project_id)` |  |
| `GET /v1/resource_user_accounts/{resource_user_id}/write-actions` | `rp.resource_user_accounts.write_actions(resource_user_id)` |  |
| `GET /v1/resource_user_states/{resource_user_state_id}/write-actions` | `rp.resource_user_states.write_actions(resource_user_state_id)` |  |
| `GET /v1/project_accounts/{project_account_id}/write-actions` | `rp.project_accounts.write_actions(project_account_id)` |  |
| `GET /v1/project_account_users/{project_account_user_id}/write-actions` | `rp.project_account_users.write_actions(project_account_user_id)` |  |
| `GET /v1/action_resources/{action_resource_id}/write-actions` | `rp.action_resources.write_actions(action_resource_id)` |  |
| `GET /v1/project_accounts/{project_account_id}/decline-preview` | `rp.project_accounts.decline_preview(project_account_id)` |  |
| `GET /v1/sandbox/scenarios` | `rp.sandbox.scenarios.list()` / `iter` | sandbox deployments only |
| `GET /v1/sandbox/scenarios/{name}` | `rp.sandbox.scenarios.get(name)` | sandbox deployments only |
| `GET /v1/sandbox/events` | `rp.sandbox.events.list()` / `iter` | sandbox deployments only |
| `POST /v1/sandbox/runs` | `rp.sandbox.runs.create()` | sandbox deployments only |
| `GET /v1/sandbox/runs` | `rp.sandbox.runs.list()` / `iter` | sandbox deployments only |
| `DELETE /v1/sandbox/runs` | `rp.sandbox.runs.delete_all()` | sandbox deployments only |
| `GET /v1/sandbox/runs/{run_id}` | `rp.sandbox.runs.get(run_id)` | sandbox deployments only |
| `DELETE /v1/sandbox/runs/{run_id}` | `rp.sandbox.runs.delete(run_id)` | sandbox deployments only |
| `POST /v1/sandbox/runs/{run_id}/advance` | `rp.sandbox.runs.advance(run_id)` | sandbox deployments only |
| `POST /v1/sandbox/runs/{run_id}/events` | `rp.sandbox.runs.add_event(run_id)` | sandbox deployments only |
| `GET /v1/sandbox/personas` | `rp.sandbox.personas.list()` / `iter` | sandbox deployments only |
| `PUT /v1/sandbox/personas/{name}` | `rp.sandbox.personas.save(name)` | sandbox deployments only |
| `DELETE /v1/sandbox/personas/{name}` | `rp.sandbox.personas.delete(name)` | sandbox deployments only |
