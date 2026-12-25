# ProjectBoard

**Self-hosted project planning, task tracking and verification for teams that work in Git.**

Manage a project on a Kanban board, connect it to issues and pull requests, and keep acceptance criteria and verification evidence alongside each task. ProjectBoard runs on your own infrastructure and supports an OpenID Connect provider you control.

- **Planning**: projects, tasks with stable keys, nested subtasks, checklists, dependencies, milestones, an inbox, templates and recurring tasks.
- **Boards and views**: a Kanban board per project and one for all projects, with drag and drop on desktop and phone; the same tasks on a timeline or in a table; a page for today. Light and dark theme, installable as a PWA.
- **Git integration**: Gitea first, with an optional GitHub provider. Repository discovery, many-to-many project links, signed webhooks, incremental sync of commits, pull requests and releases, and two-way sync between tasks and Gitea issues.
- **Verification**: acceptance criteria, evidence with provenance, a review queue, completion gates and CI status attestation from the Git provider.
- **AI-assisted work**: an MCP server (HTTP and stdio) with scoped per-project agent grants, atomic task leases with fencing tokens, work packs and handoffs. Remote connectors such as ChatGPT can search, propose and update tasks under their own grant-limited identity. ProjectBoard itself does not need an LLM.
- **Import and export**: Markdown checklists, a JSON roadmap format, task snapshots and a complete versioned project archive.

[Quick start](#quick-start) · [Example workflow](#example-workflow) · [Architecture](#architecture) · [Security](docs/SECURITY.md)

![The board of one project in the light theme, with synthetic tasks](docs/screenshots/board-light.webp)

![All projects on one board in the dark theme, with synthetic tasks](docs/screenshots/board-dark.webp)

## Architecture

| Component | Technology |
| --- | --- |
| Web app | React 19, TypeScript, Vite; OIDC authorization code flow with PKCE |
| API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 17 |
| Workers | Repository sync and integration workers in Python, built from the API image. The Rust versions in `apps/*-rust` are pilots and not in use |
| Identity | Any OpenID Connect provider (tested with Authentik) |
| Observability | Prometheus metrics, optional OpenTelemetry collector |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for details.

## Quick start

Requirements: Docker with Compose v2.24 or newer, and an OpenID Connect provider with a public client.

```sh
cp .env.example .env
# Fill in the four database values and the OIDC_* values in .env
docker compose up --build --wait
docker compose exec api python -m projectboard.provision "Personal" "<your OIDC subject>"
```

Open <http://127.0.0.1:18080>. The web service binds to loopback only; put an HTTPS reverse proxy in front of it to expose it. Add `--profile repository-sync` to start the repository worker once a Git provider is configured.

The [deployment guide](docs/DEPLOYMENT.md) covers configuration, upgrades, backups and telemetry.

## Example workflow

1. Create a workspace and an example project such as **Release rehearsal**.
2. Add **Verify backup restore** as a task, with checklist items for restoring the database and checking the recovered service.
3. Move the task through the board as work progresses and record the verification outcome against the task.
4. Export the project archive to carry the task state and checklist to another workspace.

This workflow needs an OIDC sign-in and can run without connecting a Git provider.

## Development

The tasks of this project are in ProjectBoard itself; that is the only register. The [roadmap](ROADMAP.md) lists what each version brought. Work in a clone of `main`: on the maintainer's machine that is the folder `projectboard-main`, and other ProjectBoard folders there are old. Put the task key in the commit message.

Backend, from `apps/backend`:

```sh
uv sync --locked --extra test --extra mcp --group audit
uv run ruff check --select E9,F63,F7,F82 .
uv run ruff check --select S projectboard
uv run mypy
uv run python -m pytest
```

Set `TEST_DATABASE_URL` to an empty, disposable PostgreSQL database to include the migration and concurrency tests.

Frontend, from `apps/web`:

```sh
npm ci
npm run dev            # development server
npm run lint && npm run format:check && npm test
npm run build          # type check, production build and bundle size check
npm run test:browser   # Playwright, after a build
```

See [docs/TESTING.md](docs/TESTING.md) for the full test setup, including the authenticated browser test.

## Repository layout

```text
apps/backend   FastAPI service, workers, MCP server, Alembic migrations and tests
apps/web       React web app and Playwright tests
deploy         PostgreSQL and OpenTelemetry collector images and configuration
docs           Product, architecture and operations documentation
scripts        Backup, restore, release check and Compose qualification scripts
```

## Documentation

| Document | Contents |
| --- | --- |
| [Product specification](docs/PRODUCT_SPEC.md) | Concepts and scope |
| [Architecture](docs/ARCHITECTURE.md) | Components and design choices |
| [Database](docs/DATABASE.md) | Data model and integrity rules |
| [API](docs/API.md) | REST endpoints, import and export formats |
| [MCP](docs/MCP.md) | Connecting AI assistants and the agent workflow |
| [Integrations](docs/INTEGRATIONS.md) | Git providers, CI evidence and native provider sync |
| [Deployment](docs/DEPLOYMENT.md) | Installation, configuration and upgrades |
| [Maintenance](docs/MAINTENANCE.md) | Backups, restore rehearsal, monitoring and retention |
| [Security](docs/SECURITY.md) | Security model and controls |
| [Testing](docs/TESTING.md) | Local and CI verification |
| [UX design](docs/UX_DESIGN.md) | Interface guidelines |
| [Roadmap](ROADMAP.md) | Release history and planned work |

## License

ProjectBoard is available under the [MIT License](LICENSE).
