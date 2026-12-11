# Database

ProjectBoard uses PostgreSQL. The schema is managed by numbered Alembic migrations in `apps/backend/migrations/versions`.

## Main entities

| Area | Tables |
| --- | --- |
| Workspaces and access | `workspace`, `membership`, `agent`, agent project grants |
| Planning | `project`, `task`, `task_dependency`, `checklist_item`, `task_plan`, `milestone`, `task_template`, recurring schedules, `saved_view` |
| Git | `repository`, `project_repository`, `repository_activity`, `webhook_delivery` |
| Agents | `task_lease`, `agent_event`, `context_change` |
| Verification | `verification_criterion` and its revisions, `verification_evidence`, `verification_review` |
| Integrations | `ecosystem_integration`, `ecosystem_event`, `ecosystem_sync_run` |
| Notifications | `notification_cursor`, `notification_read` |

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
