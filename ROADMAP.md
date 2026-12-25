# Roadmap

ProjectBoard keeps its own plan: the open and finished tasks of this project are in ProjectBoard, project PB, and nowhere else. This page only says what each version brought. Task numbers in commits and documents (`PB-…`) are the keys, or the older roadmap IDs, of those tasks. The planning file of the first weeks was imported once; do not import it again.

## Released

### 1.3.0 (December 2026)
In use from `main`; there is no tag for it.
- New design around the board: a green planning rack with T-cards in a light and a dark theme, with logo and sign-in page; drag on touch screens; adding and changing tasks on the board; a project page with board, timeline and table; projects as cards with a miniature board. Repositories, integrations, agents and verification moved to the project settings
- Scoped agent grants per project, selection of ready work, paged task context, work packs and handoffs over MCP
- Hermes worker: its own queue, task mode, typed handoffs and execution records
- Integration health that tells missing configuration from recorded results
- Incremental, resumable Git synchronization, and two-way sync between tasks and Gitea issues
- CI status attestation against the required contexts of each repository

### v1.1.0 (2026-12-04)
- Redesigned workspace dashboard with task progress and project completion
- Kanban board with drag-and-drop, persistent card order and keyboard alternatives
- List layout and task action menu with an expandable task plan

### v1.0.0 (2026-12-04)
- Foundation: monorepo with locked dependencies, Compose stack, health checks, migrations, OIDC authentication and scoped authorization
- Core: projects, tasks with stable keys, nested subtasks, checklists, dependencies and blockers
- Git: Gitea repository discovery, many-to-many links, signed webhooks and reconciliation, GitHub provider
- AI: authenticated MCP transport, task selection and atomic leases
- Verification: acceptance criteria, evidence, review queue and completion rules
- Planning: inbox, bulk import with preview and deduplication, milestones, templates and recurring tasks
- Integrations: RepoPulse, ProjectBrain, ServiceMap and ModelForge adapters; Markdown import, task snapshots and complete project export
- UX: dependency view, responsive PWA and accessibility checks
- Readiness: security and concurrency tests, metrics and tracing, backup and restore scripts, deployment runbook

## Next

Repairs from the audits of December 2026 (tasks PB-2101 to PB-2104 and PB-2106): agent permissions and webhooks, the order of checklists and pausing lanes, the web app, operations, and a schema for every API answer that the tests enforce. For operations (PB-2104):
- Integration settings outside the release folder, and an alarm when integrations stop running
- Reason and backoff for repositories that cannot be read
- Optional retention for journal copies
- Restricted containers, encrypted backups and a restore rehearsal as the application role
- CI: secret scan, type check, all web checks in the managed run, the Rust workers, and no runs for forks

## Planned
- Live acceptance run against GitHub
- Independent review of imported completions in the live task register
- Further saved-view improvements
- Notification channels and portfolio reporting
