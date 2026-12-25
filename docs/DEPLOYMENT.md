# Deployment

ProjectBoard runs as a Docker Compose stack on one host: web, API, PostgreSQL, two workers and a one-time migration job, behind your own HTTPS reverse proxy and OpenID Connect provider. This page covers installing, configuring and upgrading. Backups, monitoring and retention are in [Maintenance](MAINTENANCE.md).

| File | Purpose |
| --- | --- |
| `compose.yaml` | The stack. Needs only `.env` |
| `compose.production.yaml` | Makes the integration settings mandatory and takes them from outside the release folder |
| `compose.telemetry.yaml` | OpenTelemetry collector |
| `compose.mcp.yaml` | Remote MCP endpoint, see [MCP](MCP.md) |
| `compose.e2e.yaml` | Test identity provider for CI. Never for real use |

## Runtime and delivery (PB-1204)
- **API workers:** the image sets `WEB_CONCURRENCY=2`, which uvicorn reads as its worker count. Override it in the environment per host. The app keeps no state in process memory (the MCP endpoint is stateless; the JWKS cache is per process).
- **Readiness:** `/health/ready` uses the shared engine and connection pool (`database.engine()`), so the 10-second healthcheck no longer opens and disposes a pool each time. PostgreSQL connections use `connect_timeout=5`, so an unreachable database returns 503 within about five seconds instead of hanging a worker.
- **nginx (`apps/web/nginx.conf`):** gzip for text assets (about 478 kB → 145 kB for the main bundle). Brotli needs an nginx module that the unprivileged image does not include; gzip is what is served. `/assets/*` (hashed names) get `Cache-Control: public, max-age=31536000, immutable`; `index.html`, SPA routes and `sw.js` get `no-cache`.
- **Security headers** on every response, including `/api/`: CSP, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: SAMEORIGIN`. `scripts/security-headers.mjs` writes them at image build time, because the CSP names the OIDC provider's origin (from `OIDC_ISSUER`, the same value baked into the bundle) in `connect-src` and `frame-src`. `frame-ancestors 'self'` lets the hidden silent-renew iframe show the app's callback page. Rebuild the web image when `OIDC_ISSUER` changes.
- **Service worker (`public/sw.js`):** precaches `/`, the manifest, the icon and the scripts and styles `index.html` loads; caches other hashed `/assets/` files on first use; serves navigations from the network first and the cached shell offline. It never handles `/api/` or requests with an `Authorization` header. Bump `VERSION` when its rules change; old versions are deleted on activation.
- **`robots.txt`** disallows indexing; ProjectBoard is a private tool.

## Container limits (PB-2104)

Every service runs as a non-root user without capabilities, with `no-new-privileges`, a read-only root filesystem, a limit on processes and memory, and rotated logs (5 files of 10 MB). Only the database volume and the `tmpfs` paths in `compose.yaml` can be written; a `tmpfs` counts as memory of its container.

- `DB_MEMORY_LIMIT` (2g), `API_MEMORY_LIMIT` (1g) and `WORKER_MEMORY_LIMIT` (768m) can be raised in `.env`. A project archive is built in `/tmp` of the API, so its 512 MB is also the largest archive that can be downloaded.
- Web, API, database, workers, MCP and collector have a health check. The one of the collector is part of its image.
- All services share the default network of the project. They are not split up, because a proxy, a remote MCP endpoint or a sync service of an existing installation is attached to that network and would lose its connection. Do not publish other ports than the one of the web service.

## Observability (PB-1305)

- **Request ID.** nginx sets `X-Request-ID` to its `$request_id` for every `/api/` request; the API keeps a well-formed ID (8 to 64 characters `A-Z a-z 0-9 . _ -`), otherwise makes one, and returns it in the `X-Request-ID` response header. Quote it when reporting a problem.
- **Access log.** The API writes one JSON line per request to stdout (`docker compose logs api`): `ts`, `level`, `request_id`, `method`, `route` (the route template, e.g. `/api/v1/projects/{pid}/tasks`, never the concrete path or query string), `status`, `duration_ms`, `db_queries` and `db_ms` (SQL statements and time spent in them for this request, PB-0902). No headers, tokens, bodies or subjects. 5xx answers log at `error`; health checks and scrapes at `debug`. `LOG_LEVEL` (default `INFO`) changes the level. uvicorn's own access log is switched off because it includes query strings.
- **Metrics.** `GET /metrics` on the API container serves Prometheus text format: `projectboard_http_requests_total{method,route,status}` and `projectboard_http_request_duration_seconds{method,route}` (histogram), `projectboard_db_queries_per_request{method,route}` (histogram of SQL statements per request: a route whose count climbs has an N+1), plus the default Python process metrics of the scraping worker. Paths that match no route share `route="unmatched"`, so label counts stay bounded. With `WEB_CONCURRENCY` workers each worker writes its samples to `PROMETHEUS_MULTIPROC_DIR` (`/tmp/projectboard-metrics`, emptied at every container start) and a scrape sums them.
- **Exposure.** `/metrics` is not proxied by nginx (only `/api/` is), so it is only reachable inside the Compose network, e.g. a Prometheus container on the same network scraping `api:8000/metrics`. Do not publish the API port. Nothing in the metrics identifies a workspace, project or person.
- **One-off processes** in the API container (such as `scripts/perf_bench.py`) must run without `PROMETHEUS_MULTIPROC_DIR`, or their samples are added to the workers' metrics; the benchmark removes it itself.

## Time zone (PB-1405)
- `PROJECTBOARD_TIME_ZONE` (default `Europe/Brussels`, an IANA name) decides the date "today" for Focus, overdue lists and the dashboard (`projectboard/clock.py`). Compose passes the same value to the web build as `VITE_TIME_ZONE`, so quick-add dates, deadline labels and the board's overdue filter agree with the server around midnight. The integration worker uses it for recurring tasks. Changing it needs a rebuild of the web image. An unknown zone name makes the API fail at the first request that needs the date.

Use Docker Compose v2.24 or newer. A deployment needs a persistent PostgreSQL volume, an HTTPS reverse proxy, and an OIDC issuer. Only the web service publishes a host port, bound to loopback by default. Keep the API, database, worker services and collector private. When the reverse proxy runs on another host, explicitly restrict the web ingress to the proxy before making it reachable. Preserve the request Host and secure the external origin with TLS.

## Configuration and installation

1. Copy `.env.example` to `.env` and restrict file access to the deployment operator. Choose a free `PROJECTBOARD_PORT`. Compose does not start until the four database values are filled in: set `POSTGRES_PASSWORD` and the matching percent-encoded `DATABASE_URL`. Set a separate `POSTGRES_RUNTIME_PASSWORD` of at least 20 characters and put its percent-encoded value in `RUNTIME_DATABASE_URL` with the `projectboard_app` role. The migration service creates this role and manages schema changes. The API and workers use only the application credentials.
2. Configure a public Authentik authorization code client with PKCE and an exact redirect URI such as `https://<projectboard-origin>/`. On Authentik 2026.11 explicitly enable the `authorization_code` grant for the provider. Set `OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE` and `OIDC_CLIENT_ID`. Verify the access token issuer, audience and subject with the staging tenant. The frontend configuration is compiled into the web build.
3. Run `docker compose config --quiet` and `docker compose up --build --wait`. Confirm that `migrate` exited successfully and API and worker health checks pass. Provision the first workspace with `docker compose exec api python -m projectboard.provision '<workspace>' '<verified subject>'`.
4. Access the web app through the final HTTPS origin. Confirm sign-in, a persisted task edit, and logged-out access denial. Add `--profile repository-sync` when repository reconciliation is configured. Keep provider credentials in restricted operator configuration. For integrations, put the per-integration settings in a file outside the source folder, set `INTEGRATION_ENV_FILE` to its absolute path and add `-f compose.production.yaml` to every Compose command.
5. Give the stack a dedicated Compose project name so its PostgreSQL named volume stays isolated. Keep the source and its restricted environment in an operator-managed app directory. The application requires no Docker socket mount.

## Reverse proxy

nginx in the web container believes forwarding headers only from a proxy on a private network. The TLS proxy in front of it must send:

- `X-Forwarded-For` with the visitor's address. Without it all visitors share the address of the proxy, and with it one request limit.
- `X-Forwarded-Proto: https`. Only then does ProjectBoard send `Strict-Transport-Security`. Browsers remember that for a year, so make sure that the origin stays on HTTPS.

Most proxies add both. Caddy drops the forwarding headers it receives from a proxy it does not trust; when it runs behind another proxy, add this to the global options:

```
{
    servers {
        trusted_proxies static private_ranges
    }
}
```

The API believes the address that nginx passes on because it comes from a private network. If others can reach the API container directly, set `FORWARDED_ALLOW_IPS` to the exact address of nginx.

## Upgrades and rollback

Set the application database variables before upgrading an earlier Compose deployment. Before upgrading, keep the exact previous revision and images, run a verified backup and record the current Alembic revision. Then run `docker compose build --pull` and `docker compose up -d --wait` from a checkout of the new version. If an upgrade fails after a schema change, restore the pre-upgrade backup into a fresh volume using the previous release before directing traffic to it.

After enabling scoped agent grants, keep the runtime and authorization schema on compatible versions. Migration `0024` refuses to downgrade while project grants or managed memberships are present. Use the pre-upgrade backup for a rollback so that an older runtime cannot expose a wider workspace to a restricted agent.

The pinned PostgreSQL runtime uses Alpine. For a database initialized with the earlier Debian image, take a logical dump using the old stack and restore it into a fresh Alpine PostgreSQL volume before cutover. Keep the old volume available for rollback. Validate the restored schema, queries and workspace counts before accepting writes to the new database.

## Metrics, traces and workers

Scrape `/metrics` on the private API network. The optional Compose overlay `docker compose -f compose.yaml -f compose.telemetry.yaml up --build --wait` starts the pinned OTLP collector and routes traces from the API to its private HTTP receiver. The bundled collector writes trace counts to its logs for qualification. Configure your observability team's exporter and retention on production infrastructure. [What to watch](MAINTENANCE.md#what-to-watch) explains the health of the workers. Compose's restart policy applies after a process exits, not when a container turns unhealthy.

## Notes per schema revision

- **0024**: refuses to downgrade while project grants or managed memberships exist (see above).
- **0027–0031**: indexes, readable activity, invitations, self-review and comment authors. **0032**: completion-based repetition; template schedules stay separate.
- **0033**: checks the definition of both context indexes in the database before it drops the duplicate. If it stops there, compare the definitions before you retry.
- **0035–0038**: restricted Hermes queue, task mode, execution records and task types; see below.
- **0039**: a stored order for checklists and criteria, and the stored pause per worker lane. From this version on Gitea never finishes a task: closing an issue moves it to Verification.
- **0040**: reason and backoff of failed repository syncs, and fewer duplicate indexes. Deletes no data. The first start afterwards uses the new container limits and `HERMES_TYPED_HANDOFF_REQUIRED=true`: update the Hermes worker first, or set it to `false` for the time being. `scripts/backup.sh` now needs `gpg` and `BACKUP_PASSPHRASE_FILE` and refuses to run without them: adapt an existing cron job before you update the checkout (see [backup.cron.example](backup.cron.example)).

## Web build

The build checks two gzip budgets, for the entry with its static imports and for all JavaScript, and fails above them (`apps/web/scripts`). It writes deterministic gzip files next to the hashed scripts and styles. After a release, check that such a file is served over HTTPS with `Content-Encoding: gzip`, and that the API answers 401 without a token.

## PB-0903 — Task snapshot recovery drill

From apps/backend run `python -m pytest -q tests/test_transfer.py tests/test_roundtrip_rc.py tests/test_project_export.py`. In a disposable workspace, download the source snapshot and preview its unchanged text in an empty project. Compare the preview count, import twice and confirm that the second pass creates zero tasks. Compare both snapshots including prerequisite links, parent IDs, priorities, checklist state and criteria. The restored tasks start in backlog and require fresh verification.

The task snapshot endpoint returns HTTP 413 if the serialized document exceeds the import limit of 1,000,000 characters or the task limits. An administrator can use the full project archive for inspection. Use the database backup and restore drill for recovery of the complete deployment, including evidence history.

## PB-2001 - restricted Hermes queue

Upgrade through additive migration 0035 before enabling the worker. Use an isolated
Authentik provider with client_credentials only, bound to one service account.
Append its client ID to OIDC_DELEGATED_CLIENTS with label hermes and dedicated HTTPS issuer and JWKS URL.
Validate GET /api/v1/me before a human administrator registers the returned subject with
claim permission and explicit project_ids. No wildcard grants. Disable the agent to stop work.

Which tasks enter the Hermes queue depends on the worker's task mode (PB-2002), set per
worker under Project settings > Agents. "All tasks" (the default, also for workers registered
before migration 0036) takes every unassigned Ready or Backlog card plus cards assigned to
Hermes. "Only hermes-auto" takes cards assigned to Hermes and unassigned cards carrying the
hermes-auto label. Cards assigned to someone else are never taken. The queue follows board
order: Hermes' own In progress cards whose lease lapsed come first, then Ready and Backlog
top-down. A claim moves the card to In progress and assigns it to Hermes when unassigned, so
the board shows who is working on it. Claim before reading the work pack. Refresh the lease while
working. Submit a nonblank result as the handoff note. Handoff writes a local task
comment, moves the card to verification and releases the lease in one transaction.
On 409 discard stale results and re-read the queue after lease expiry. No done or
general task updates. Revoke the grant and remove the dedicated delegated client
before rolling back the application to a version without these restrictions.

## PB-2002 - Hermes task mode and board flow

Upgrade through additive migration 0036 (agent.task_mode, server default "all"). Rollback:
downgrade to 0035; workers then fall back to the PB-2001 label-only queue. A card left In
progress by a crashed worker returns to its queue after the lease expires; unassign it or move
it back to Ready to take it over.

## PB-2003 - Hermes finishes cards end to end

No migration. A Hermes worker may now, besides the queue and its lease, comment, tick checklist items, submit
evidence and read verification state on the card it holds a lease for, and read one queue across its projects
(`GET /workspaces/{wid}/agent-queue`). The work pack adds the project, linked repositories, parent and subtasks,
recent comments and the last review per criterion. New lease action `block` parks a card with a question
(Ready, still assigned to Hermes, blocker set); clearing the blocker returns it to the queue. After three claims
without a handoff the next claim parks the card the same way, so one failing card cannot starve the board. The
claim snapshot now covers only the instructions (title, description, column, parent, checklist wording, active
criteria, prerequisites); a changed task releases the lease at once and Hermes re-claims it, and heartbeat reports
new comments. A rejected review of evidence on a card assigned to Hermes moves it from Verification back to In
progress. The stdio bridge can fetch and renew a client_credentials token itself (`PROJECTBOARD_TOKEN_URL`,
`PROJECTBOARD_CLIENT_ID`, `PROJECTBOARD_TOKEN_USERNAME`, `PROJECTBOARD_TOKEN_PASSWORD_FILE`). Rollback: redeploy the previous image; no schema change.
