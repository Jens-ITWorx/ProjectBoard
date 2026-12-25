# Maintenance

What the installation needs after it is running: backups that can be restored, a look at the workers, and room in the database. Exports of a single project are described in the [API reference](API.md#complete-project-archive); they do not replace a database backup.

## Backup

`scripts/backup.sh` writes an encrypted dump (`projectboard-<time>.dump.gpg`, AES-256 through GnuPG) with a SHA-256 file next to it. It checks that the dump can be decrypted and read before it publishes it, and then removes backups older than the retention.

| Variable | Meaning |
| --- | --- |
| `BACKUP_PASSPHRASE_FILE` | File with the passphrase, readable only by the operator. Keep a copy of the passphrase away from this host: without it no backup can be read |
| `BACKUP_DIR` | Target folder, default `./backups` |
| `BACKUP_RETENTION_DAYS` | Days to keep, default 14 |
| `BACKUP_ALLOW_PLAINTEXT=1` | Write an unencrypted dump. Only for a disposable stack; without this and without a passphrase file the script stops |

[backup.cron.example](backup.cron.example) runs it every night and checks the age of the newest backup every morning. `scripts/backup-age.sh` fails when there is no complete backup of the last `BACKUP_MAX_AGE_HOURS` (default 26) hours. Send that failure somewhere a person sees it; a backup job that silently stopped gives no error of its own. Copy the backup folder to another machine as well.

## Restore rehearsal

```sh
sh scripts/restore-test.sh <backup file> [workspace UUID that must be present]
```

It checks the SHA-256, decrypts, and restores into a temporary PostgreSQL without network access, using the database image of the stack. Owners and grants are restored too. Then it signs in as `projectboard_app`, the role that the API and the workers use, and confirms that this role can read and write every table but cannot create tables or change the migration state. It needs free disk space for the dump and the restored database. Nothing touches the running stack.

Rehearse with a real backup after every schema change and at least every quarter, and record the date, the file and the result.

For a real recovery, stop the API and the workers, keep the current volume, restore a verified dump into an empty PostgreSQL volume and check some known records before you switch over. Keep the old volume until rollback is no longer needed.

## What to watch

| Signal | Where | What it means |
| --- | --- | --- |
| Health of `integration-worker` | `docker compose ps` | Unhealthy without a heartbeat for some minutes, and also when an enabled integration ran before but has had no run for `PROJECTBOARD_INTEGRATION_STALE_AFTER` seconds (default 3600, minimum 900). The container log names the sources and counts, at most once an hour while nothing changes |
| `integration-health` | Integrations page, MCP, `GET /projects/{pid}/integration-health` | Read from recorded runs and events, not from the settings of the API. `attention` with `overdue: true` means that the runs stopped |
| `last_error`, `last_error_status`, `sync_failures`, `next_sync_at` | `GET /workspaces/{wid}/repositories` | Why a repository was not read, how many passes in a row read nothing and when the next attempt is |
| Backup age | `scripts/backup-age.sh` | No complete backup in the last 26 hours |

Docker marks a container unhealthy but does not restart it for that. The usual cause of overdue integrations is a missing settings file: check `INTEGRATION_ENV_FILE` and restart the API and the integration worker.

**Repositories that cannot be read.** While every request of a repository fails, the wait doubles from the normal interval to at most an hour, or at most 24 hours when the provider answers 401, 403, 404 or 410. A webhook, or refreshing the repository list in ProjectBoard, asks for a new attempt right away. Pull requests or releases that are switched off for a repository (404 while the repository itself is readable) count as empty. A repository that no project links to is not read.

The optional Rust repository worker has its own claim query. It neither writes these fields nor waits longer after failures.

## Retention

The journal keeps a copy of every commit, pull request, release and provider event that the workers read, and one row per integration run. In a busy installation these copies become far larger than the real data. Retention is **off by default**, also after an upgrade: turning it on deletes rows that already exist.

| Variable | Removes | Always keeps |
| --- | --- | --- |
| `PROJECTBOARD_CONTEXT_RETENTION_DAYS` | Journal copies of repository activity and provider events older than this many days | Everything about tasks, comments, plans, checklists and verification; the newest journal row of every project; the source rows in `repository_activity` and `ecosystem_event` |
| `PROJECTBOARD_SYNC_RUN_RETENTION_DAYS` | Integration runs older than this many days | The newest run per integration and result, which health is read from |

The integration worker removes at most 20 batches of 5,000 rows per pass, each in its own transaction, once a minute while there is a backlog and otherwise once an hour. A value that is not a whole number of days deletes nothing and logs an error.

Before you turn it on for the first time:

1. Make a backup and rehearse the restore. The deleted rows cannot be brought back in another way.
2. Count what would go: `SELECT entity, count(*) FROM context_change WHERE entity IN ('repository_activity', 'ecosystem_event') AND recorded_at < now() - interval '90 days' GROUP BY entity;`
3. Decide on the number of days, set the variable and recreate the integration worker.

Deleted rows free space inside the table for new rows; the files do not shrink by themselves. To give the space back to the disk, run `VACUUM FULL context_change` in a maintenance window: it locks the table and needs free space for a complete copy.

## Images and packages

Rebuild regularly with `docker compose build --pull --no-cache`, also without a code change: security updates of Alpine arrive through `apk upgrade` at build time. Python and npm packages change only through their lock files. CI scans both.
