# Security

People sign in with OpenID Connect (tested with Authentik); agents use tokens of their own OAuth clients. ProjectBoard stores no passwords and sets no session cookies: every request carries a bearer token whose signature, issuer, audience and expiry are checked. What this means in practice:

- **Authorization** is checked per workspace and, for agents, per project grant on every REST route. The MCP server calls the same REST API with the caller's own token.
- **Credentials** for Git providers and integrations live only in the environment of the services that need them (`.env` and the file named by `INTEGRATION_ENV_FILE`). They are not stored in the database, so there is nothing there to encrypt; protect those files and their backups. Error messages, logs and sync status never contain provider responses, URLs or tokens.
- **Backups** hold everything people wrote. `scripts/backup.sh` encrypts them and refuses to write plain text unless asked to.
- **Outgoing requests** go only to origins an operator configured, over HTTPS, without following redirects.
- **Webhooks** are accepted only with a valid signature and are deduplicated by delivery ID. Their content only triggers a fresh read from the provider.
- **Browser**: Markdown is rendered without HTML, the content security policy allows only the app and the identity provider, and there is no CORS access for other origins. There are no file uploads.
- **Limits**: requests per minute are limited per token and per visitor address, with a separate budget for signed webhooks, so one caller cannot use up another's. An agent can propose a limited number of tasks per 24 hours. Imports, provider responses and exports have a maximum size.
- **HTTPS**: `Strict-Transport-Security` is sent when the TLS proxy reports `X-Forwarded-Proto: https`. See [the reverse proxy](DEPLOYMENT.md#reverse-proxy).
- **Audience**: `OIDC_AUTHORIZED_PARTIES` optionally limits people's sign-in to named client IDs. ID, refresh and logout tokens are never accepted as a credential.
- **History**: changes are journaled with the subject that made them.
- **Containers** run as non-root users without capabilities, with a read-only root filesystem, `no-new-privileges`, memory and process limits and rotated logs. Only the web service publishes a port, on loopback.

All services of the stack share one Compose network. Separate networks would keep the web container away from the database, but the reverse proxy, a remote MCP endpoint and external sync services of an existing installation rely on the shared one, so splitting it is a deployment decision and not a default.

## Members and invitations (PB-1402)
- Membership changes need owner or admin and a human caller; owner changes need an owner; the last owner cannot be demoted or removed (workspace row locked during changes).
- Invitation tokens are 256-bit random values. Only their SHA-256 is stored; the token is shown once to its creator, travels in request bodies, and the link puts it after `#` (`/invite#…`), so neither nginx nor the API access log records it. Links expire (default 7 days, at most 30), are single-use and can be revoked; invalid links all get the same 404.

## Independent review and single-person workspaces (PB-1403)
- Evidence is reviewed by a human owner or admin other than the submitter. Only when no such person exists (agents, members and viewers do not count) may the submitter review it, with a written note; the review is stored and shown as self-confirmed, so reports can tell it apart. Adding a second owner or admin restores the independence rule immediately.

## What agents may not do

An agent works on one leased task and hands it over; people decide the rest. Also while it holds the lease, an agent

- moves a task only to In progress or Verification, never to Done or Cancelled;
- cannot change relations or blockers through the relations endpoint, reword a checklist item or delete one. It may add items and tick them;
- cannot link a repository to a project. Only a human owner or admin can, because a link lets agents read that code with the server's token;
- reads code only from linked repositories, and never files that usually hold credentials. Every part of the path is judged: folders such as `secrets`, `.ssh` or `.aws`, files such as `.env`, `.npmrc`, `*.pem` or `*.tfvars`, and names with words such as `token` or `password` unless the file is source code.

An owner or admin can end an agent's lease at once. Withdrawing a grant ends the leases it covered. An owner or admin cannot be registered as an agent. A delegated client counts as the person behind it when evidence needs an independent review.

## Verified release controls

The API verifies access token signatures with the configured JWKS, issuer and audience. Tenant checks are performed in the domain routes and cover both resources in a task relationship. The tests exercise unauthorized reads, writes and attempts to reference a task in another workspace. The background services use a separate PostgreSQL application role. Only the migration service receives administration credentials.

The repository uses dependency locks and digest-pinned base images, and applies the security updates of the base distribution at build time. Gitea requires dependency checks, the backend and frontend workflows and the Docker qualification job. CI also scans the files for secrets and the images for known vulnerabilities, and does not run for pull requests from forks, because the runner has access to Docker. Direct user deployment stays subject to staging acceptance and the private-network boundary.

The security review covered public API and MCP identity, cross-workspace project and child-resource queries, webhook signatures and replay handling, worker privileges, provider HTTPS configuration, and the runtime images. Browser tests cover the authorization-code flow and accessibility within the exercised journeys. The remaining live identity, real-provider and reverse-proxy controls require evidence from the configured staging environment.

## Delegated clients and issue sync

Tokens issued to an OAuth client listed in `OIDC_DELEGATED_CLIENTS`, such as a ChatGPT connector, never carry the signed-in person's own rights. Their subject becomes `<label>:<sub>`. That subject needs its own agent grant with project scopes and permission. Without a grant it can neither read nor list workspaces, even if a membership was added by hand. Normal tokens whose subject starts with a configured label are rejected. Agents may only create Inbox tasks. Status changes, checklist updates, evidence and comments still require a lease.

Issue sync writes with a separate `GITEA_ISSUE_TOKEN` that only needs `write:issue`. Use a bot account that is a collaborator on the synced repositories only. Gitea webhooks only mark a project as due. Issue content is always re-read from the API and treated as untrusted task text. Gitea changes still pass ProjectBoard's completion gates.
