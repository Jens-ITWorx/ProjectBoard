#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."
case "${1:-}" in
  "") scan_images=0 ;;
  --scan-images) scan_images=1 ;;
  *) exit 2 ;;
esac
docker compose version
docker info --format 'Docker server {{.ServerVersion}}'
work=$(mktemp -d)
export COMPOSE_PROJECT_NAME="pb-gate-$$-$RANDOM"
export COMPOSE_FILE=compose.yaml:compose.telemetry.yaml
export COMPOSE_PROFILES=repository-sync
export PROJECTBOARD_PORT=0
export POSTGRES_PASSWORD="$(openssl rand -hex 18)"
export DATABASE_URL="postgresql+psycopg://projectboard:$POSTGRES_PASSWORD@db:5432/projectboard"
export POSTGRES_RUNTIME_PASSWORD="$(openssl rand -hex 24)"
export RUNTIME_DATABASE_URL="postgresql+psycopg://projectboard_app:$POSTGRES_RUNTIME_PASSWORD@db:5432/projectboard"
export OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318
export OIDC_ISSUER= OIDC_JWKS_URL= OIDC_AUDIENCE= OIDC_CLIENT_ID=
export GITEA_BASE_URL="" GITEA_TOKEN="" GITHUB_TOKEN=""
export GITEA_WEBHOOK_SECRET=""

export GITEA_OPERATOR_SUBJECTS=""
export BACKUP_DIR="$work/backups" BACKUP_RETENTION_DAYS=14
case "$(uname -s)" in MINGW*|MSYS*) export COMPOSE_PATH_SEPARATOR=: MSYS_NO_PATHCONV=1;; esac
if [ -f integration-secrets.env ]; then
  echo "Use a clean checkout for Compose qualification" >&2
  exit 1
fi

cleanup() {
  result=$?
  trap - EXIT
  if ((result)); then
    docker compose ps --all || true
    docker compose logs --tail 30 web api migrate repository-worker integration-worker collector || true
  fi
  docker compose down --volumes --remove-orphans || result=1
  rm -r -- "$work"
  exit "$result"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

docker compose run --build --rm --no-deps collector validate --config=/etc/otelcol/config.yaml
docker compose up --build --wait --wait-timeout 180
url="http://$(docker compose port web 8080)"
# Container health can precede readiness of Docker's published loopback port.
# Retry initial transport failures before checking the response from nginx.
for attempt in $(seq 1 10); do
  if curl -fsS --connect-timeout 2 --max-time 5 "$url/" > "$work/index.html"; then break; fi
  if ((attempt == 10)); then exit 1; fi
  sleep 1
done
grep -q '<title>ProjectBoard</title>' "$work/index.html"
curl -sS --max-time 5 -w '\n%{http_code}\n' "$url/api/v1/workspaces" > "$work/anonymous-response"
test "$(tail -n 1 "$work/anonymous-response")" = 401
test "$(docker compose exec -T api id -u | tr -d '\r')" = 10001

docker compose exec -T api python -c '
from sqlalchemy import text
from projectboard.database import session_factory
with session_factory()() as db:
    row = db.execute(text("""
        SELECT current_user, has_schema_privilege(current_user, :schema, :creation),
            has_table_privilege(current_user, :version, :update)
    """), {"schema": "public", "creation": "CREATE", "version": "alembic_version", "update": "UPDATE"}).one()
    assert tuple(row) == ("projectboard_app", False, False), row
'

for attempt in $(seq 1 25); do
  docker compose logs --no-color collector > "$work/collector.log"
  if grep -Eq 'Traces.*"spans": [1-9]' "$work/collector.log"; then break; fi
  sleep 1
done
grep -E 'Traces.*"spans": [1-9]' "$work/collector.log"

workspace=$(docker compose exec -T api python -m projectboard.provision 'Recovery fixture' recovery-fixture | tr -d '\r')
mkdir -p "$BACKUP_DIR"
touch -t 200001010000 "$BACKUP_DIR/projectboard-expired.dump" "$BACKUP_DIR/projectboard-expired.dump.sha256"
touch -t 200001010000 "$BACKUP_DIR/keep.txt"
dump=$(sh scripts/backup.sh)
test ! -e "$BACKUP_DIR/projectboard-expired.dump"
test ! -e "$BACKUP_DIR/projectboard-expired.dump.sha256"
test -e "$BACKUP_DIR/keep.txt"
sh scripts/restore-test.sh "$dump" "$workspace"

docker compose stop --timeout 20 integration-worker repository-worker
for service in integration-worker repository-worker; do
  id=$(docker compose ps -aq "$service")
  test "$(docker inspect --format '{{.State.ExitCode}}' "$id")" = 0
done
if ((scan_images)); then
  images=$(docker compose config --images api web db collector)
  while IFS= read -r image; do
    trivy image --scanners vuln --severity HIGH,CRITICAL --exit-code 1 --no-progress "$image"
  done <<< "$images"
fi
printf 'Compose, workers, OTLP and backup/restore passed on %s\n' "$(git rev-parse HEAD)"
