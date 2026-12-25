# Testing

The backend has a pytest suite (`apps/backend/tests`): domain and API tests on SQLite, and migration, locking, issue sync and export tests on PostgreSQL when `TEST_DATABASE_URL` is set. The frontend has Vitest tests next to the source, and Playwright tests for a smoke run, a signed-in run and an end-to-end suite against the Compose stack. Provider calls are faked in tests; a run against a real Gitea or GitHub is a separate acceptance step. A test never uses the database in `DATABASE_URL`: `tests/conftest.py` replaces it. Tests that need POSIX process tools are skipped on Windows and run in CI.

## API contract (PB-2106)

Every request that a backend test makes through `TestClient` also checks the answer: `tests/conftest.py` validates each successful JSON answer against its documented model and fails on a wrong type or a field the model does not name. A failure like `GET /api/v1/me (200) does not match its documented model` means that a route and its model in `projectboard/responses.py` differ; change them together, then regenerate `apps/web/openapi.json` (`python scripts/export_openapi.py`) and the types (`npm run types:generate`).

## Frontend E2E suite (PB-1305)

Playwright scenarios in `apps/web/tests/e2e/` run against the real Compose stack (nginx, API, PostgreSQL, migrations):

- `tasks.spec.ts`: create a task with quick add (key, priority from `!high`, focus stays in the field).
- `verification.spec.ts`: add a criterion and evidence in the drawer; Done is refused until a second admin approves the evidence; then the task is completed.
- `board.spec.ts`: drag a card to another column (HTML5 drag and drop), check the status in the API, Undo puts it back.
- `palette.spec.ts`: command palette with the keyboard only (Ctrl+K, type, Enter, Esc, Recent, Go to Focus) and the offline banner.

**Test OIDC provider.** `compose.e2e.yaml` adds an `oidc` container that only serves a JWKS and points the API at it. `tests/e2e/oidc.mjs` creates the RS256 key once per checkout in `tests/e2e/.oidc/` (ignored by git) and signs access tokens with the issuer and audience the API checks. Tests start signed in by putting the oidc-client-ts session in sessionStorage; the interactive redirect to a provider is not exercised. Never use the overlay for a deployment.

**Setup per run** (`global-setup.ts`): a new workspace owned by `e2e-owner`, `e2e-reviewer` added as admin (there is no invitation flow, so it is inserted with `psql`), and both display names via `POST /me/profile`. Each test creates its own project.

Run locally (from the repository root; the same variables must be set when Playwright runs, because the setup calls `docker compose exec`):

```
export POSTGRES_PASSWORD=e2e DATABASE_URL=postgresql+psycopg://projectboard:e2e@db:5432/projectboard \
  POSTGRES_RUNTIME_PASSWORD=e2e-runtime-role-only RUNTIME_DATABASE_URL=postgresql+psycopg://projectboard_app:e2e-runtime-role-only@db:5432/projectboard \
  OIDC_ISSUER=http://test-issuer.localhost OIDC_AUDIENCE=projectboard OIDC_CLIENT_ID=projectboard-web PROJECTBOARD_PORT=18090
node apps/web/tests/e2e/oidc.mjs keys
docker compose -p pb-e2e -f compose.yaml -f compose.e2e.yaml up -d --build --wait
cd apps/web && npm run test:e2e
docker compose -p pb-e2e -f compose.yaml -f compose.e2e.yaml down -v
```

`E2E_BASE_URL` and `E2E_COMPOSE_PROJECT` override the address and Compose project. CI: the `e2e` job in `.gitea/workflows/foundation.yml` runs the same steps and prints the API, web and oidc logs on failure. The existing smoke test (`npm run test:browser`) ignores `tests/e2e/`.

## Performance (PB-0902)

Two layers, both about how cost grows with data:

- **Query counts (every pytest run).** `tests/test_query_counts.py` fills a project with 12 and then 300 tasks (plans, milestones, criteria, evidence, reviews, blockers, prerequisites) and asserts that the list and overview routes (workspaces, projects, tasks, task table, summary, dashboard, planning, portfolio, search, activity, review queue, agent events, and release readiness, verification report and roadmap) run the same number of SQL statements for both. A new N+1 fails the test with the route and both counts.
- **Latency benchmark (PostgreSQL).** `apps/backend/scripts/perf_bench.py` seeds a workspace of 10 projects x 300 tasks into a running stack, runs `ANALYZE` (as autovacuum would), calls 15 routes 30 times each in the API process and prints p50, p95 and max in ms, SQL statements and response size. It exits 1 when a p95 is over its budget. It writes data, so it refuses to run without `--disposable`; never point it at production.

```
docker compose -p pb-perf up -d --build --wait     # with the variables of .env.example filled in
docker compose -p pb-perf exec -T api python - --disposable < apps/backend/scripts/perf_bench.py
docker compose -p pb-perf down -v
```

`--projects` and `--tasks` change the size (budgets apply to the default), `--repeat` the number of calls. The latency covers routing, the auth dependency, SQL and serialisation, not nginx or the network. The CI `e2e` job runs it after the E2E suite.

Budgets (p95, ms, at 10 x 300 tasks): workspaces 50, projects 50, summary 150, portfolio 150, search 150, activity 150, task details 100, task table 250, dashboard 250, planning 250, review queue 250, tasks 400, release readiness 400, verification report 400, roadmap 400. They leave about two to three times headroom over the measurements on a development machine, so a slower CI runner does not fail on noise while a regression of the dashboard kind (below) still does.

PB-1606 adds a dashboard regression with activity in two live projects. Check that the second project adds no database round trips and that each task keeps its own project key. The dashboard shares the portfolio scan with the status counts and checks panel overlaps in one query. Keep the 250 ms p95 budget for 3,000 tasks.

Measured 2026-12-11 (Docker Desktop, PostgreSQL 17, 10 x 300 tasks), p50 / p95 in ms: workspaces 12 / 19, projects 19 / 28, tasks 26 / 34, task table 36 / 57, summary 27 / 34, dashboard 95 / 114, planning 56 / 77, portfolio 22 / 35, search 47 / 52, activity 68 / 84, review queue 23 / 32, release readiness 54 / 85, verification report 63 / 78, roadmap 43 / 56, task details 44 / 63. At 20 x 500 tasks in one workspace every route stayed within its budget except the dashboard (229 / 270): it aggregates every task of the workspace, so it grows linearly.

## Local verification

From apps/backend, install with `uv sync --locked --extra mcp --extra test --group audit --no-install-project`. Run `uv run --no-sync python -m pytest`. Set `TEST_DATABASE_URL` to an empty disposable PostgreSQL database to exercise migrations, concurrency, and background processing. The tests verify that it starts empty.

From apps/web, use `npm ci`, `npm audit --audit-level=low`, and `npm run build`. Install Chromium with `npm exec -- playwright install chromium`. The logged-out test uses a build without OIDC configuration. Run `npm run test:browser` after building. Playwright starts and stops the preview server.

The authenticated test requires a separate empty PostgreSQL database and the locked backend environment on PATH. Use `TEST_DATABASE_URL=<disposable PostgreSQL URL> bash scripts/test-browser-authenticated.sh` from the repository root. It opens only loopback services and checks sign-in, project creation, task and checklist persistence across a reload, and local sign-out.

## Release checks for PB-0305, PB-0703 and PB-0901

Run `python -m pytest -q tests/test_provider_contracts.py tests/test_native_adapters.py tests/test_operations.py` from apps/backend. The fixtures cover GitHub operator access, token expiry, ServiceMap event filtering and redirects, RepoPulse authentication, ProjectBrain pagination and ModelForge deduplication. The rate-limit test controls the middleware clock only and checks both sides of the minute boundary.

Live acceptance requires a configured test operator and a permitted repository. Verify repository identity, the selected branch and an independently known commit in the UI. For each enabled integration record the observed source, delivery mode, latest transaction time and count. A successful empty response establishes reachability only. Keep credentials and provider payloads out of test evidence.

## PB-0901 container package verification

The base images are pinned by digest. On top of that every image runs `apk upgrade`, so it gets the security updates of its Alpine release without naming versions. Exact package versions are not used: Alpine removes a version as soon as a newer one is out, and the next build then fails (H6). The result is checked instead of the recipe: `scripts/qualify-compose.sh --scan-images` scans every image. If the scan reports a fixed vulnerability, rebuild with `docker compose build --pull --no-cache`, and refresh the digest if that does not help.

## Disposable CI builds

The E2E and qualification stacks have different OIDC build inputs. Each builds
its own web image. Within each job, scripts/build-ci-stack.py compares resolved
Compose build definitions and platforms before tagging the immutable API image
ID for identical worker and migration targets. CI project names scope these
tags to a disposable stack. Do not promote test tags to production.
Use python scripts/test_ci_stack.py to test the plan without a Docker daemon.

BuildKit can reuse npm package downloads on the same builder. The lockfile
remains authoritative. Security checks use the existing independent audit.
The full managed run repeats every check that needs no Docker: backend tests, lint,
types and dependency audit, and for the web app lint, format, generated types, unit tests
and build. Its whitespace check covers all commits of the pull request. The Rust workers
have their own workflow, which runs when their files change.
Managed validation avoids web installation for backend-only test/lint requests
and Python dependency installation for web-only build/typecheck requests.
PR and main checks keep their separate event identities and required gates.
