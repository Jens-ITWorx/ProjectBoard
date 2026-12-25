// @vitest-environment jsdom
import {cleanup, render, screen, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, expect, it, vi} from "vitest";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import type {ApiClient} from "../api/client";
import type {Task} from "../api/queries";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import {ToastProvider} from "../ui";
import type {ActivityEvent} from "../ActivityEntry";
import {TaskDrawer} from "./TaskDrawer";

const task = {id: "task", key: "P-0001", title: "Test task", status: "in_progress", priority: "normal"} as Task;
const base = "/projects/project/activity?task=task";
type Page = {events: ActivityEvent[]; next: number | null};

function page(name: string, seq: number, next: number | null): Page {
  return {
    next,
    events: [
      {
        seq,
        entity: "task",
        operation: "update",
        recorded_at: null,
        actor: {subject: name, name, kind: "member"},
        label: null,
        task: null,
        detail: {},
        changes: [],
      },
    ],
  };
}

function mount(activity: (path: string) => Promise<Page>) {
  const calls = vi.fn(activity);
  const api = {
    get: async (path: string) => (path.startsWith(base) ? calls(path) : path.endsWith("/comments") ? [] : null),
  } as unknown as ApiClient;
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  render(
    <ApiProvider client={api} queryClient={queryClient}>
      <I18nProvider initial="en">
        <ToastProvider>
          <MemoryRouter>
            <Routes>
              <Route element={<Outlet context={{projects: []}} />}>
                <Route index element={<TaskDrawer wid="workspace" pid="project" task={task} />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  return calls;
}

afterEach(cleanup);

it("can retry the first history page inside the drawer", async () => {
  const calls = mount(
    vi
      .fn()
      .mockRejectedValueOnce(new Error("History unavailable"))
      .mockResolvedValueOnce(page("Recent editor", 10, null)),
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("tab", {name: "Activity"}));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("History unavailable");
  await user.click(within(alert).getByRole("button", {name: "Try again"}));
  await screen.findByText("Recent editor");
  expect(calls.mock.calls).toEqual([[base], [base]]);
});

it("keeps loaded events and retries the failed older cursor without fetching the first page", async () => {
  const calls = mount(
    vi
      .fn()
      .mockResolvedValueOnce(page("Recent editor", 10, 9))
      .mockRejectedValueOnce(new Error("Older history unavailable"))
      .mockResolvedValueOnce(page("Earlier editor", 8, null)),
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("tab", {name: "Activity"}));
  await screen.findByText("Recent editor");
  await user.click(screen.getByRole("button", {name: /older/i}));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Older history unavailable");
  expect(screen.getByText("Recent editor")).toBeTruthy();
  const retry = screen.getByRole("button", {name: "Try again"});
  expect(document.activeElement).toBe(retry);
  await user.keyboard("{Enter}");
  await screen.findByText("Earlier editor");
  expect(screen.getByText("Recent editor")).toBeTruthy();
  expect(calls.mock.calls).toEqual([[base], [base + "&before=9"], [base + "&before=9"]]);
});
