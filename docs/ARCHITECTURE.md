# Architecture

ProjectBoard is a modular monolith. One backend codebase provides the REST API, the background workers and the MCP server. The MCP server calls the REST API with the caller's own token, so assistants get exactly the same authorization checks as people.

## Components

| Service | Role |
| --- | --- |
| `web` | Nginx serving the React/TypeScript/Vite build. The only service that publishes a host port, bound to loopback by default. It proxies `/api/` to the API. |
| `api` | FastAPI application: REST API under `/api/v1`, health checks and Prometheus metrics. |
| `migrate` | One-shot Alembic migration run. Creates the restricted application database role. |
| `repository-worker` | Optional (`repository-sync` profile). Reconciles linked Gitea and GitHub repositories incrementally. |
| `integration-worker` | Processes signed provider events and polls native integrations (RepoPulse, ProjectBrain, ServiceMap, ModelForge). |
| MCP server | `projectboard.mcp_http` (ASGI, served behind a TLS reverse proxy at `/mcp`) or `python -m projectboard.mcp_server` over stdio. See [MCP](MCP.md). |
| `db` | PostgreSQL 17 with a persistent named volume. |
| `collector` | Optional OpenTelemetry collector from `compose.telemetry.yaml`. |

The API and workers connect with an application role. Only the migration service receives database administrator credentials.

## Design choices

- **PostgreSQL only.** Job state, sync checkpoints, leases and the event journal live in PostgreSQL. No Redis, message broker, GPU or vector database is required.
- **Workspace scoping.** Every resource belongs to a workspace. Every REST and MCP operation checks workspace membership and, for agents, explicit project grants.
- **Leases with fencing.** A task has at most one active lease. Writes from an agent must present the current fencing token. Expired or replaced leases are rejected.
- **Evidence over status.** Task status and verification evidence are tracked separately. Completion gates decide when evidence is sufficient. CI evidence is fetched from the provider, not taken from an agent's report.
- **Provider data is untrusted.** Imported content, webhook payloads and task text are treated as data. Proposals from integrations need operator approval before they become tasks.
- **Idempotent ingestion.** Webhook deliveries, provider events and imports are deduplicated by delivery ID, fingerprint or source ID.

## Code layout

```text
apps/backend/projectboard   Domain models, routes, workers, MCP server
apps/backend/migrations     Alembic migrations (numbered, tested on fresh and existing databases)
apps/backend/tests          Pytest suite; PostgreSQL tests run when TEST_DATABASE_URL is set
apps/web/src                React views (dashboard, planning, verification, repositories, integrations, agents)
apps/web/tests              Playwright smoke and authenticated browser tests
```
