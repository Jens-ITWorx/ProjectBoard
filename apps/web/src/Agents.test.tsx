// @vitest-environment jsdom
import {cleanup, render, screen, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {MemoryRouter} from "react-router";
import {Agents} from "./Agents";
import {ApiError, type ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider} from "./i18n";
import {ToastProvider} from "./ui";

afterEach(cleanup);
beforeEach(() => {
  // jsdom has no modal dialogs; open them so their content is in the accessibility tree like in a browser.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
});

const projects = [{id: "p", key: "PB", name: "Board"}];

function setup(agents: object[], del = vi.fn(async (_url: string): Promise<void> => {}), events: object[] = []) {
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  const get = vi.fn(async (url: string) => (url.endsWith("/agents") ? agents : events));
  const put = vi.fn(async (_url: string, body: object) => body);
  render(
    <I18nProvider initial="en">
      <ApiProvider client={{get, put, del} as unknown as ApiClient} queryClient={queryClient}>
        <MemoryRouter>
          <ToastProvider>
            <Agents wid="w" pid="p" projects={projects} />
          </ToastProvider>
        </MemoryRouter>
      </ApiProvider>
    </I18nProvider>,
  );
  return {put, del, get, user: userEvent.setup()};
}

describe("removing an agent (PB-2103)", () => {
  const bot = {id: "a1", subject: "ci-bot", name: "CI", permission: "read", project_ids: ["p"]};

  it("asks first, then removes the registration", async () => {
    const {del, get, user} = setup([bot]);
    await user.click(await screen.findByRole("button", {name: "Remove CI"}, {timeout: 5000}));
    const dialog = screen.getByRole("dialog", {name: "Remove CI?"});
    expect(del).not.toHaveBeenCalled();
    const before = get.mock.calls.length;
    await user.click(within(dialog).getByRole("button", {name: "Remove"}));
    expect(del).toHaveBeenCalledExactlyOnceWith("/workspaces/w/agents/a1");
    expect(await screen.findByText("CI removed")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(get.mock.calls.slice(before).map(([url]) => url)).toContain("/workspaces/w/agents");
  });

  it("explains that an agent that worked on tasks can only be disabled", async () => {
    const refused = new ApiError(409, "This agent has worked on tasks; disable it instead", "Conflict");
    const {user} = setup([bot], vi.fn().mockRejectedValue(refused));
    await user.click(await screen.findByRole("button", {name: "Remove CI"}, {timeout: 5000}));
    const dialog = screen.getByRole("dialog", {name: "Remove CI?"});
    await user.click(within(dialog).getByRole("button", {name: "Remove"}));
    expect((await within(dialog).findByRole("alert")).textContent).toContain("Set its permission to Disabled instead.");
    expect(screen.queryByText("CI removed")).toBeNull();
  });
});

it.each([
  {action: "propose", shown: "proposed a task"},
  {action: "execution_paused", shown: "paused the execution"},
])("names $action in the audit trail", async ({action, shown}) => {
  const task = {id: "t1", key: "PB-0001", title: "Clean up"};
  const event = {id: "e1", action, agent: {subject: "ci-bot", name: "CI"}, task, note: ""};
  setup([], undefined, [{...event, created_at: "2026-12-24T10:00:00Z"}]);
  expect(await screen.findByText(shown)).toBeTruthy();
});

describe("PB-2002 Hermes task mode setting", () => {
  it("defaults to all tasks and saves a switch to label-only for a Hermes worker", async () => {
    const {put, user} = setup([
      {id: "1", subject: "hermes:svc", name: "Hermes", permission: "claim", project_ids: ["p"], task_mode: "all"},
    ]);
    const row = (await screen.findByText("Hermes")).closest("li")!;
    expect(within(row).getByText("All unassigned tasks", {selector: "span"})).toBeTruthy();
    const mode = within(row).getByLabelText<HTMLSelectElement>("Task mode");
    expect(mode.value).toBe("all");
    await user.selectOptions(mode, "labeled");
    await user.click(within(row).getByRole("button", {name: "Save"}));
    expect(put).toHaveBeenCalledWith("/workspaces/w/agents", expect.objectContaining({task_mode: "labeled"}));
  });

  it("does not offer a task mode to other agents", async () => {
    const {put, user} = setup([{id: "2", subject: "ci-bot", name: "CI", permission: "read", project_ids: null}]);
    const row = (await screen.findByText("CI")).closest("li")!;
    expect(within(row).queryByLabelText("Task mode")).toBeNull();
    await user.click(within(row).getByRole("button", {name: "Save"}));
    expect(put.mock.calls[0][1]).not.toHaveProperty("task_mode");
  });

  it.each(["hermes:svc", "executor:one"])("offers %s no entire workspace, which the server refuses", async subject => {
    const {put, user} = setup([{id: "1", subject, name: "Worker", permission: "claim", project_ids: null}]);
    const row = (await screen.findByText("Worker")).closest("li")!;
    expect(within(row).queryByRole("checkbox", {name: "Entire workspace"})).toBeNull();
    await user.click(within(row).getByRole("checkbox", {name: "PB · Board"}));
    await user.click(within(row).getByRole("button", {name: "Save"}));
    expect(put.mock.calls[0][1]).toMatchObject({subject, project_ids: ["p"]});
  });

  it("withdraws the entire workspace once the new agent turns out to be a worker", async () => {
    const {put, user} = setup([]);
    await user.click(await screen.findByText("Register an agent"));
    await user.click(screen.getByRole("checkbox", {name: "Entire workspace"}));
    await user.type(screen.getByLabelText(/OIDC subject/), "executor:one");
    expect(screen.queryByRole("checkbox", {name: "Entire workspace"})).toBeNull();
    await user.click(screen.getByRole("button", {name: "Save agent"}));
    expect(put.mock.calls[0][1]).toMatchObject({subject: "executor:one", project_ids: ["p"]});
  });

  it("offers the mode, preset to all tasks, when registering a Hermes worker", async () => {
    const {put, user} = setup([]);
    await user.click(await screen.findByText("Register an agent"));
    expect(screen.queryByLabelText("Task mode")).toBeNull();
    await user.type(screen.getByLabelText(/OIDC subject/), "hermes:worker");
    expect(screen.getByLabelText<HTMLSelectElement>("Task mode").value).toBe("all");
    await user.click(screen.getByRole("button", {name: "Save agent"}));
    expect(put).toHaveBeenCalledWith(
      "/workspaces/w/agents",
      expect.objectContaining({subject: "hermes:worker", task_mode: "all"}),
    );
  });
});
