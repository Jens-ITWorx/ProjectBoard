#!/bin/sh
# Encrypted PostgreSQL backup with a checksum and retention (docs/MAINTENANCE.md).
#   BACKUP_PASSPHRASE_FILE    file with the passphrase; keep a copy outside this host, or no backup can be read
#   BACKUP_ALLOW_PLAINTEXT=1  only for a disposable stack without real data
#   BACKUP_DIR, BACKUP_RETENTION_DAYS
set -eu
umask 077

dir="${BACKUP_DIR:-./backups}"
days="${BACKUP_RETENTION_DAYS:-14}"
key="${BACKUP_PASSPHRASE_FILE:-}"
case "$days" in ''|0*|*[!0-9]*) echo "BACKUP_RETENTION_DAYS must be a positive integer" >&2; exit 2;; esac
suffix=dump.gpg
if [ -n "$key" ]; then
    test -s "$key" || { echo "BACKUP_PASSPHRASE_FILE is missing or empty" >&2; exit 2; }
    command -v gpg >/dev/null || { echo "gpg is required for an encrypted backup" >&2; exit 2; }
elif [ "${BACKUP_ALLOW_PLAINTEXT:-0}" = 1 ]; then
    suffix=dump
else
    echo "Set BACKUP_PASSPHRASE_FILE; a dump holds every task, comment and evidence record" >&2
    exit 2
fi

mkdir -p "$dir"
staging=$(mktemp -d "$dir/.projectboard-XXXXXXXX")
home=
cleanup() {
    if [ -n "$home" ]; then
        gpgconf --homedir "$home" --kill all >/dev/null 2>&1 || :
        rm -rf -- "$home"
    fi
    rm -rf -- "$staging"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
name="projectboard-$(date -u +%Y%m%dT%H%M%SZ)-${staging##*-}.$suffix"

crypt() {
    gpg --homedir "$home" --batch --quiet --no-tty --pinentry-mode loopback --passphrase-file "$key" "$@"
}
dump() {
    # A pipe hides this exit status, so a failure leaves a marker.
    docker compose exec -T db pg_dump -U projectboard -d projectboard -Fc || : > "$staging/failed"
}

if [ -n "$key" ]; then
    # Not under BACKUP_DIR: gpg puts a socket here, and a socket path may have at most 107 characters.
    home=$(mktemp -d)
    dump | crypt --symmetric --cipher-algo AES256 --output "$staging/$name"
else
    dump > "$staging/$name"
fi
test ! -e "$staging/failed" || { echo "pg_dump failed" >&2; exit 1; }
test -s "$staging/$name"
# Read it back the way a restore would. pg_restore stops reading after the table of contents.
if [ -n "$key" ]; then crypt --decrypt "$staging/$name" 2>/dev/null; else cat "$staging/$name"; fi |
    docker compose exec -T db pg_restore --list >/dev/null
(cd "$staging" && sha256sum "$name" > "$name.sha256")
mv "$staging/$name.sha256" "$dir/$name.sha256"
mv "$staging/$name" "$dir/$name"
find "$dir" -maxdepth 1 -type f \( -name 'projectboard-*.dump' -o -name 'projectboard-*.dump.gpg' \) \
    -mtime "+$((days - 1))" -exec sh -c 'for f do rm -f -- "$f" "$f.sha256" || exit; done' sh {} +
printf '%s\n' "$dir/$name"
