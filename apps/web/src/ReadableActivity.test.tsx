// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import type {ReactNode} from "react";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {afterEach, describe, expect, it, vi} from "vitest";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {ActivityEntry, type ActivityEvent} from "./ActivityEntry";
import {Agents} from "./Agents";
import {I18nProvider, type Lang} from "./i18n";
import {Integrations} from "./Integrations";
import {Repositories} from "./Repositories";
import {ToastProvider} from "./ui";

afterEach(cleanup);
const NOW = new Date().toISOString();
const UUID_OR_ISO = /[0-9a-f]{8}-[0-9a-f]{4}-|\d{4}-\d{2}-\d{2}T/i;

function setup(routes: Record<string, unknown>, node: ReactNode, lang: Lang = "en") {
  const post = vi.fn(async (path: string, _body?: unknown) =>
    path.includes("/sync?") ? {processed: 2, next_page: null} : {},
  );
  const put = vi.fn(async (_path: string, body?: unknown) => body);
  const lookup = async (path: string) => {
    const hit = Object.entries(routes).find(([prefix]) => path.startsWith(prefix));
    if (!hit) throw new Error("unexpected GET " + path);
    return hit[1];
  };
  const client = {get: vi.fn(lookup), pages: vi.fn(lookup), post, put, del: vi.fn()} as unknown as ApiClient;
  const view = render(
    <MemoryRouter>
      <I18nProvider initial={lang}>
        <ApiProvider client={client} queryClient={createQueryClient()}>
          <ToastProvider>
            <Routes>
              <Route element={<Outlet context={{wid: "w1"}} />}>
                <Route path="*" element={node} />
              </Route>
            </Routes>
          </ToastProvider>
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
  return {post, put, view};
}

const base: ActivityEvent = {
  seq: 1,
  entity: "task",
  operation: "update",
  recorded_at: NOW,
  actor: {subject: "alice", name: "Alice Peeters", kind: "member"},
  task: {id: "t1", key: "PB-0012", title: "Login fix", exists: true},
  label: null,
  detail: {},
  changes: [{field: "status", from: "backlog", to: "done"}, {field: "description"}],
};

describe("activity entry", () => {
  it("says who changed which task and what, with a link", () => {
    setup(
      {},
      <ul>
        <ActivityEntry event={base} wid="w1" pid="p1" />
      </ul>,
    );
    expect(screen.getByText("Alice Peeters")).toBeTruthy();
    expect(screen.getByText("updated the task")).toBeTruthy();
    expect(screen.getByRole("link").getAttribute("href")).toBe("/w/w1/p/p1/t/t1");
    expect(screen.getByRole("link").textContent).toBe("PB-0012 Login fix");
    expect(screen.getByText(/Status: Backlog →/).textContent).toBe("Status: Backlog → Done");
    expect(screen.getByText("Description changed")).toBeTruthy();
  });

  it("never shows opaque subjects or ISO times, in Dutch too", () => {
    const opaque = {...base, actor: {subject: "x", name: "8f14e45fceea167a5a36dedd4bea2543", kind: "unknown" as const}};
    const {view} = setup(
      {},
      <ul>
        <ActivityEntry event={opaque} wid="w1" pid="p1" />
      </ul>,
      "nl",
    );
    expect(screen.getByText("Een gebruiker")).toBeTruthy();
    expect(screen.getByText("heeft de taak gewijzigd")).toBeTruthy();
    expect(view.container.textContent).not.toMatch(/8f14e45f|\d{4}-\d{2}-\d{2}T/);
    cleanup();
    const system = {
      ...base,
      actor: null,
      entity: "milestone",
      operation: "insert" as const,
      task: null,
      label: "Beta",
      changes: [],
    };
    setup(
      {},
      <ul>
        <ActivityEntry event={system} wid="w1" pid="p1" />
      </ul>,
    );
    expect(screen.getByText("System")).toBeTruthy();
    expect(screen.getByText(/Beta/)).toBeTruthy();
  });

  it("compact entries put the changes on one line with the time (PB-1423)", () => {
    const {view} = setup(
      {},
      <ul>
        <ActivityEntry event={base} wid="w1" pid="p1" compact />
      </ul>,
    );
    expect(view.container.querySelector(".activity-changes")).toBeNull();
    expect(screen.getByText("Status: Done · Description changed")).toBeTruthy();
  });
});

describe("agents", () => {
  const routes = {
    "/workspaces/w1/agents": [
      {id: "a1", subject: "bot-sub", name: "Build bot", permission: "claim", project_ids: null},
    ],
    "/projects/p1/agent-events": [
      {
        id: "e1",
        action: "claim",
        agent: {subject: "bot-sub", name: "Build bot"},
        task: {id: "t1", key: "PB-0001", title: "Deploy"},
        note: "On it",
        created_at: NOW,
      },
    ],
  };
  it("lists agents by name and reads events without ids", async () => {
    const {put, view} = setup(routes, <Agents wid="w1" pid="p1" projects={[{id: "p1", key: "PB", name: "Board"}]} />);
    expect((await screen.findAllByText("Build bot")).length).toBeGreaterThan(0);
    expect(screen.getByText("claimed")).toBeTruthy();
    expect(screen.getByRole("link", {name: "PB-0001 Deploy"}).getAttribute("href")).toBe("/w/w1/p/p1/t/t1");
    expect(view.container.textContent).not.toMatch(UUID_OR_ISO);
    const row = screen.getAllByLabelText("Permission")[0] as HTMLSelectElement;
    fireEvent.change(row, {target: {value: "disabled"}});
    fireEvent.submit(row.form!);
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/workspaces/w1/agents", {
        subject: "bot-sub",
        permission: "disabled",
        name: "Build bot",
        project_ids: null,
      }),
    );
  });
});

describe("integrations", () => {
  it("shows last sync, health and the created task by key", async () => {
    const {view} = setup(
      {
        "/projects/p1/integrations": [{id: "i1", source: "repopulse", enabled: true}],
        "/projects/p1/integration-health": [
          {id: "i1", source: "repopulse", enabled: true, counts: {failed: 1, processed: 3}, last_received: NOW},
        ],
        "/projects/p1/integration-sync-history": {
          runs: [{id: "r1", source: "repopulse", started_at: NOW, finished_at: NOW, state: "success", accepted: 2}],
        },
        "/projects/p1/integration-events": {
          events: [
            {
              id: "e1",
              source: "repopulse",
              kind: "finding",
              payload: {title: "CVE", summary: "", reference: "", accepted_task_id: "t9"},
              state: "processed",
              attempts: 1,
              received_at: NOW,
              error: null,
              accepted_task: {id: "t9", key: "PB-0009", title: "Patch CVE"},
            },
            {
              id: "e2",
              source: "repopulse",
              kind: "incident",
              payload: {title: "Down", summary: "", reference: ""},
              state: "failed",
              attempts: 3,
              received_at: NOW,
              error: "Event processing failed",
              accepted_task: null,
            },
          ],
        },
      },
      <Integrations pid="p1" />,
    );
    expect((await screen.findAllByText("RepoPulse")).length).toBeGreaterThan(0);
    await screen.findByText(/Last synchronized/);
    expect(screen.getByText("1 failed")).toBeTruthy();
    expect(screen.getByRole("link", {name: "PB-0009 Patch CVE"}).getAttribute("href")).toBe("/w/w1/p/p1/t/t9");
    expect(screen.getByText(/Replay the event/)).toBeTruthy();
    expect(view.container.textContent).not.toMatch(UUID_OR_ISO);
  });
});

describe("repositories", () => {
  it("shows linked repositories first and import progress", async () => {
    const {post} = setup(
      {
        "/workspaces/w1/repositories": [
          {id: "r1", full_name: "org/zeta", default_branch: "main", private: false, provider: "gitea"},
          {id: "r2", full_name: "org/alpha", default_branch: "main", private: true, provider: "gitea"},
        ],
        "/projects/p1/repositories": [
          {id: "r1", full_name: "org/zeta", default_branch: "main", private: false, provider: "gitea"},
        ],
        "/projects/p1/repository-activity": [],
        "/projects/p1/issue-sync": {enabled: false},
        "/projects/p1/tasks": [],
      },
      <Repositories wid="w1" pid="p1" canManage />,
    );
    const linked = await screen.findByRole("region", {name: /Linked to this project/});
    await waitFor(() => expect(linked.textContent).toContain("org/zeta"));
    expect(linked.textContent).not.toContain("org/alpha");
    expect(screen.getByRole("region", {name: "Workspace repositories"}).textContent).toContain("org/alpha");
    fireEvent.click(screen.getByRole("button", {name: "Import repositories"}));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/workspaces/w1/repositories/sync?kind=gitea&page=1"));
  });

  it("shows a member what is linked, without buttons the server would refuse (PB-2103)", async () => {
    const zeta = {id: "r1", full_name: "org/zeta", default_branch: "main", private: false, provider: "gitea"};
    setup(
      {
        "/workspaces/w1/repositories": [zeta, {...zeta, id: "r2", full_name: "org/alpha"}],
        "/projects/p1/repositories": [zeta],
        "/projects/p1/repository-activity": [],
        "/projects/p1/issue-sync": {enabled: false},
        "/projects/p1/tasks": [],
      },
      <Repositories wid="w1" pid="p1" canManage={false} />,
    );
    expect(await screen.findByText("org/zeta")).toBeTruthy();
    expect(screen.getByText("org/alpha")).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Link"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Unlink"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Import repositories"})).toBeNull();
    expect(screen.getByText("Only an owner or admin can link or unlink repositories.")).toBeTruthy();
  });
});
