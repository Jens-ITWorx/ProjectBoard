# Integrations

ProjectBoard consumes provider data and records links, evidence and proposals. Git owns code and CI, RepoPulse owns findings, ProjectBrain owns execution, and ServiceMap owns monitoring.

## Repository providers

Set `GITEA_BASE_URL` to the trusted HTTPS origin and grant `GITEA_TOKEN` read access only to the intended repositories. Set `GITEA_OPERATOR_SUBJECTS` to the explicit OIDC subjects allowed to discover repositories or request provider attestation. Those subjects also need the appropriate ProjectBoard workspace role. Configure `GITHUB_TOKEN` only when GitHub is used. Use the repository-sync Compose profile to reconcile linked repositories. Keep provider URL and credentials in operator-managed configuration.

For Gitea webhooks, configure its webhook to POST to `/api/v1/webhooks/gitea` with `GITEA_WEBHOOK_SECRET`. The app checks the signature and delivery ID before enqueuing a linked repository. Verify that a real signed provider delivery is accepted and moves to processed after the worker runs. An authenticated Git read alone establishes connectivity and scope.

The worker schedules the oldest due repository first. Each turn reads the newest commits, PRs and releases and at most one extra page per kind. Commit backfill and catch-up are pinned to immutable SHAs and resume from PostgreSQL after a restart. PRs and releases are refreshed on the first page every turn, and older pages are revisited because their state can change. A commit catch-up takes precedence over historical backfill for that repository. A failed provider request is retried on a later turn. While nothing of a repository can be read, the wait gets longer, and `last_error`, `last_error_status`, `sync_failures` and `next_sync_at` in `GET /workspaces/{wid}/repositories` say why and until when; see [Maintenance](MAINTENANCE.md#what-to-watch). Pull requests or releases that are switched off in the repository count as empty. Only repositories that are linked to a project are read.

`GITEA_SYNC_INTERVAL` is the minimum time between attempts per repository, with a default of 300 seconds. A healthy worker heartbeat confirms that the loop is running. To verify freshness, inspect `repository.synced_at`. An empty timestamp means the first successful recent-data pass is pending. A populated timestamp confirms that recent metadata and any commit catch-up reached the observed head at that time. Historical backfill can still be in progress. Inspect `repository.sync_checkpoint` to see which pages remain. Verify after a worker restart that a large repository advances its saved page while a small repository reaches its current head.

## Task and issue sync with Gitea

A project can keep its tasks in two-way sync with the issues of one linked Gitea repository. A task gets an issue, and a new issue in that repository becomes a task. The title, description, status and checklist stay the same on both sides. A repository syncs issues for at most one project.

### Set up

1. Create a Gitea bot account with collaborator access only to the repositories that sync. Give it an access token with the `write:issue` scope and set it as `GITEA_ISSUE_TOKEN` for the repository worker. Set `GITEA_ISSUE_BOT` to the login of that account: hidden markers count only when it wrote them, and a token with only this scope cannot look up its own login. This token is separate from the read-only `GITEA_TOKEN`. The worker never uses `GITEA_ISSUE_TOKEN` for anything other than issues, labels and issue comments on linked repositories of the configured `GITEA_BASE_URL`.
2. Run the worker with the `repository-sync` Compose profile. `GITEA_ISSUE_SYNC_INTERVAL` sets the minimum time between passes per project. The default is 60 seconds and the minimum is 30.
3. Link the repository to the project. Then a human owner or administrator enables sync under **Repositories → Gitea issue sync**, or with `PUT /api/v1/projects/{id}/issue-sync` and body `{"repository_id": "<uuid>"}`. `DELETE` disables sync, and unlinking the repository disables it too. `GET` shows the latest pass, link counts and failing tasks.
4. Add `Issues` and `Issue Comment` to the Gitea webhook events, next to Push and Pull Request. A signed `issues` delivery makes that project's next pass due at once. The worker re-reads the issues from Gitea and does not trust the webhook payload. Without the webhook, polling within the interval picks up changes.

### Mapping

| ProjectBoard | Gitea issue |
| --- | --- |
| Title | Title (Gitea limits titles to 255 characters) |
| Description | Issue text outside the managed blocks |
| Checklist | Task list between `<!-- projectboard:checklist -->` markers. An item is matched by its title, so it keeps its identity when lines move; a changed title in the same place is a rename. |
| Status | One label `status/inbox` … `status/cancelled`, which the worker creates when missing. Done and Cancelled close the issue, Inbox to In progress keep it open. |
| Task identity | A hidden `<!-- projectboard:task <uuid> -->` marker and the task key at the end of the issue text |
| Comments | Both ways. ProjectBoard comments are posted on the issue with a hidden marker. Gitea comments become task comments with author `gitea` and the Gitea login, and edits in Gitea update them. Deleting a comment in Gitea does not remove it in ProjectBoard. |

Gitea never finishes a task. Closing an issue, also through a merge, or setting `status/done` or `status/cancelled` moves the task to Verification, and the issue stays closed until a person decides in ProjectBoard. Reopening a Done or Cancelled issue moves the task to Backlog. Setting a `status/...` label sets that status under the same gates. A refused status is corrected on the issue during the next pass. Changes from Gitea do not wait for task leases; an agent holding a lease sees them in `project_changes` and its next work pack.

### First pass, echoes and duplicates

- The first pass after enabling sync gives every open task an issue and imports every open issue without a marker as an Inbox task. Closed issues are not imported. Existing tasks and issues that describe the same work are not merged automatically.
- Every link stores the state that both sides last agreed on. A pass compares each field of the task and the issue against that snapshot and copies only real changes, so the worker's own writes never return as changes.
- When the same field changed on both sides, ProjectBoard wins. The link records the conflict, and the project journal gets an `issue_sync_conflict` entry with the overwritten Gitea values.
- The link is reserved in PostgreSQL before an issue is created. After a crash the worker searches for the task marker instead of creating a second issue. Unique constraints on the link and on `gitea:<repo-id>#<number>` import keys prevent duplicates.
- PostgreSQL journal triggers report task and checklist changes, so REST, MCP and UI edits all reach Gitea without extra calls.
- A deleted issue leaves its link in the error state; the task is not recreated in Gitea.

## CI evidence

Set `VERIFICATION_CI_REPOSITORY_CONTEXTS` to a JSON object keyed by lowercase provider and repository, for example `{"gitea:owner/repository":["Foundation tests / backend (pull_request)"]}`. Use the real context names required by repository protection. A configured policy requires a matching entry for each attested repository. Deployments without a repository policy can use the existing global `VERIFICATION_REQUIRED_CI_CONTEXTS` setting. An empty set of required contexts cannot attest CI.

To qualify the policy, use full commit SHAs from a successful and failed run on the linked repository. ProjectBoard checks the combined status and the latest result for each required context. Success creates provider-verified evidence that still goes through independent review. Failed, pending or missing checks do not create evidence.


## Native provider sync

An owner or administrator enables a provider in the project's Integrations section. Use its generated integration UUID without hyphens, uppercased, in the variable names below. Put the variables in a restricted file outside version control and, in production, outside the release folder. `INTEGRATION_ENV_FILE` is its path (default `./integration-secrets.env`), and `compose.production.yaml` refuses to start without it. Recreate the API and integration worker after changes.

- `PROJECTBOARD_INTEGRATION_<ID>_URL` is the provider's approved HTTPS origin.
- `PROJECTBOARD_INTEGRATION_<ID>_TARGET` is the provider's repository, service or project identifier. ModelForge uses a fixed readiness endpoint.
- `PROJECTBOARD_INTEGRATION_<ID>_TOKEN` is a scoped read credential when required.
- `PROJECTBOARD_INTEGRATION_<ID>_CA_FILE` points to the trusted PEM CA bundle for a private HTTPS endpoint. Mount it read-only in the API and worker wherever the integration is enabled.
- `PROJECTBOARD_INTEGRATION_<ID>_USERNAME` and `PROJECTBOARD_INTEGRATION_<ID>_PASSWORD` configure a ProjectBrain service account for deployments that authenticate evidence reads with a session cookie. Grant the account read access to the configured project. For RepoPulse, the same variables configure an HTTPS reverse proxy's HTTP Basic read account. Leave `_TOKEN` unset when using RepoPulse Basic authentication.
- `PROJECTBOARD_INTEGRATION_SECRET_<ID>` protects direct event ingestion with an independent secret of at least 32 characters. Keep push signing separate from the provider's read token.

| Source | Read exercised by the adapter |
| --- | --- |
| RepoPulse | Recent repository scan and scan findings |
| ProjectBrain | Project evidence collection |
| ServiceMap | Events filtered by service ID |
| ModelForge | Control plane readiness |

For staging acceptance, use representative authorized records, execute Sync, and check the history for success. Confirm the worker processed the event, repeat the read to check deduplication, and verify that an operator controls approval before a finding or incident becomes a task. Record provider, revision, outcome and event counts. Never export provider authentication headers, API keys, or imported evidence contents to CI logs.

### Provider status for assistants and operators

Use the project UI or MCP `integration_health` to distinguish a disabled provider, missing configuration, a provider waiting for its first observation, a recorded success and a failure requiring attention. The status comes from recorded runs and events, so it is also right when the API does not have the settings that the worker uses. `overdue: true` with state `attention` means that an enabled integration ran before but has had no run for `PROJECTBOARD_INTEGRATION_STALE_AFTER` seconds; the integration worker is then unhealthy too. A successful scoped sync may return zero records. Inspect its timestamp and accepted count before reporting current evidence. Configure the approved upstream target and credential separately for each production project. ModelForge uses a fixed readiness path and needs no target identifier.


## Recover a failed sync

Check the configured TLS origin, credential scope and target identifier in the secret store. Consult the integration's latest sync history and worker health before retrying. Use the project integration UI to replay a failed signed event after fixing its cause. Replaying a failed event does not require the external provider to repeat a delivery.
