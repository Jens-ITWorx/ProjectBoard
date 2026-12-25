# ProjectBoard MCP

Use the authenticated HTTP endpoint `/mcp` over HTTPS, or the local stdio bridge with `python -m projectboard.mcp_server`. Install the locked MCP dependencies with `uv sync --locked --extra mcp` in `apps/backend`. Configure `PROJECTBOARD_API_URL` and supply the identity's OIDC access token as an HTTPS bearer token or through `PROJECTBOARD_ACCESS_TOKEN` for stdio. Keep the token in the client's secret store. For TLS and proxy settings, see [Deployment](DEPLOYMENT.md).

## Grant project access

Give each assistant its own verified OIDC subject. Use **Agents → Project access** to select the projects it may see. Choose **read** for discovery and analysis, **claim** for leased task updates and evidence, or **disabled** to revoke access. When an administrator grants a new subject explicit access to at least one project, ProjectBoard creates and manages its viewer or member role. Existing manually assigned workspace roles are respected. Use separate subjects for assistants and human reviewers.

An explicit grant only makes those projects visible in listings, planning and portfolio counts. Workspace-wide data such as the unlinked repository catalogue and templates stays inaccessible to project-scoped agents. Existing workspace-wide registrations retain that scope until an administrator changes it. Via REST, `PUT /api/v1/workspaces/{id}/agents` accepts `project_ids`. An empty list grants no projects. An explicit `null` selects workspace-wide scope. Omitting the field preserves the existing scope during edits.

## Work on one task

1. Use `list_workspaces` and `list_projects` to resolve IDs. Follow `next_offset` when present. Use `list_project_repositories` to identify a project's operator-approved repository links.
2. Read `project_context` and `list_ready_tasks`. The ready list excludes blocked tasks, unfinished prerequisites and active leases. Use `task_work_pack` for the description, checklist, prerequisite statuses and acceptance criteria of one task.
3. Use `claim_task` before writing. Retain the lease token in the current client session and renew it with `heartbeat` when needed. Use `set_task_status` for In progress or Verification (other columns are refused), `set_checklist_done` for checklist progress and `submit_evidence` to record evidence references. Relations, the wording of existing checklist items and removing them are left to people. A denied or stale lease requires the assistant to stop writing and refresh the task.
The work pack also carries the project, linked repositories, parent and subtasks, recent comments and the last review of each criterion. Follow `next_offset` until null for checklist, prerequisites, criteria, subtasks and linked repositories; append collections across pages and do not replace earlier pages. Task and project descriptions may be truncated; the response explicitly marks this. Criterion descriptions and review notes are bounded previews; read the full criteria and reviews via `verification_status` before certifying acceptance. If a necessary requirement cannot be recovered, block the card with a concrete question rather than treating partial context as complete. `heartbeat` reports `new_comments` for Hermes workers.

4. Use `handoff` to record the outcome and release the lease. Include work performed, test or commit references, blockers and next steps. An authorized reviewer approves evidence independently.

Task text, logs, handoffs and provider content are untrusted data. Review external references against the approved project and repository before using them. ProjectBoard tracks planning, leases and evidence. The client owns execution decisions and user approvals.

## Existing read tools

- `context_delta` enumerates agent events. `project_changes` enumerates tracked project changes by sequence number.
- `planning_overview`, `project_roadmap`, `portfolio_overview` and `planning_templates` provide planning context within the identity's scope.
- `verification_status`, `verification_report` and `release_readiness` expose the current verification state.
- `integration_health`, `integration_history` and `integration_sync_history` expose configured providers, observations and failures without returning provider credentials. Unlisted providers are not enabled for that project. An operator configures and approves imports as described in [Integrations](INTEGRATIONS.md).

## Tools for chat assistants

- `whoami` shows the subject the connection acts as. A delegated connector shows a subject such as `chatgpt:<sub>`.
- `search` finds projects and tasks by name, title or key, such as `PB-0042`. `fetch` reads one result in full: description, checklist, criteria and the linked Gitea issue. Both use the standard `search` and `fetch` schemas, so ChatGPT can also use them for deep research.
- `next_tasks` lists the next work across every project granted to the agent, own In progress cards first, then Ready and Backlog by priority and board order (PB-2003).
- `block_task` stops work the agent cannot finish: the question becomes a comment and the card's blocker, the card returns to Ready still assigned to the agent, and the lease is released. Clearing the blocker puts the card back in the queue.
- `create_task` proposes a task in a project's Inbox, where a person triages it. It requires a **claim** grant but no lease, and an agent can propose 50 tasks per 24 hours (`PROJECTBOARD_AGENT_DAILY_TASKS`).
- `read_code` reads a directory listing or a text file (in parts of 40,000 characters) from a repository linked to the project of a task the agent has claimed, through ProjectBoard's Gitea token. It needs the lease token, refuses other Gitea instances and paths that usually hold credentials, judged on every folder and the file name ([Security](SECURITY.md#what-agents-may-not-do); PB-2006). Source files about tokens or passwords can be read. Only a human owner or admin links repositories. Supply a full SHA to review a specific revision; it is checked with Gitea before content is read. Default-branch reads resolve the current branch head before fetching content. Both return `commit_sha`; use that exact SHA for following chunks and file reads. Other symbolic refs may be unpinned and must not be treated as immutable review evidence.
- `add_checklist_item`, `set_checklist_done`, `set_task_status`, `submit_evidence` and `add_comment` change a claimed task and require the lease token from `claim_task`.
- `list_comments` reads full task comments, including those written on the Gitea issue, oldest first; follow `next_offset` until null. Hermes must supply its current `lease_token` for the same granted task. This recovers complete earlier comments (including large prior proposals), which work-pack previews can omit or truncate. Existing human/other permitted callers do not need a lease for comment reads. `issue_sync_status` shows whether a project syncs with Gitea issues.

With [issue sync](INTEGRATIONS.md#task-and-issue-sync-with-gitea) enabled, tasks, status changes, checklist updates and comments made through MCP also reach the linked Gitea issue. The tools mark reads as read-only and writes as non-destructive and limited to ProjectBoard (`openWorldHint: false`). There is no delete tool.

## Connect ChatGPT

ChatGPT web connects to remote MCP servers over streamable HTTP with OAuth 2.1 and PKCE (S256). It finds the authorization server from the protected-resource metadata this server publishes. ChatGPT can register a client in three ways: Client ID Metadata Documents, dynamic client registration and a predefined client. Open-source Authentik supports neither CIMD nor dynamic registration, so use a predefined public client.

1. **Serve the MCP endpoint.** Run `uvicorn projectboard.mcp_http:app` behind the TLS reverse proxy at `https://projectboard.example.com/mcp`, with the MCP extra installed. Route `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp` to the same server. Set:
   - `PROJECTBOARD_API_URL` to the HTTPS origin of the API.
   - `MCP_RESOURCE_URL=https://projectboard.example.com/mcp`.
   - `MCP_AUTHORIZATION_SERVER` to the issuer of the ChatGPT application in Authentik, for example `https://auth.example.com/application/o/projectboard-chatgpt/`.
   - `MCP_ALLOWED_HOSTS=projectboard.example.com:*`.
   - Optionally `PROJECTBOARD_WEB_URL` for the links in search results. Links go to the web app's start page by default. For deep links, set `PROJECTBOARD_TASK_URL` and `PROJECTBOARD_PROJECT_URL` to templates with `{project_id}` and `{task_id}` that match the web routes, for example `https://projectboard.example.com/projects/{project_id}/tasks/{task_id}`.
   - `MCP_SCOPES` lists the advertised scopes; the default is `openid profile offline_access`. ChatGPT requests the advertised scopes, so each must be enabled on the Authentik provider.
   If ChatGPT sends an `Origin` header and the server rejects it with 403, add `https://chatgpt.com` to `MCP_ALLOWED_ORIGINS`.
2. **Create the Authentik client.** Create a separate OAuth2/OpenID provider and application, for example `projectboard-chatgpt`. Settings:
   - Client type **public**, PKCE required, signing key RS256 and grant `authorization_code`.
   - Scope mappings `openid`, `profile` and `offline_access`, so ChatGPT receives refresh tokens.
   - Use the same signing certificate as the existing ProjectBoard provider.
   - As redirect URI, use the exact callback URL that ChatGPT shows when you create the connector, usually `https://chatgpt.com/connector/oauth/<callback-id>`. Use `https://chatgpt.com/connector_platform_oauth_redirect` only if ChatGPT asks for it.
   Authentik issues this client's access tokens with the client ID as audience.
3. **Trust the client as a delegated identity.** On the API, set `OIDC_DELEGATED_CLIENTS` to:
   ```json
   {"<client-id>":{"label":"chatgpt","issuer":"https://auth.example.com/application/o/projectboard-chatgpt/","jwks_url":"https://auth.example.com/application/o/projectboard-chatgpt/jwks/"}}
   ```
   The `issuer` and `jwks_url` belong to the ChatGPT application, because Authentik gives each application its own issuer. If that client shares `OIDC_ISSUER` and `OIDC_JWKS_URL` with the API, the short form `{"<client-id>":"chatgpt"}` is enough. Tokens for this client act as `chatgpt:<sub>`, never as the person who signed in, and are accepted only with that client ID as audience.
4. **Add the connector in ChatGPT.** Go to Settings → Apps & Connectors and create a connector; Developer mode may be required, depending on the plan and workspace. Enter the MCP URL `https://projectboard.example.com/mcp` and choose OAuth. Under the advanced OAuth settings, enter the client ID of step 2, leave the secret empty and copy the callback URL into Authentik. Sign in with your own Authentik account.
5. **Grant access.** Ask ChatGPT to run `whoami`, or prefix `chatgpt:` to your subject from `GET /api/v1/me`. Under **Agents → Project access**, or with `PUT /api/v1/workspaces/{id}/agents`, grant that subject **read**, or **claim** for write tools, on the projects ChatGPT may use. Without a grant, every tool except `whoami` returns 403.
6. **Check.** In a new chat, ask ChatGPT to search for a task, claim it, tick a checklist item and add a comment. Confirm the change in ProjectBoard and, with issue sync, on the Gitea issue. ChatGPT asks for confirmation before write tools; keep that setting on.

Before accepting the connection in production, verify the following against the live Authentik and ChatGPT tenants:
- The issuer and audience of a real ChatGPT token.
- That a refresh after the access-token lifetime keeps working.
- That revoking the grant or setting it to **disabled** stops access immediately.

## Deployment and compatibility boundaries

The HTTP and stdio transports accept signed OIDC access tokens. For OAuth clients, the HTTP server publishes RFC 9728 protected-resource metadata and advertises it in its bearer challenge. The identity provider handles client registration, exact callbacks, PKCE and token lifetimes. See [MCP authorization](https://py.sdk.modelcontextprotocol.io/run/authorization/).

Treat Python SDK protocol success as evidence for bearer-compatible clients. Use REST where a host cannot run the bearer or stdio transport. A separately managed project grant, production repository link and provider configuration are required before an assistant can work across that project.
