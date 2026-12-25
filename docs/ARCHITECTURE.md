# Architecture

ProjectBoard is a modular monolith: one backend codebase provides the REST API, the background workers and the MCP server, and one React app is the only user interface. This page describes what is in the repository today. Ideas that were never built are not listed here; planned work is in ProjectBoard itself (see the [roadmap](../ROADMAP.md)).

| Part | What it uses |
| --- | --- |
| Web app | React 19, TypeScript, Vite, React Router and TanStack Query, with its own components and style sheets (`src/ui/`). No component library, no drag-and-drop library: dragging is pointer events in `pages/useCardDrag.ts` |
| API and workers | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| MCP server | The official Python MCP SDK, over HTTP or stdio |
| Storage and queues | PostgreSQL 17 only. Workers claim due rows with `FOR UPDATE SKIP LOCKED` and wake up through `LISTEN`/`NOTIFY` |
| Freshness in the browser | Polling with TanStack Query. There are no server-sent events or websockets |

A failed background job stays on its own row with a state, a reason and a next attempt (`ecosystem_event`, `issue_sync`, `task_issue_link`, `repository`). There is no separate outbox or dead-letter table.

## Frontend data access (PB-1001)
All HTTP goes through `apps/web/src/api/client.ts`; components never call `fetch` themselves.
- `createApiClient(auth)` adds the bearer token and parses JSON. It throws `ApiError` with `status`, the raw `detail` and a readable `message` (`api/errors.ts` maps backend details). `pages()` collects limit/offset lists.
- On 401 the client calls `auth.refresh()` once (OIDC `signinSilent`, shared by concurrent requests) and retries. If that fails, `onExpired` shows one "Sign in again" banner; signing in returns to the same URL via the OIDC `state`.
- Silent renew uses a hidden iframe on `/`: `main.tsx` completes it there without rendering the app. A future CSP must therefore allow `frame-ancestors 'self'` (PB-1204).
- Reads use TanStack Query with scoped keys (`api/react.tsx`): `["workspace", wid, …]`, `["project", pid, …]`, `["project", pid, "task", tid, …]`. Keys carry the ids, so a late response for a previous project can never fill the current view, and requests are aborted through the query `signal`.
- Writes go through `useAction().run(fn, ...scopes)`, which invalidates only the given scopes. A task change invalidates its project and its workspace; checklist changes only that task.
- Read values from events (`e.target.value`) before calling `run`: the action runs asynchronously, after React has re-rendered controlled inputs.

## Frontend routing and shell (PB-1002)
React Router (declarative mode) gives every screen a URL; `apps/web/src/routes.ts` documents the URL scheme and holds the sidebar model. nginx and Vite already fall back to `index.html`, so deep links load directly.
- `/` reopens the last used workspace, or the only one, or lists them. `/w/:wid/…` renders `shell/Layout.tsx`: a foldable menu with Today, Board, Projects and the projects themselves (on a phone a bar at the bottom), and the page.
- Workspace pages: Today, Board (filters in the address, also used by saved views), Projects, Settings. A project has one page (`pages/ProjectPage.tsx`) with three views: board, `?view=plan` and `?view=table`; `/t/:tid` opens a task next to it. Everything that is not daily work (repositories, integrations, agents, verification, repeats, import and export) is under `/w/:wid/p/:pid/settings/:tab`. Addresses from before 1.3 redirect (`legacyPath`). `ProjectGuard` shows "Project not found" for unknown ids.
- The current project is the one in the URL, otherwise the last used one (localStorage `pb:project:<wid>`, ids only). Sign-out clears the `pb:` keys and the query cache, then ends the session at the identity provider (falling back to forgetting it locally).
- Every page renders exactly one `h1` through `shell/Page.tsx`, which also sets the browser tab title. Creating projects only happens on the Projects page.
- The dot on the notifications button says there is something new anywhere in the workspace.

## Frontend design system and language (PB-1003, PB-1005)
`src/ui/` holds the tokens, base components and appearance preferences; `src/i18n/` the English and Dutch catalogs, `t()` with placeholders and plurals, and the date/number formatters. Only the active language's catalog loads: `main.tsx` waits for it before the first render, and a switch keeps the current language on screen until the other catalog has loaded (`loadCatalog` in `i18n/core.ts`). Tests register both catalogs synchronously (`i18n/testCatalogs.ts`, a Vitest setup file). API errors are stored on `ApiError` as status and detail and translated when shown (`errorText`), so a language switch also changes visible errors. Preferences (`pref:lang`, `pref:theme`, `pref:density`) survive sign-out; `pb:*` last-used ids do not.

## Reproducible builds and shared types (PB-1004)
- Both images install from lockfiles: `apps/web` with `npm ci` from `package-lock.json`, `apps/backend` with `uv sync --locked` from `uv.lock` (the app itself is not installed; it runs from the copied source).
- The frontend's API types are generated: `apps/backend/scripts/export_openapi.py` writes `apps/web/openapi.json`, and `openapi-typescript` turns it into `src/api/schema.d.ts`. The web app takes the shape of an answer from there (`Schemas[...]` in `src/api/queries.ts`) and does not write one by hand. Every successful JSON answer in it has a schema (PB-2106). Most are documented with `returns(Model)` from `projectboard/responses.py`: that only describes the answer, so FastAPI neither filters nor refuses it at run time. The tests keep it true: the test client validates every answer it receives against its model and rejects fields the model does not name (`tests/api_contract.py`), and `tests/test_api_contract.py` fails for an endpoint without a schema.
- The executor's protocol (most of `execution_routes.py`) stays out of this schema on purpose; its request models are in `execution_contract.py`. What people do with it is in the schema: choosing the work type of tasks, withdrawing an execution, and reading or pausing a worker lane.
- ESLint (with the React hooks rules) and Prettier run in CI next to the type check.

## Project task table (PB-1101)
- `GET /projects/{pid}/task-table` filters (`q` on title or task key, `status`, `priority`, `assignee`, `unassigned`), sorts (`key`, `title`, `status` and `priority` in workflow order, `assignee`, `due_date`, `progress`; empty values last) and pages (`limit` up to 200, `offset`) on the server. It returns the rows with assignee, deadline and checklist counts, the matching `total`, and project-wide `done`/`active` counts for the progress bar.
- `POST /projects/{pid}/tasks/bulk` changes status, priority and/or assignee of up to 200 tasks in one transaction. It applies the same rules as a single change (leases, blockers, prerequisites, completion gates) and is all-or-nothing: the first task that may not change aborts it with `409 {"detail": ..., "task": "WEB-0003"}`. People only; agents keep using leased single-task updates.
- The project page keeps filters, sorting and the page number in the URL, so a filtered view survives refresh, back/forward and opening a task. Quick add understands `!priority`, `@assignee` and `^YYYY-MM-DD`. Project settings (name, description, full lifecycle) open from the page header.

## Task drawer (PB-1102)
- The drawer is a modal `<dialog>`: focus moves into it, Tab stays inside, and on close focus returns to where the task was opened (after a direct link: the task's row in the table). Escape belongs to the drawer only. In a text field with content the first Escape leaves the field, so typing is not lost; widgets that handle Escape themselves (combobox, native select) keep it.
- Five tabs (`Tabs` in `src/ui`, ARIA tabs with arrow keys, Home and End): Details (title and Markdown description, status, priority, assignee, deadline, milestone), Checklist (Enter adds and keeps focus), Relations (parent, blocker, prerequisites via combobox, with the status of prerequisites and subtasks), Verification, Activity.
- `GET /projects/{pid}/tasks/{tid}/details` now returns `readiness`, computed by `core.readiness()`: blocker, open prerequisites, unverified required criteria, open checklist items and open subtasks, plus `can_start` and `can_finish`. `core.status_gates()` raises its 409s from the same function, so what the drawer explains and what the server enforces cannot drift apart. The drawer shows a red blocker banner, lists the reasons (each opens the matching tab) and disables statuses the server would refuse.
- Descriptions are rendered by `src/ui/Markdown.tsx`, a small subset (headings, lists, quotes, code, bold, italic, links) built as React elements. It never injects HTML, and links only go to http(s) and mailto. Parsing is linear in the input (M10): the inline scanner never backtracks, lines over 20 000 characters stay plain text, quotes nest at most 8 levels, and the result is memoized per text.
- `GET /projects/{pid}/activity?task=<id>` limits the activity feed to one task: the task row and rows that point at it with `task_id`.

## Board and plan pages (PB-1103)
- `pages/Board.tsx` is the board of one project (`pid`) or of all projects together. Cards (`pages/TaskCard.tsx`) show what deviates; the card menu and the task panel edit the rest. Filters live in the URL (`?project=`, `?q=`, `?who=`, `?only=`, `?status=`); saved views store status, project, the filter and whether it is your own work. The board loads open cards (`only=open`) and loads done and cancelled cards on request (M15): `?closed=1` (shared with the task list toggle, and set when a finished task is opened by its link) or `?status=done|cancelled`, and, without changing the address, "Show done and cancelled tasks", unfolding such a column or reaching its tab on a phone, moving a card there, or a board without open cards. Moves keep a synchronous set of cards in flight, so a second move of the same card is ignored until the first is answered, and a refused move puts back only that card (M11). A card moved with Alt+arrows gets focus back in a layout effect once it has rendered in its new column. `BoardCard` and `TaskCard` are memoized with stable handlers, so a drag re-renders only the cards it changes.
- Board positions are kept per project and status. The board of one project uses them; over several projects cards are sorted by urgency (`byUrgency`) and a drop only changes the column.
- Moves are optimistic (`pages/boardModel.ts`, `applyMove`): the card moves at once, only that card is marked busy, and the rest of the board stays usable. A refused move (for example a blocked task) restores that project's cards and shows the reason with the task key. The board refreshes from the server once no move is in flight. Dragging uses pointer events for mouse, pen and touch (`pages/useCardDrag.ts`, shared with the timeline): the lifted card is a copy moved outside React, and React only hears when the landing place changes. The keyboard uses arrows to walk over cards and Alt + arrows to move one, announced in a live region.
- `PUT /projects/{pid}/tasks/{tid}/board-position` accepts `{"before": <task id> | null}` to place a task before another task in the same project column (null: at the end), next to the existing `{"direction": -1 | 1}`. Since PB-1203 it writes only the moved task (see below).
- `pages/Timeline.tsx` shows a project in time: milestones as flags, tasks at their deadline, undated tasks in a tray. Dropping a task on a day saves its deadline through the plan endpoint, with Undo.

## Overview dashboard (PB-1104)
- `GET /workspaces/{wid}/dashboard` (`projectboard/dashboard.py`) returns everything the overview shows in one call: counts (open, my focus today, blocked, overdue, waiting for review, done), the first 8 tasks of each attention list, the last 8 context changes and progress per project. Archived projects are left out. `/summary` stays for API clients but the web app no longer uses it.
- "Blocked" means an explicit blocker or a prerequisite that is not done (`blocked_condition()`); the planning list (`/workspaces/{wid}/planning`) now returns the same flag per task as `blocked`. "My focus today" uses the same rule as the Focus list: assigned to me, open, and high/critical priority or due today or earlier. "Overdue" is an open task with a deadline before today.
- Each tile links to a view that shows the same set: Focus list, board `?only=open`, `?only=blocked`, `?only=overdue`, `?status=verification`, `?status=done`. The board's `only` filter is `matchesOnly()` in `pages/boardModel.ts`; a test checks the counts against the Focus list and the planning flags.
- Activity rows name the task (key and title) also for plans, prerequisites and checklist items, which only store a task id. Activity comes from the PostgreSQL triggers, so it is empty under SQLite tests.

## Indexes and search (PB-1201)
- Migration `0027_indexes_trigram` adds b-tree indexes on `task_plan.assignee` (Mine/Focus/dashboard), `task.parent_id` (subtask checks), `task_dependency.prerequisite_id` (dependants, blocked checks), and `membership.subject` (workspace list). The models declare the same indexes so SQLite tests match.
- On PostgreSQL it enables `pg_trgm` (a trusted extension: the database owner may create it) and adds GIN trigram indexes on `task.title`, `task.description`, `project.name` and `repository.full_name`, so `ILIKE '%q%'` search can use an index. Downgrade drops the indexes and leaves the extension installed.
- The planner still picks a sequential scan where that is cheaper: small tables (projects, repositories), a search already narrowed to one workspace's projects, or search terms of 1–2 characters (trigrams need 3). Board columns and status filters use `(project_id, status, board_position)` from migration 0021; the shorter `(project_id, status)` index was dropped in 0040 because the longer one covers it.
- `docs/perf/bulk.sql` loads 50 000 tasks into a scratch database and `docs/perf/explain.sql` shows the plans; never run them against a real database.
- Task-table search now escapes `%` and `_`, like the global search.

## Bulk verification and roadmap queries (PB-1202)
- `verification_engine.evaluate_many(db, task_ids)` loads active criteria, their evidence and all reviews in three queries per 500 tasks and returns the same structure and order as `evaluate()`, which is now `evaluate_many` for one task (three queries instead of one per criterion and per evidence item).
- Release readiness and the verification report use `evaluate_many`: 6 queries for 10 or 300 tasks (previously 1 203 for readiness and 403 for the report at 300 tasks). The roadmap loads milestones and their tasks in two queries and groups them in Python (4 queries per request, whatever the number of milestones).
- `tests/test_query_counts.py` counts the SQL statements per request at 10 and 300 tasks and fails when they differ, and compares `evaluate_many` with the old per-task evaluation on mixed data (no criteria, optional and inactive criteria, pending, rejected and later-approved evidence).

## Lean board moves and relation checks (PB-1203)
- Board positions are spaced integers (`BOARD_GAP = 2^20` in `core.py`) in the existing `board_position` column. A move reads the ids and positions of its column and writes only the moved task, at the midpoint between its new neighbours (`board_slot()` in `ux_routes.py`). When there is no gap left, or a neighbour was never placed, the column is spaced out once in that request. A status change puts the task at the bottom of a placed column (`column_end()`), so the next move there needs no respacing. The lease is checked for the moved task only.
- `PUT .../relations` counts only the requested ids within the project, and finds parent and prerequisite cycles with a recursive CTE (`reaches()` in `detail_routes.py`, `UNION` so existing loops terminate). It no longer loads the project's tasks or dependency edges; `graph.py` is only used to check imported task lists.
- `workspaces.access()` loads membership and agent registration in one query and keeps the result in the request's session (`db.info`); `require_membership`, `require_human`, `enforce_lease` and the agent routes use it.
- Tests: `test_board_move_writes_only_the_moved_task` and `test_board_slot` (tests/test_ux.py), `tests/test_relations.py`, and `test_membership_and_agent_are_one_query` (tests/test_query_counts.py).
- PB-1305: `projectboard/observability.py` is a pure ASGI middleware (outermost) that assigns the request ID, writes the JSON access log and records Prometheus metrics by route template; `/metrics` uses `prometheus-client` (multiprocess mode). E2E tests: `apps/web/tests/e2e/`, see TESTING.md.
- PB-0902: the observability middleware counts SQL statements and their time per request (SQLAlchemy engine events, a context variable shared with the worker thread). The dashboard computes the workspace counts from its per-project aggregate (one query instead of seven), loads the open prerequisites of the listed blocked tasks in one query, and `blocked_condition()` (also used by planning) is an uncorrelated `IN` instead of a correlated `EXISTS`. Benchmark: `apps/backend/scripts/perf_bench.py`, see TESTING.md.

## Dates (PB-1405)
- Calendar dates are workspace dates: the server uses `clock.today()`, the client `todayISO()` from `src/time.ts`, both in the configured zone. Timestamps stay UTC in the database.

## Comments (PB-1415)
`projectboard/comments.py` holds the `task_comment` model and routes. The table reuses the `pb_planning_context()` trigger function (project found through `task_id`), so comments flow into activity and notifications like other task details.

The MCP server calls the REST API with the caller's own token, so assistants get exactly the same authorization checks as people.

## Components

| Service | Role |
| --- | --- |
| `web` | Nginx serving the React/TypeScript/Vite build. The only service that publishes a host port, bound to loopback by default. It proxies `/api/` to the API. |
| `api` | FastAPI application: REST API under `/api/v1`, health checks and Prometheus metrics. |
| `migrate` | One-shot Alembic migration run. Creates the restricted application database role. |
| `repository-worker` | Optional (`repository-sync` profile). Reads commits, pull requests and releases of repositories that are linked to a project, and syncs tasks with Gitea issues. |
| `integration-worker` | Processes signed provider events, polls native integrations (RepoPulse, ProjectBrain, ServiceMap, ModelForge), creates recurring tasks and applies the optional [retention](MAINTENANCE.md#retention). |
| MCP server | `projectboard.mcp_http` (ASGI, served behind a TLS reverse proxy at `/mcp`) or `python -m projectboard.mcp_server` over stdio. `compose.mcp.yaml` adds the HTTP version to the stack. See [MCP](MCP.md). |
| `db` | PostgreSQL 17 with a persistent named volume. |
| `collector` | Optional OpenTelemetry collector from `compose.telemetry.yaml`. |

The API and workers connect with an application role. Only the migration service receives database administrator credentials.

## Design choices

- **PostgreSQL only.** Job state, sync checkpoints, leases and the event journal live in PostgreSQL. No Redis, message broker, GPU or vector database is required.
- **Workspace scoping.** Every resource belongs to a workspace. Every REST and MCP operation checks workspace membership and, for agents, explicit project grants.
- **Leases with fencing.** A task has at most one active lease. Writes from an agent must present the current fencing token. Expired or replaced leases are rejected.
- **Evidence over status.** Task status and verification evidence are tracked separately. Completion gates decide when evidence is sufficient. CI evidence is fetched from the provider, not taken from an agent's report.
- **Provider data is untrusted.** Imported content, webhook payloads and task text are treated as data. Proposals from integrations need operator approval before they become tasks.
- **Failures are visible.** A repository keeps the reason of its last failed sync and is asked less often while nothing can be read. An enabled integration that stops running turns the worker unhealthy. See [Maintenance](MAINTENANCE.md#what-to-watch).
- **Idempotent ingestion.** Webhook deliveries, provider events and imports are deduplicated by delivery ID, fingerprint or source ID.

## Code layout

```text
apps/backend/projectboard   Domain models, routes, workers, MCP server
apps/backend/migrations     Alembic migrations (numbered, tested on fresh and existing databases)
apps/backend/tests          Pytest suite; PostgreSQL tests run when TEST_DATABASE_URL is set
apps/web/src                React views (dashboard, planning, verification, repositories, integrations, agents)
apps/web/tests              Playwright smoke and authenticated browser tests
```
