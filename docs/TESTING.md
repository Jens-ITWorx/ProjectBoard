# Testing

Pytest domain/API tests, PostgreSQL integration tests, Vitest frontend tests, Playwright E2E. Test task lifecycle, nested checklist, dependency cycles, concurrent claims, expired lease fencing, permissions, duplicate imports/webhooks, reconciliation, evidence policy, context pagination, export/import roundtrip, migration upgrade and backup restore. Test real Gitea in authorized staging; mock providers only in tests. Evidence states reported/implemented/tested/verified/released/deployed independent of task status. Distinguish agent reports from independently fetched CI evidence. Completion gates configurable by task type. CI lint/typecheck/test/build/security scan. No green release with failing required gates.

## Local verification

From apps/backend, install with `uv sync --locked --extra mcp --extra test --group audit --no-install-project`. Run `uv run --no-sync python -m pytest`. Set `TEST_DATABASE_URL` to an empty disposable PostgreSQL database to exercise migrations, concurrency, and background processing. The tests verify that it starts empty.

From apps/web, use `npm ci`, `npm audit --audit-level=low`, and `npm run build`. Install Chromium with `npm exec -- playwright install chromium`. The logged-out test uses a build without OIDC configuration. Run `npm run test:browser` after building. Playwright starts and stops the preview server.

The authenticated test requires a separate empty PostgreSQL database and the locked backend environment on PATH. Use `TEST_DATABASE_URL=<disposable PostgreSQL URL> bash scripts/test-browser-authenticated.sh` from the repository root. It opens only loopback services and checks sign-in, project creation, task and checklist persistence across a reload, and local sign-out.
