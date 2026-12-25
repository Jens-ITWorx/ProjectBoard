# API

The REST API lives under `/api/v1` and needs a bearer token. The running API publishes its exact schema; `apps/web/openapi.json` is the same document and CI fails when they differ. It describes every successful JSON answer; a field that is only sent in some cases is optional there. The sections below explain behaviour that a schema does not show. Lists use `limit` and `offset` or a sequence number, and every response has an `X-Request-ID`.

## Verification review (PB-1301)
- `GET /api/v1/projects/{pid}/review-queue`: evidence on active criteria of open tasks (not done or cancelled) without any review, oldest first, at most 200. Each item has the task key and title, criterion, kind, reference, `provider_verified`, submitter, time and `can_review`. `can_review` is true only for a human owner or admin who did not submit the evidence, the same rule the review endpoint enforces. Readable by every project member.
- `GET /api/v1/projects/{pid}/repositories/{rid}/commits?q=&limit=30`: commits that repository sync stored for a repository linked to the project (`sha` and first message line). `q` matches the start of the SHA or anywhere in the message, case-insensitively. Sync stores no commit dates, so the list is sorted by message, not by recency. 404 when the repository is not linked to the project.

## Readable activity (PB-1302)
- `GET /api/v1/projects/{pid}/activity` (also `?task=` for one task's history) now returns per entry: `actor` (`subject`, readable `name`, `kind` member, agent or unknown; null for system work), `task` (`id`, `key`, `title`, `exists`; deleted tasks keep key and title from the snapshot), `label` (checklist item, criterion, evidence reference, milestone, repository...), `detail` (review decision, agent action, evidence kind), `changes` (changed fields; short fields carry `from` and `to`, assignees resolved to names) and `quiet` (only bookkeeping such as the task counter changed). Names and tasks are resolved in a few batched queries per page.
- `POST /api/v1/me/profile`: stores the caller's readable name from their verified token claims on their memberships; the app calls it once per session. Body ignored.
- `PUT /api/v1/workspaces/{wid}/agents` accepts an optional `name` (omitted keeps it, empty clears it); the list returns `name`.
- `GET /api/v1/projects/{pid}/agent-events` adds `agent` (`subject`, `name`) and `task` (`id`, `key`, `title`).
- `GET /api/v1/projects/{pid}/integration-events` adds `accepted_task` (`id`, `key`, `title`) for proposals turned into tasks.

## Member names (PB-1401)
- `GET /api/v1/workspaces/{wid}/planning-members` returns per member `subject`, `role`, `display_name` (from the member's own token, may be null), `name` (display name, else the registered agent's name, else the subject) and `kind` (`member` or `agent`). People come first, then agents, each sorted by name.
- `GET /api/v1/projects/{pid}/task-table?sort=assignee` sorts by the assignee's display name (subject when no name is known), not by subject.

## Members and invitations (PB-1402)
Owners and admins (humans, not agents) manage members. Only an owner grants the owner role or changes or removes an owner; a workspace always keeps at least one owner (`409 A workspace needs at least one owner`). Anyone may leave (delete their own membership), except the last owner.
- `POST /api/v1/workspaces/{wid}/members` `{subject, role}`: add a known OIDC subject (201; 409 when already a member).
- `PUT /api/v1/workspaces/{wid}/members/{subject}` `{role}` and `DELETE …/members/{subject}` (204). The subject may contain slashes; URL-encode it.
- `POST /api/v1/workspaces/{wid}/invitations` `{role, label, days=1..30 (default 7)}`: returns the invitation with a `token`, shown only here. `GET …/invitations` lists unused ones (with `expired`); `DELETE …/invitations/{id}` revokes.
- `POST /api/v1/invitations/preview` `{token}`: workspace name, role, label, expiry and whether the caller is already a member. `POST /api/v1/invitations/accept` `{token}`: makes the signed-in caller a member (an existing member keeps their role) and uses the link up. Unknown, used, revoked and expired tokens all answer `404 This invitation is no longer valid`.

## Review rules (PB-1403)
- `GET /api/v1/projects/{pid}/tasks/{tid}/verification` adds `viewer`: `subject`, `role`, `can_submit`, `can_review` and `can_manage` (human owner or admin), `solo` (the caller is the workspace's only possible reviewer) and `reviewers` (the other human owners and admins). Evidence carries `self_reviewed`; reviews carry `self_review`.
- `POST …/evidence/{eid}/reviews`: `note` is optional to approve and required to reject (422). Reviewing your own evidence is refused (`403 Independent review required`) unless you are the only possible reviewer; then it needs a note (`422 Explain how you checked your own evidence`) and is stored with `self_review = true`. The same applies to `…/revoke`.
- `GET …/review-queue`: `can_review` also covers the solo case.

## Task with plan in one request (PB-1404)
- `POST /api/v1/projects/{pid}/tasks` also accepts `assignee` (a workspace member's subject) and `due_date`; the task and its plan are created in one transaction. An assignee who is not a member gives `422 Assignee is not a member of this workspace` and creates nothing.

## Search by task key (PB-1406)
- `GET /api/v1/workspaces/{wid}/search?q=&project=`: a key (`WEB-0003`, `web-3`, `web3`, case-insensitive) returns that task first with `exact: true`; with `project`, a bare number (`3`, `#3`, `0003`) does the same inside that project. `q` may now be one character (only a number in a project matches); the exact task is not repeated among the title matches.

## Activity and unread (PB-1407)
- `GET /projects/{pid}/notifications`: `unread` counts readable items made by someone else (your own changes never count; quiet bookkeeping rows are left out; quick edits of one task by one person within 10 minutes count once), scanning the newest 500 unread changes; `more: true` when there may be more. `events[].seqs` lists the merged changes.
- `GET /projects/{pid}/activity`: entries are merged the same way (`seqs`, merged `changes` with the oldest `from` and newest `to`), quiet rows are no longer returned, and each entry has `unread`.
- `POST /projects/{pid}/notifications/read-items` `{seqs: [..]}` (1–500) marks every change behind one entry read.
- `GET /workspaces/{wid}/dashboard`: `activity` items are now the same readable entries (actor, task, label, changes, seqs) plus `project_id` and `project`.

## Planning per project (PB-1408)
- `GET /workspaces/{wid}/planning?mode=all&project={pid}` returns only that project's tasks (still paged by 100 with `has_more`).

## Project features (PB-1410)
- `GET /projects/{pid}/features` → `{repositories, agents, integrations}`: linked repositories, agents in the workspace and enabled integrations. The menu uses it to decide which optional areas are top items.

## Inbox and Focus (PB-1411)
- `POST /projects/{pid}/tasks` accepts `status` `inbox` or `backlog` (default `backlog`). When `assignee` is left out and the workspace has exactly one member, the task is assigned to that member; an explicit `"assignee": null` keeps it unassigned.
- Focus (`planning?mode=focus` and the dashboard) is open work assigned to you that is in progress, due today or earlier, critical, or ready with high priority. Planning lists are ordered by deadline, project name and task number.
- `GET /workspaces/{wid}/unowned-critical` → `{count}` of open critical tasks without an owner.
- Dashboard tasks carry `also`: the other panels (focus, blocked, overdue, review) the task is in.

## Task table: open work by default (PB-1413)
- `GET /projects/{pid}/task-table?open=true` leaves out done and cancelled tasks (an explicit `status` wins). The response adds `closed`: done plus cancelled tasks in the project, regardless of filters.

## Project key optional (PB-1414)
- `POST /workspaces/{wid}/projects` needs only `name`. Without `key` the server picks one: initials of up to four words, or the first three letters of one word, padded to two characters, with a number added when taken ("Website vernieuwen" → `WV`, then `WV2`). A key that is taken returns 409 naming the key. Keys cannot be changed later.

## Task comments (PB-1415)
- `GET /projects/{pid}/tasks/{tid}/comments` (read access) → oldest first: `{id, author: {subject, name, kind}, body, created_at, own}`.
- `POST /projects/{pid}/tasks/{tid}/comments` `{body}` (1–10 000 characters, Markdown; write access, humans only) → 201 with the comment.
- `DELETE /projects/{pid}/tasks/{tid}/comments/{cid}` → 204; only the author (403 otherwise).
- Table `task_comment` (created by 0026 for the Gitea issue sync; 0031 adds `author` and the change-log trigger) has a change-log trigger, so comments appear in activity (`entity: task_comment`, label = start of the text) and as unread notifications for the other members.

## Clutter review (PB-1419, PB-1423)
- `GET /projects/{pid}/activity`, the notifications and the dashboard's `activity`: a merged entry for a task's creation (`entity` task, `operation` insert) now has empty `changes`. What was set right after the creation (plan, first status) is its starting state, not a change. Later edits still list their changes.
- Dashboard tasks still carry `also`. The overview no longer shows it: it builds one "Vandaag" list in which each task appears once, under its most urgent panel (overdue, blocked, review, focus).

## Board and project cards (PB-1702, PB-1703)
- `GET /workspaces/{wid}/planning?compact=true` rows also have `checklist_done`, `checklist_total` and `comments` (numbers, 0 when there are none).
- `planning?project={pid}` also returns the tasks of an archived project. Without `project`, archived projects stay out.
- `GET /workspaces/{wid}/portfolio` rows have `flow`: the number of tasks per status, all seven statuses included.

## Observatorium (PB-1503)

- `GET /workspaces/{wid}/dashboard` now has `flow`: the number of tasks per status (all seven, zero included) in projects that are not archived. `flow` minus `done` and `cancelled` equals `counts.open`.
- Tasks in `review` carry `chain`: `{criteria, evidenced, approved}`. These are the task's active acceptance criteria, how many of them have evidence, and how many are approved. Other lists send `chain: null`.

The REST API is served under `/api/v1` and requires an OIDC bearer token, except for the health endpoints and signed webhook and event receivers. The API service also serves its OpenAPI schema at `/openapi.json`; the web proxy only forwards `/api/`.

## Conventions

- `409` for conflicts (stale versions, lease conflicts, changed board state), `403` for insufficient rights, `422` for validation errors.
- Health: `/health/live` and `/health/ready`. Metrics: `/metrics` (keep it on the private network).
- Writes from agents that hold a lease must include the current fencing token.
- `403` also answers an agent that sets another status than `in_progress` or `verification`, changes other task fields than title, description, priority and status, writes relations, or rewords or deletes a checklist item ([what agents may not do](SECURITY.md#what-agents-may-not-do)).
- `429` with `Retry-After: 60` when a limit per minute is reached: `PROJECTBOARD_RATE_LIMIT` (default 300) per token, the same for requests without one, and five times that per visitor address. Signed webhooks and integration events have their own budget per address. Limits are counted per API process. `429` without `Retry-After` on a new Inbox task means that the agent reached `PROJECTBOARD_AGENT_DAILY_TASKS` (default 50) in 24 hours.

## Main resources

| Area | Endpoints |
| --- | --- |
| Identity | `GET /me`, `GET /workspaces`, `GET /search?q=` (projects and tasks within the caller's grants) |
| Projects | `GET/POST /workspaces/{wid}/projects`, `PUT /projects/{pid}`, `GET /workspaces/{wid}/summary`, `GET /workspaces/{wid}/portfolio`, `GET /workspaces/{wid}/search` |
| Tasks | `GET/POST /projects/{pid}/tasks`, `PUT /projects/{pid}/tasks/{tid}`, checklist, relations, plan and board placement endpoints |
| Planning | milestones, templates, recurring schedules, saved views, `GET /projects/{pid}/roadmap`, `GET /workspaces/{wid}/planning` |
| Repositories | `GET /workspaces/{wid}/repositories` (with the last sync, the last error and the next attempt), `POST /workspaces/{wid}/repositories/sync`, project links (a human owner or admin) and repository activity |
| Webhooks | `POST /api/v1/webhooks/gitea` |
| Issue sync | `GET/PUT/DELETE /projects/{pid}/issue-sync`, `GET/POST /projects/{pid}/tasks/{tid}/comments` |
| Agents | `GET/PUT /workspaces/{wid}/agents`, `DELETE /workspaces/{wid}/agents/{agent_id}`, agent context, ready tasks, work packs, leases, `DELETE /projects/{pid}/tasks/{tid}/lease` and agent status |
| Verification | criteria, evidence, reviews, attestation, `GET /projects/{pid}/verification-report`, `GET /projects/{pid}/release-readiness` |
| Integrations | integration settings, sync, sync history, health, events, replay and proposal acceptance |
| Notifications | `GET /projects/{pid}/notifications` and read markers |

## Managing agents

Both routes are for a human owner or admin and answer `204`.

- `DELETE /api/v1/projects/{pid}/tasks/{tid}/lease` takes a task back from the agent working on it, so a person can edit it right away. The agent's next write is refused. A task without a lease also gives `204`.
- `DELETE /api/v1/workspaces/{wid}/agents/{agent_id}` undoes a registration made by mistake. An agent that has already worked on tasks stays in the audit trail and gives `409`; set its permission to `disabled` instead.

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

## PB-1904 — Work planning and imported completion

The dashboard counts imported tasks in done with active, required, unapproved criteria separately in historical_done. The done metric remains the recorded status. The matching task detail, table and planning cards expose the same distinction. No import, evidence, approval or checklist data is rewritten. Planning returns the blocker reason and unfinished prerequisite IDs and numbers for blocked work.

GET /api/v1/workspaces/{wid}/throughput uses the same workspace boundary as the dashboard. It reports four local calendar weeks including the current partial week. Each transition to done contributes once. Initial snapshots, initial imports in done and edits that keep the same status do not count. Mean elapsed hours start at the observed insert. Missing start times are omitted and a week without samples returns null for the mean.

POST /api/v1/projects/{pid}/tasks/bulk accepts set_due_date with a nullable ISO due_date. Omit the flag to preserve dates. The table sends expected values for conflict detection, also on undo. Bulk assignment and scheduling use the existing project transaction and membership checks.

Calendar dates and filters are linkable. Calendar, health, workload, dependencies and historical review are available under My work. Workload estimates in hours, the capacity scenario (40 hours initially), a preferred view and favorites-only display are local device preferences scoped to the current identity and workspace. Capacity compares the visible open work with the entered availability. It does not infer a delivery promise or modify shared estimates.

## PB-0504 — Reopening a completed task

Leaving `done` through an edit, board move, bulk action or issue sync starts a new verification round. This also applies when cancelling a completed task. The server creates a successor for every required criterion with evidence, preserving the description and linking the previous revision through `supersedes_id`. Optional criteria and empty criteria stay unchanged. Failed moves and reordering in the same column do not start a round.

Revoking an approval with a reason returns a completed task to `verification` when a required criterion loses its last approval. The same revision rules apply. Refresh `GET …/verification` before submitting fresh evidence. Old evidence remains in the project archive and cannot be reviewed again (404). Completion requires approval on the current revisions and all existing completion checks.
