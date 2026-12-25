# Database

ProjectBoard uses PostgreSQL 17. The schema is managed by numbered Alembic migrations in `apps/backend/migrations/versions`; the models in `apps/backend/projectboard` declare the same tables, so most tests can run on SQLite. Tasks are never soft-deleted: they are finished or cancelled, and projects are archived. There are no labels, attachments, inbox items or job tables of their own. Inbox is a task status, and a job is a due row in the table it belongs to.

## Readable activity (PB-1302, migration 0028)
- `context_change.actor`: the OIDC subject of the request that caused the change. Its default reads the transaction-local setting `projectboard.actor`, which `database._record_actor` sets at the start of every session transaction from the request's verified subject. The existing change-log triggers are unchanged. Background work (sync, worker) leaves it NULL ("System"); rows from before 0028 are NULL too.
- `ix_context_change_row (project_id, entity, coalesce(record->>'id', record->>'task_id'), seq)`: activity compares each update with the previous snapshot of the same row.
- `membership.display_name`: readable name from the member's own token claims (`preferred_username`, `name` or `email`), stored by `POST /api/v1/me/profile`. It is never taken from a request body.
- `agent.name`: optional readable name for an agent, set by owners and admins.

## Invitations (PB-1402, migration 0029)
- `workspace_invitation`: `workspace_id` (cascade), `role`, `label`, `token_hash` (SHA-256 hex of the token, unique; the token itself is never stored), `created_by`, `created_at`, `expires_at`, `accepted_by`, `accepted_at`. Accepting locks the row, so a link binds one person only.

## Self review (PB-1403, migration 0030)
- `verification_review.self_review` (boolean, default false): the submitter confirmed or withdrew their own evidence because the workspace had no other human owner or admin at that moment.

## Main entities

| Area | Tables |
| --- | --- |
| Workspaces and access | `workspace`, `membership`, `workspace_invitation`, `agent` (with its project grants) |
| Planning | `project`, `task`, `task_dependency`, `checklist_item`, `task_plan`, `task_comment`, `task_repeat`, `task_work_type`, `milestone`, `task_template`, `recurring_schedule`, `saved_view` |
| Git | `repository`, `project_repository`, `repository_activity`, `webhook_delivery`, `issue_sync`, `task_issue_link` |
| Agents and history | `task_lease`, `agent_event`, `hermes_execution`, `context_change` |
| Verification | `verification_criterion`, `verification_evidence`, `verification_review` |
| Integrations | `ecosystem_integration`, `ecosystem_event`, `ecosystem_sync_run` |
| Notifications | `notification_cursor`, `notification_read` |

## Journal and its size

`context_change` is the journal behind activity, notifications, agent context and the issue sync cursor. Database triggers write it. Two kinds of rows are copies made by the workers: `repository_activity` (commits, pull requests, releases) and `ecosystem_event` (provider events). Their source tables stay complete, so these copies may be removed after a while; see [retention](MAINTENANCE.md#retention). Rows about tasks, comments, plans, checklists and verification are the history of the work and are always kept.

## Repository sync and indexes (PB-2104, migration 0040)

- `repository.last_error`, `last_error_status` and `sync_failures`: the reason of the last failed pass (part and exception or HTTP status, never provider text), the HTTP status and the number of passes in a row that read nothing. A pass without errors clears them.
- Dropped because a longer index covers them: `ix_task_project_status` (by `ix_task_project_status_position`) and `ix_ecosystem_sync_run_integration_id` (by `ix_sync_run_integration_started`).
- Added `ix_notification_read_seq`, so removing journal rows does not scan the read markers.
- The migration deletes no data.

## Issue sync

- `issue_sync` holds one row per syncing project: the repository, the journal cursor, the Gitea `since` checkpoint and the worker lease. It is kept out of the audited `project_repository` journal on purpose.
- `task_issue_link` links a task to an issue. It stores the state, the last agreed snapshot and the last error. `(repository_id, issue_number)` is unique.
- `task_comment` holds task comments and their Gitea outbox state (`pending`, `posting`, `posted`).

## Integrity rules

- UUID primary keys, UTC timestamps and workspace scoping on every resource.
- Stable human task keys (project key plus number) and version counters for optimistic concurrency.
- Unique constraints on provider repository IDs, webhook delivery IDs, external event fingerprints and import source IDs.
- Parent and dependency graphs reject cycles.
- At most one active lease per task, with expiry and a fencing token.
- Migrations are tested against both an empty database and an upgraded one. Some migrations refuse to downgrade when data would lose its access restrictions; use a backup for rollback.
