# Deployment

Use Docker Compose v2.24 or newer. A deployment needs a persistent PostgreSQL volume, an HTTPS reverse proxy, and an OIDC issuer. Only the web service publishes a host port, bound to loopback by default. Keep the API, database, worker services and collector private. When the reverse proxy runs on another host, explicitly restrict the web ingress to the proxy before making it reachable. Preserve the request Host and secure the external origin with TLS.

## Configuration and installation

1. Copy `.env.example` to `.env` and restrict file access to the deployment operator. Choose a free `PROJECTBOARD_PORT` and set `POSTGRES_PASSWORD` and the matching percent-encoded `DATABASE_URL`. Set a separate `POSTGRES_RUNTIME_PASSWORD` of at least 20 characters and put its percent-encoded value in `RUNTIME_DATABASE_URL` with the `projectboard_app` role. The migration service creates this role and manages schema changes. The API and workers use only the application credentials.
2. Configure a public Authentik authorization code client with PKCE and an exact redirect URI such as `https://<projectboard-origin>/`. On Authentik 2026.11 explicitly enable the `authorization_code` grant for the provider. Set `OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE` and `OIDC_CLIENT_ID`. Verify the access token issuer, audience and subject with the staging tenant. The frontend configuration is compiled into the web build.
3. Run `docker compose config --quiet` and `docker compose up --build --wait`. Confirm that `migrate` exited successfully and API and worker health checks pass. Provision the first workspace with `docker compose exec api python -m projectboard.provision '<workspace>' '<verified subject>'`.
4. Access the web app through the final HTTPS origin. Confirm sign-in, a persisted task edit, and logged-out access denial. Add `--profile repository-sync` when repository reconciliation is configured. Keep provider credentials in restricted operator configuration.
5. On Unraid, use the repository's `compose.yaml` as the stack template and add `compose.telemetry.yaml` when testing or collecting OTLP traces. Give the stack a dedicated Compose project name so its PostgreSQL named volume stays isolated. Keep the source and its restricted environment in an operator-managed app directory. The application requires no Docker socket mount.

## Upgrades and rollback

Set the application database variables before upgrading an earlier Compose deployment. Before upgrading, keep the exact previous revision and images, run a verified backup and record the current Alembic revision. Qualify new images using a separate Compose project. After changing code, run `docker compose up --build --wait` and recheck health and migrations. If an upgrade fails after a schema change, restore the pre-upgrade backup into a fresh volume using the previous release before directing traffic to it.

After enabling scoped agent grants, keep the runtime and authorization schema on compatible versions. Migration `0024` refuses to downgrade while project grants or managed memberships are present. Use the pre-upgrade backup for a rollback so that an older runtime cannot expose a wider workspace to a restricted agent.

The pinned PostgreSQL runtime uses Alpine. For a database initialized with the earlier Debian image, take a logical dump using the old stack and restore it into a fresh Alpine PostgreSQL volume before cutover. Keep the old volume available for rollback. Validate the restored schema, queries and workspace counts before accepting writes to the new database.

## Metrics, traces and workers

Scrape `/metrics` on the private API network. The optional Compose overlay `docker compose -f compose.yaml -f compose.telemetry.yaml up --build --wait` starts the pinned OTLP collector and routes traces from the API to its private HTTP receiver. The bundled collector writes trace counts to its logs for qualification. Configure your observability team's exporter and retention on production infrastructure. Inspect worker logs, database connectivity and provider status when a worker heartbeat becomes stale. A Docker health status is a monitoring signal. Compose's restart policy applies after the worker process exits.
