#!/bin/sh
set -eu
umask 077

dir="${BACKUP_DIR:-./backups}"
days="${BACKUP_RETENTION_DAYS:-14}"
case "$days" in ''|0*|*[!0-9]*) echo "BACKUP_RETENTION_DAYS must be a positive integer" >&2; exit 2;; esac
mkdir -p "$dir"
staging=$(mktemp -d "$dir/.projectboard-XXXXXXXX")
trap 'rm -rf -- "$staging"' EXIT
trap 'exit 1' HUP INT TERM
name="projectboard-$(date -u +%Y%m%dT%H%M%SZ)-${staging##*-}.dump"

docker compose exec -T db pg_dump -U projectboard -d projectboard -Fc > "$staging/$name"
test -s "$staging/$name"
docker compose exec -T db pg_restore --list < "$staging/$name" >/dev/null
(cd "$staging" && sha256sum "$name" > "$name.sha256")
mv "$staging/$name.sha256" "$dir/$name.sha256"
mv "$staging/$name" "$dir/$name"
find "$dir" -maxdepth 1 -type f -name 'projectboard-*.dump' -mtime "+$((days - 1))" \
    -exec sh -c 'for f do rm -f -- "$f" "$f.sha256" || exit; done' sh {} +
printf '%s\n' "$dir/$name"
