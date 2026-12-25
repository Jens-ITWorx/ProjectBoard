// @vitest-environment jsdom
import {act, cleanup, render, screen, waitFor, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {ApiError, type ApiClient} from "../api/client";
import type {Task} from "../api/queries";
import {ApiProvider, createQueryClient, keys} from "../api/react";
import {I18nProvider} from "../i18n";
import type {Shell} from "../shell/Layout";
import {ToastProvider} from "../ui";
import {TaskPane} from "./TaskPane";

const base = "/projects/project/tasks/task";
const task = {
  id: "task",
  key: "P-0001",
  title: "Previously visible task",
  description: "Previously visible description",
  status: "in_progress",
  priority: "normal",
} as Task;
const shell = {
  account: "test",
  wid: "ws",
  pid: "project",
  workspace: {role: "owner"} as Shell["workspace"],
  projects: [{id: "project", name: "Test project", key: "P", status: "active", description: "", workspace_id: "ws"}],
  projectsLoaded: true,
  loadFailed: false,
  color: () => "",
} satisfies Shell;

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
});
afterEach(cleanup);

function mount() {
  const getTask = vi.fn(async () => task);
  const api = {
    get: async (path: string) => (path === base ? getTask() : path.endsWith("/comments") ? [] : null),
    put: vi.fn(),
  };
  const qc = createQueryClient();
  qc.setDefaultOptions({queries: {retry: false, staleTime: 30_000}});
  render(
    <ApiProvider client={api as unknown as ApiClient} queryClient={qc}>
      <I18nProvider initial="en">
        <ToastProvider>
          <MemoryRouter>
            <Routes>
              <Route element={<Outlet context={shell} />}>
                <Route index element={<TaskPane pid="project" tid="task" onClose={() => {}} />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  return {
    api,
    getTask,
    refresh: () =>
      act(async () => {
        await qc.invalidateQueries({queryKey: keys.task("project", "task", "record")});
      }),
  };
}

it.each([401, 403, 404])("withdraws cached task content after a %s response", async status => {
  const {getTask, refresh, api} = mount();
  const dialog = await screen.findByRole("dialog", {name: /Previously visible task/});
  expect(within(dialog).getByDisplayValue(task.title)).toBeTruthy();
  expect(within(dialog).getByText(task.description)).toBeTruthy();

  getTask.mockRejectedValueOnce(new ApiError(status, null, "Unavailable"));
  await refresh();
  await waitFor(() => {
    expect(screen.queryByRole("dialog", {name: /Previously visible task/})).toBeNull();
    expect(screen.queryByDisplayValue(task.title)).toBeNull();
    expect(screen.queryByText(task.description)).toBeNull();
    expect(screen.queryByRole("tab", {name: "Activity"})).toBeNull();
  });
  expect(api.put).not.toHaveBeenCalled();

  if (status === 404) expect(screen.getByText("This task does not exist in this project.")).toBeTruthy();
  if (status === 403) {
    getTask.mockResolvedValueOnce({...task, title: "Verified task"});
    await userEvent.click(screen.getByRole("button", {name: "Try again"}));
    expect(await screen.findByRole("dialog", {name: /Verified task/})).toBeTruthy();
    expect(screen.queryByDisplayValue(task.title)).toBeNull();
  }
});

it("keeps the previous task visible for a transient failure and permits a retry", async () => {
  const {getTask, refresh} = mount();
  await screen.findByRole("dialog", {name: /Previously visible task/});
  getTask.mockRejectedValueOnce(new ApiError(503, null, "Unavailable"));
  await refresh();
  const retry = await screen.findByRole("button", {name: "Try again"});
  expect(screen.getByDisplayValue(task.title)).toBeTruthy();
  getTask.mockResolvedValueOnce({...task, title: "Refreshed task"});
  await userEvent.click(retry);
  expect(await screen.findByRole("dialog", {name: /Refreshed task/})).toBeTruthy();
});
