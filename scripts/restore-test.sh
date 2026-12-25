#!/bin/sh
# Restore a backup into a throwaway PostgreSQL and use it as the application does (docs/MAINTENANCE.md).
#   restore-test.sh <backup file> [workspace id that must be present]
# An encrypted backup (*.gpg) needs BACKUP_PASSPHRASE_FILE.
set -eu
file="${1:?Specify backup file}"
expected_workspace="${2:-}"
expected=$(cut -d ' ' -f 1 < "$file.sha256")
actual=$(sha256sum < "$file")
test "${actual%% *}" = "$expected" || { echo "Backup checksum mismatch" >&2; exit 1; }
image=$(docker compose config --images db)

home=
cleanup() {
    if [ -n "$home" ]; then
        gpgconf --homedir "$home" --kill all >/dev/null 2>&1 || :
        rm -rf -- "$home"
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
case "$file" in
    *.gpg)
        test -s "${BACKUP_PASSPHRASE_FILE:?Set BACKUP_PASSPHRASE_FILE to read an encrypted backup}"
        home=$(mktemp -d)
        ;;
esac
read_backup() {
    if [ -n "$home" ]; then
        gpg --homedir "$home" --batch --quiet --no-tty --pinentry-mode loopback \
            --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$file"
    else
        cat "$file"
    fi
}

rehearsal=$(cat <<'REHEARSAL'
dir=$(mktemp -d)
cat > "$dir/dump"
initdb -D "$dir/data" -U postgres --auth-local=trust --auth-host=reject >/dev/null
pg_ctl -D "$dir/data" -o "-c listen_addresses= -k $dir" -w start >/dev/null
trap 'pg_ctl -D "$dir/data" -m fast -w stop >/dev/null' EXIT
export PGHOST="$dir" PGUSER=postgres PGOPTIONS="--client-min-messages=warning"
query() { psql -X -d rehearsal -v ON_ERROR_STOP=1 -At "$@"; }

# Roles are not part of a database dump. Create the ones it names, so owners and grants are restored as they were.
pg_restore --schema-only -f "$dir/schema.sql" "$dir/dump"
sed -nE -e 's/^ALTER .* OWNER TO "?([A-Za-z0-9_-]+)"?;$/\1/p' \
    -e 's/^(GRANT|REVOKE) .* (TO|FROM) "?([A-Za-z0-9_-]+)"?( WITH GRANT OPTION)?;$/\3/p' "$dir/schema.sql" |
    sort -u | grep -vixE 'public|postgres|pg_.*' > "$dir/roles"
while IFS= read -r role; do
    psql -X -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE ROLE \"$role\" LOGIN"
done < "$dir/roles"
createdb rehearsal
pg_restore --exit-on-error -d rehearsal "$dir/dump"

version=$(query -c "SELECT version_num FROM alembic_version")
test -n "$version"
printf "Restored migration %s\n" "$version"
query -c "SELECT 'projects ' || count(*) FROM project; SELECT 'tasks ' || count(*) FROM task;"
if [ -n "$1" ]; then
    query -c "SELECT id::text FROM workspace" | grep -Fx -- "$1" >/dev/null
fi

# The application signs in as projectboard_app: it must read and write every table, and nothing beyond that.
grep -qx projectboard_app "$dir/roles" || { echo "The backup has no grants for projectboard_app" >&2; exit 1; }
export PGUSER=projectboard_app
missing=$(query -c "SELECT string_agg(relname, ',') FROM pg_class
    WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p') AND relname <> 'alembic_version'
      AND NOT (has_table_privilege(oid, 'SELECT') AND has_table_privilege(oid, 'INSERT')
           AND has_table_privilege(oid, 'UPDATE') AND has_table_privilege(oid, 'DELETE'))")
test -z "$missing" || { echo "projectboard_app cannot use: $missing" >&2; exit 1; }
query -q -c "BEGIN" -c "INSERT INTO workspace (id, name) VALUES (gen_random_uuid(), 'Restore check')" \
    -c "UPDATE workspace SET name = name" -c "ROLLBACK" >/dev/null
extra=$(query -c "SELECT has_schema_privilege('public', 'CREATE') OR has_table_privilege('alembic_version', 'UPDATE')")
test "$extra" = f || { echo "projectboard_app has more rights than it should" >&2; exit 1; }
echo "Application role can read and write the restored database"
REHEARSAL
)

# No network and no published port; the container and its data disappear afterwards.
read_backup | MSYS_NO_PATHCONV=1 docker run --rm -i --network none --user postgres --entrypoint sh "$image" \
    -eu -c "$rehearsal" restore "$expected_workspace"
