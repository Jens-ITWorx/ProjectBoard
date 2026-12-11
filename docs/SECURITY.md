# Security

Authentik OIDC for humans; scoped tokens/OAuth for agents, expiry/revocation, separate repository credentials. Enforce workspace/project authorization on every REST/MCP operation. Encrypt credentials with external master key; redact secrets. Verify webhook signatures and replay IDs. SSRF protection with explicit allowlist for private Gitea hosts, DNS/redirect checks. CSRF protection for cookie sessions, secure cookies, CORS restrictions, Markdown sanitization, upload limits, rate limits. Audit mutations with actor, timestamp and before/after metadata. No automatic trust in imported instructions. Review destructive actions, scope expansion and production deployment. Test cross-workspace isolation and stale lease rejection.

## Verified release controls

The API verifies access token signatures with the configured JWKS, issuer and audience. Tenant checks are performed in the domain routes and cover both resources in a task relationship. The tests exercise unauthorized reads, writes and attempts to reference a task in another workspace. The background services use a separate PostgreSQL application role. Only the migration service receives administration credentials.

The repository uses dependency locks, digest-pinned base images and explicit runtime security package versions. Gitea requires dependency checks, the backend and frontend workflows and the Docker qualification job. Direct user deployment stays subject to staging acceptance and the private-network boundary.

The security review covered public API and MCP identity, cross-workspace project and child-resource queries, webhook signatures and replay handling, worker privileges, provider HTTPS configuration, and the runtime images. Browser tests cover the authorization-code flow and accessibility within the exercised journeys. The remaining live identity, real-provider and reverse-proxy controls require evidence from the configured staging environment.

## Delegated clients and issue sync

Tokens issued to an OAuth client listed in `OIDC_DELEGATED_CLIENTS`, such as a ChatGPT connector, never carry the signed-in person's own rights. Their subject becomes `<label>:<sub>`. That subject needs its own agent grant with project scopes and permission. Without a grant it can neither read nor list workspaces, even if a membership was added by hand. Normal tokens whose subject starts with a configured label are rejected. Agents may only create Inbox tasks. Status changes, checklist updates, evidence and comments still require a lease.

Issue sync writes with a separate `GITEA_ISSUE_TOKEN` that only needs `write:issue`. Use a bot account that is a collaborator on the synced repositories only. Gitea webhooks only mark a project as due. Issue content is always re-read from the API and treated as untrusted task text. Gitea changes still pass ProjectBoard's completion gates.
