#!/bin/sh
set -eu
file="${1:?Specify backup file}"
expected_workspace="${2:-}"
dir=$(dirname -- "$file")
name=$(basename -- "$file")
expected=$(cut -d ' ' -f 1 < "$file.sha256")
actual=$(sha256sum < "$file")
test "${actual%% *}" = "$expected" || { echo "Backup checksum mismatch" >&2; exit 1; }
image=$(docker compose config --images db)

# Restore into a fresh PostgreSQL instance on a private Unix socket.
MSYS_NO_PATHCONV=1 docker run --rm -i --network none --user postgres --entrypoint sh "$image" -eu -c '
    dir=$(mktemp -d)
    initdb -D "$dir/data" --auth-local=trust --auth-host=reject >/dev/null
    pg_ctl -D "$dir/data" -o "-c listen_addresses= -k $dir" -w start >/dev/null
    trap "pg_ctl -D \"$dir/data\" -m fast -w stop >/dev/null" EXIT
    export PGHOST="$dir"
    createdb rehearsal
    pg_restore --exit-on-error --no-owner --no-acl -d rehearsal
    version=$(psql -d rehearsal -v ON_ERROR_STOP=1 -Atc "SELECT version_num FROM alembic_version")
    test -n "$version"
    printf "Restored migration %s\n" "$version"
    psql -d rehearsal -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM project; SELECT count(*) FROM task;"
    if [ -n "$1" ]; then
        ids=$(psql -d rehearsal -v ON_ERROR_STOP=1 -Atc "SELECT id::text FROM workspace")
        printf "%s\n" "$ids" | grep -Fx -- "$1" >/dev/null
    fi
' restore "$expected_workspace" < "$dir/$name"
