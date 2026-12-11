# API

The REST API is served under `/api/v1` and requires an OIDC bearer token, except for the health endpoints and signed webhook and event receivers. The API service also serves its OpenAPI schema at `/openapi.json`; the web proxy only forwards `/api/`.

## Conventions

- `409` for conflicts (stale versions, lease conflicts, changed board state), `403` for insufficient rights, `422` for validation errors.
- Health: `/health/live` and `/health/ready`. Metrics: `/metrics` (keep it on the private network).
- Writes from agents that hold a lease must include the current fencing token.

## Main resources

| Area | Endpoints |
| --- | --- |
| Identity | `GET /me`, `GET /workspaces`, `GET /search?q=` (projects and tasks within the caller's grants) |
| Projects | `GET/POST /workspaces/{wid}/projects`, `PUT /projects/{pid}`, `GET /workspaces/{wid}/summary`, `GET /workspaces/{wid}/portfolio`, `GET /workspaces/{wid}/search` |
| Tasks | `GET/POST /projects/{pid}/tasks`, `PUT /projects/{pid}/tasks/{tid}`, checklist, relations, plan and board placement endpoints |
| Planning | milestones, templates, recurring schedules, saved views, `GET /projects/{pid}/roadmap`, `GET /workspaces/{wid}/planning` |
| Repositories | `GET /workspaces/{wid}/repositories`, `POST /workspaces/{wid}/repositories/sync`, project links and repository activity |
| Webhooks | `POST /api/v1/webhooks/gitea` |
| Issue sync | `GET/PUT/DELETE /projects/{pid}/issue-sync`, `GET/POST /projects/{pid}/tasks/{tid}/comments` |
| Agents | `GET/PUT /workspaces/{wid}/agents`, agent context, ready tasks, work packs, leases and agent status |
| Verification | criteria, evidence, reviews, attestation, `GET /projects/{pid}/verification-report`, `GET /projects/{pid}/release-readiness` |
| Integrations | integration settings, sync, sync history, health, events, replay and proposal acceptance |
| Notifications | `GET /projects/{pid}/notifications` and read markers |

## Project task transfer

- `POST /api/v1/projects/{id}/imports/preview` accepts a JSON body with `format` and `document`. Formats are `markdown` (checkbox list), `roadmap` (the repository's version 1 planning JSON) and `snapshot` (version 1 task snapshot). The preview returns new tasks and duplicate counts.
- `POST /api/v1/projects/{id}/imports` accepts the same body, validates the referenced tasks and applies the batch in one transaction. Repeating a source ID in a project skips that entry. Markdown entries use a fingerprint of the normalized title. Existing tasks are preserved.
- `GET /api/v1/projects/{id}/snapshot` exports task content, priorities, parent and prerequisite links, checklist and current acceptance criteria. The snapshot can seed another project. Imports create backlog tasks and record source IDs separately from ProjectBoard task numbers. Lifecycle status, provider data, private configuration, audit and evidence history are outside the transfer format.

Each batch accepts up to 500 tasks and a document of at most one million characters. Only human members with write access can import. Readers with project access can export. Snapshot and import reject invalid graphs and unauthorized access.


## Inbox and recurring planning

Create an inbox task with `POST /api/v1/projects/{id}/tasks/inbox` using the regular task creation body. The task is created in the inbox in one operation. Agents with a **claim** grant for the project may use this endpoint; other task creation stays limited to people.

## Search and comments

`GET /api/v1/search?q=<text>&limit=20` matches project names and keys, task titles and task keys such as `PB-0042` across every workspace and project the caller may read. Delegated and scoped agents only see their granted projects. Results include `type`, `id`, `project_id`, `key`, `title` and `status`.

`POST /api/v1/projects/{id}/tasks/{tid}/comments` with `{"body": "..."}` (up to 10,000 characters) adds a comment. People with write access can always comment. Agents need a claim grant and the task lease in `X-Task-Lease`. With issue sync enabled, the comment is also posted on the linked Gitea issue. `GET` lists comments oldest first, with `author_kind` (`member`, `agent` or `gitea`) and, for Gitea comments, the Gitea login as `author_name`.

## Issue sync

`PUT /api/v1/projects/{id}/issue-sync` with `{"repository_id": "<uuid>"}` enables two-way task and issue sync with a linked Gitea repository on the configured instance. Only human owners and administrators may enable it. The response contains `409` when the repository already syncs for another project and `422` for a repository outside the configured Gitea instance. `GET` returns `enabled`, `repository`, `synced_at`, `last_error`, link counts by state and up to 20 failing tasks. `DELETE` disables sync and keeps existing links, so enabling it again does not create duplicates. See [Integrations](INTEGRATIONS.md).

Use `GET` and `POST /api/v1/projects/{id}/recurring` to list and schedule templates from the same workspace. Send `template_id`, `interval_days` (1 to 365) and `next_due` as a UTC date. Only one schedule may use a given template per project. `DELETE /api/v1/projects/{id}/recurring/{schedule_id}` removes future runs. Remove any schedules before deleting their template.

The worker creates tasks and advances the next date atomically. After downtime it creates one batch and moves to the next date on the original schedule. Paused and archived projects are skipped.


`GET /api/v1/projects/{id}/dependencies?offset=0` lists up to 100 tasks with a parent, prerequisite or explicit blocker. The parent and prerequisite links include task keys and titles within the same project.

`PUT /api/v1/projects/{pid}/tasks/{tid}/board-placement` accepts `from_status`, `status` and an optional `before_task_id`. The anchor must be in the destination status of the same project. Omit it to append to that project’s tasks in the destination status. The server applies the status and order in one transaction and returns `status` and the ordered `task_ids`. A changed source status or unavailable anchor returns 409. Workspace write permission, task leases and completion rules apply.


### Complete project archive

`GET /api/v1/projects/{id}/export` downloads one versioned JSON archive for a human workspace owner or administrator. It contains the project, all tasks and plans, checklists, dependency links, milestones, recurring schedules and their referenced templates, criteria and revisions, evidence and reviews, linked repositories and their known activity, webhook delivery metadata, agent activity, lease expiry metadata, integration records and sync history, and the project activity index. PostgreSQL exports use a consistent read-only snapshot. There is no 500-task limit on this archive.

The archive excludes lease fencing tokens, connector credentials, workspace membership, saved views, notification state and raw event journal bodies. It carries project data and may contain private content. Treat the download as private. Continue to use the task snapshot format for task imports and PostgreSQL backups for restoring a complete deployment.
