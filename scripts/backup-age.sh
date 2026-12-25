#!/bin/sh
# Fails when there is no complete backup of the last BACKUP_MAX_AGE_HOURS hours. Run it from monitoring or cron:
# a backup job that stops running gives no error by itself.
set -eu
dir="${BACKUP_DIR:-./backups}"
hours="${BACKUP_MAX_AGE_HOURS:-26}"
case "$hours" in ''|0*|*[!0-9]*) echo "BACKUP_MAX_AGE_HOURS must be a positive integer" >&2; exit 2;; esac
test -d "$dir" || { echo "Backup folder not found" >&2; exit 1; }
newest=$(find "$dir" -maxdepth 1 -type f \( -name 'projectboard-*.dump' -o -name 'projectboard-*.dump.gpg' \) \
    -size +0 -mmin "-$((hours * 60))" | sort | tail -n 1)
test -n "$newest" || { echo "No backup in the last $hours hours" >&2; exit 1; }
test -s "$newest.sha256" || { echo "The newest backup has no checksum" >&2; exit 1; }
printf 'Newest backup: %s\n' "${newest##*/}"
