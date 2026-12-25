// @vitest-environment jsdom
// Features that came from the earlier interface: issue sync, import/export, dependencies, repeats, agent grants.
import {cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import type {ReactNode} from "react";
import {MemoryRouter} from "react-router";
import {afterEach, describe, expect, it, vi} from "vitest";
import {Agents} from "./Agents";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {Dependencies} from "./Dependencies";
import {I18nProvider} from "./i18n";
import {IssueSync} from "./IssueSync";
import {ProjectTransfer} from "./ProjectTransfer";
import {Recurring} from "./Recurring";
import {ToastProvider} from "./ui";

afterEach(cleanup);

function setup(routes: Record<string, unknown>, node: ReactNode, post = vi.fn(async (): Promise<unknown> => ({}))) {
  const put = vi.fn(async () => ({}));
  const lookup = async (path: string) => {
    const hit = Object.entries(routes).find(([prefix]) => path.startsWith(prefix));
    if (!hit) throw new Error("unexpected GET " + path);
    return hit[1];
  };
  const client = {get: vi.fn(lookup), pages: vi.fn(lookup), post, put, del: vi.fn()} as unknown as ApiClient;
  render(
    <MemoryRouter>
      <I18nProvider initial="en">
        <ApiProvider client={client} queryClient={createQueryClient()}>
          <ToastProvider>{node}</ToastProvider>
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
  return {post, put};
}

const gitea = {id: "r1", full_name: "org/zeta", provider: "gitea"};

describe("issue sync", () => {
  const off = {"/projects/p1/issue-sync": {enabled: false}, "/projects/p1/tasks": []};
  it("lets an admin turn it on for a linked Gitea repository", async () => {
    const {put} = setup(off, <IssueSync wid="w1" pid="p1" linked={[gitea]} canManage />);
    fireEvent.click(await screen.findByRole("button", {name: "Synchronize tasks with issues"}));
    await waitFor(() => expect(put).toHaveBeenCalledWith("/projects/p1/issue-sync", {repository_id: "r1"}));
  });
  it("offers no control to other members, nor without a Gitea repository", async () => {
    setup(off, <IssueSync wid="w1" pid="p1" linked={[gitea]} canManage={false} />);
    expect(await screen.findByText(/An owner or admin can turn it on/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    setup(off, <IssueSync wid="w1" pid="p1" linked={[{...gitea, provider: "github"}]} canManage />);
    expect(await screen.findByText(/Link a Gitea repository above/)).toBeTruthy();
  });
  it("names the tasks that failed", async () => {
    setup(
      {
        "/projects/p1/issue-sync": {
          enabled: true,
          repository: "org/zeta",
          synced_at: null,
          links: {linked: 3, error: 1},
          errors: [{key: "PB-0002", error: "HTTP 403"}],
        },
        "/projects/p1/tasks": [{id: "t2", key: "PB-0002", title: "Deploy"}],
      },
      <IssueSync wid="w1" pid="p1" linked={[gitea]} canManage />,
    );
    expect(await screen.findByText("3 linked")).toBeTruthy();
    expect(screen.getByText("1 failed")).toBeTruthy();
    expect((await screen.findByRole("link", {name: "PB-0002 Deploy"})).getAttribute("href")).toBe("/w/w1/p/p1/t/t2");
  });
});

describe("import and export", () => {
  const project = {id: "p1", key: "PB"};
  it("imports only after a preview", async () => {
    const post = vi
      .fn(async (): Promise<unknown> => ({created: 1, duplicates: 0}))
      .mockResolvedValueOnce({new: 1, duplicates: 2, tasks: [{source_id: "a", title: "Write docs"}]});
    setup({}, <ProjectTransfer account="me" wid="w1" project={project} canImport canExport={false} />, post);
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
    fireEvent.change(screen.getByLabelText("Import content"), {target: {value: "- [ ] Write docs"}});
    fireEvent.click(screen.getByRole("button", {name: "Preview import"}));
    expect(await screen.findByText("1 new, 2 already present or repeated")).toBeTruthy();
    expect(screen.getByText("Write docs", {selector: "li"})).toBeTruthy();
    fireEvent.click(screen.getByRole("button", {name: "Import tasks"}));
    expect(await screen.findByText("1 task imported")).toBeTruthy();
    expect(post).toHaveBeenLastCalledWith("/projects/p1/imports", {format: "markdown", document: "- [ ] Write docs"});
    expect(screen.queryByRole("button", {name: "Download complete project"})).toBeNull();
  });
});

describe("dependencies", () => {
  it("shows parent, prerequisites and blocker of a task", async () => {
    const link = (n: number, title: string) => ({id: "t" + n, key: "PB-000" + n, title});
    const row = {
      task: link(1, "Ship"),
      parent: link(2, "Release"),
      prerequisites: [link(3, "Test")],
      blocker: "Budget",
    };
    setup({"/projects/p1/dependencies": {tasks: [row], has_more: false}}, <Dependencies wid="w1" pid="p1" />);
    expect((await screen.findByRole("link", {name: "PB-0003 Test"})).getAttribute("href")).toBe("/w/w1/p/p1/t/t3");
    expect(screen.getByRole("link", {name: "PB-0002 Release"})).toBeTruthy();
    expect(screen.getByText("Blocked: Budget")).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Next"})).toBeNull();
  });
});

describe("repeating templates", () => {
  const templates = [
    {id: "x1", name: "Weekly review"},
    {id: "x2", name: "Backups"},
  ];
  it("schedules a template that does not repeat yet", async () => {
    const {post} = setup(
      {"/projects/p1/recurring": [{id: "s1", template_id: "x1", interval_days: 7, next_due: "2027-01-04"}]},
      <Recurring pid="p1" project="Board" templates={templates} canWrite />,
    );
    expect(await screen.findByText(/every 7 days · next on 4 Jan 2027/)).toBeTruthy();
    fireEvent.click(screen.getByText("Repeat a template"));
    const select = screen.getByLabelText("Template");
    expect(within(select).queryByRole("option", {name: "Weekly review"})).toBeNull();
    fireEvent.change(screen.getByLabelText("First time"), {target: {value: "2027-02-01"}});
    fireEvent.submit(select.closest("form")!);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/projects/p1/recurring", {
        template_id: "x2",
        interval_days: 7,
        next_due: "2027-02-01",
      }),
    );
  });
});

describe("agent project access", () => {
  it("gives a new agent only the current project and keeps existing grants", async () => {
    const projects = [
      {id: "p1", key: "PB", name: "Board"},
      {id: "p2", key: "HID", name: "Hidden"},
    ];
    const agent = {id: "a1", subject: "bot", name: "Bot", permission: "read", project_ids: ["p2"]};
    const {put} = setup(
      {"/workspaces/w1/agents": [agent], "/projects/p1/agent-events": []},
      <Agents wid="w1" pid="p1" projects={projects} />,
    );
    const row = (await screen.findByText("1 project")).closest("li")!;
    fireEvent.click(within(row).getByRole("button", {name: "Save"}));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/workspaces/w1/agents", {
        subject: "bot",
        name: "Bot",
        permission: "read",
        project_ids: ["p2"],
      }),
    );
    const add = screen.getByText("Register an agent").closest("details")!;
    fireEvent.change(within(add).getByLabelText(/OIDC subject/), {target: {value: "new-bot"}});
    fireEvent.submit(add.querySelector("form")!);
    await waitFor(() =>
      expect(put).toHaveBeenLastCalledWith(
        "/workspaces/w1/agents",
        expect.objectContaining({subject: "new-bot", project_ids: ["p1"]}),
      ),
    );
  });
});
