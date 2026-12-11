#!/bin/bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root/apps/backend"
: "${TEST_DATABASE_URL:?Provide a disposable, empty PostgreSQL database}"
export DATABASE_URL="$TEST_DATABASE_URL"
export OIDC_ISSUER=http://127.0.0.1:4190
export OIDC_JWKS_URL="$OIDC_ISSUER/jwks"
export OIDC_AUDIENCE=projectboard-test
export VITE_OIDC_ISSUER="$OIDC_ISSUER"
export VITE_OIDC_CLIENT_ID="$OIDC_AUDIENCE"
export PROJECTBOARD_BROWSER_MODE=authenticated
export PROJECTBOARD_API_PROXY=http://127.0.0.1:4191
logdir=$(mktemp -d)
pids=()
cleanup() {
  result=$?
  trap - EXIT
  if (("${#pids[@]}")); then
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
  fi
  if ((result)); then
    cat "$logdir/"*.log 2>/dev/null || true
  fi
  rm -r -- "$logdir"
  exit "$result"
}
trap cleanup EXIT

python - <<'PY'
import os
from sqlalchemy import create_engine, inspect
with create_engine(os.environ["DATABASE_URL"]).connect() as con:
    assert not set(inspect(con).get_table_names()), "Browser rehearsal requires a fresh database"
PY
alembic upgrade head
python -m projectboard.provision 'Browser test workspace' browser-fixture
uvicorn oidc_fixture:app --app-dir tests --host 127.0.0.1 --port 4190 --no-access-log >"$logdir/issuer.log" 2>&1 &
pids+=("$!")
uvicorn projectboard.main:app --host 127.0.0.1 --port 4191 --no-access-log >"$logdir/api.log" 2>&1 &
pids+=("$!")

cd "$root/apps/web"
npm run build
node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4174 --strictPort >"$logdir/web.log" 2>&1 &
pids+=("$!")
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS "$OIDC_JWKS_URL" >/dev/null
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS "$PROJECTBOARD_API_PROXY/health/ready" >/dev/null
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:4174 >/dev/null
npm run test:browser -- authenticated.spec.ts
