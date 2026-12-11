# Roadmap

## Released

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

## Unreleased
- Scoped per-project agent grants, ready-work selection, paged task context, work packs and handoffs over MCP
- Integration health reporting that distinguishes missing configuration from recorded results
- Incremental, resumable Git synchronization of commits, pull requests and releases
- CI status attestation against required contexts per repository

## Planned
- Live acceptance run against GitHub
- Regression and reopen workflow for verified tasks
- Command palette and further saved-view improvements
- Notification channels and portfolio reporting
