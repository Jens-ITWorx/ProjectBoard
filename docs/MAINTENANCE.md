# Maintenance

Scheduled PostgreSQL dumps and attachment backups, encrypted off-host copy, retention policy, documented restore drill. JSON/Markdown/YAML/CSV/ZIP export with manifest and schema version; exclude secrets. Structured logs, Prometheus metrics, job failures, integration status and webhook lag. Runbooks for database restore, token rotation, failed migration, queue recovery, stale leases and rollback. Notifications via in-app first, optional ntfy/Gotify/email/webhook. Recurring maintenance tasks. Track backlog age, throughput, blockers and release readiness without artificial quality score.

## PostgreSQL backup and recovery

Schedule the example in backup.cron.example as the authorized Compose operator. The backup script uses a private directory, verifies the dump manifest before publishing it, and applies retention to complete dump files after a successful new backup. Keep each dump and its SHA-256 file together. Configure and monitor encrypted off-host replication separately.

Run `sh scripts/restore-test.sh <dump> [expected workspace UUID]` against the Compose configuration. The rehearsal checks the SHA-256, starts a network-isolated PostgreSQL instance using the Compose database image, restores the dump and checks the migration and project/task tables. If supplied, it also verifies the workspace UUID exists in the restored data. Record the date, revisions, restore result and time.

For a real recovery, stop writes, preserve the current volume, restore a verified dump into an empty PostgreSQL instance and validate representative records before cutover. Keep credentials and user data out of CI logs, and retain the prior volume until rollback is no longer needed.
