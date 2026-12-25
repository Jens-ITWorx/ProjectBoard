// @vitest-environment jsdom
import {cleanup, render, screen} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, expect, it, vi} from "vitest";
import {BrowserRouter, Outlet, Route, Routes} from "react-router";
import type {ApiClient} from "../api/client";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import type {Shell} from "../shell/Layout";
import {ToastProvider} from "../ui";
import {BoardPage} from "./BoardPage";
import type {BoardTask} from "./boardModel";
import {Overview} from "./Overview";

const inFocus: BoardTask = {
  id: "work",
  project_id: "project",
  project: "Internal IT",
  key: "IT-0001",
  title: "Investigate outage",
  priority: "normal",
  status: "in_progress",
  assignee: "tester",
  due_date: null,
  milestone_id: null,
  board_position: null,
  blocked: false,
  checklist_done: 0,
  checklist_total: 0,
  comments: 0,
};
const backlog: BoardTask = {...inFocus, id: "backlog", key: "IT-0002", title: "Optional tidy up", status: "backlog"};
const shell = {
  account: "tester",
  wid: "ws",
  pid: null,
  workspace: undefined,
  projects: [{id: "project", name: "Internal IT", key: "IT", status: "active", description: "", workspace_id: "ws"}],
  projectsLoaded: true,
  loadFailed: false,
  color: () => "",
} satisfies Shell;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens the Today Focus link with only the server's Focus tasks, and can clear that filter", async () => {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
  history.replaceState(null, "", "/w/ws");
  const api = {
    get: vi.fn(async (path: string) => {
      if (path.endsWith("/dashboard"))
        return {
          today: "2026-12-16",
          counts: {open: 2, focus: 1, blocked: 0, overdue: 0, review: 0, done: 0},
          focus: [inFocus],
          overdue: [],
          blocked: [],
          review: [],
        };
      if (path.includes("/planning?")) {
        const mode = new URLSearchParams(path.split("?")[1]).get("mode");
        return {tasks: mode === "focus" ? [inFocus] : [inFocus, backlog], has_more: false};
      }
      return [];
    }),
  };
  const queryClient = createQueryClient();
  render(
    <ApiProvider client={api as unknown as ApiClient} queryClient={queryClient}>
      <I18nProvider initial="en">
        <ToastProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/w/ws" element={<Outlet context={shell} />}>
                <Route index element={<Overview />} />
                <Route path="board" element={<BoardPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );

  const user = userEvent.setup();
  await user.click(await screen.findByRole("link", {name: "Up next"}));
  await screen.findByRole("link", {name: /Investigate outage/});
  expect(screen.queryByRole("link", {name: /Optional tidy up/})).toBeNull();

  const active = screen.getByRole("button", {name: "Up next", pressed: true});
  await user.click(active);
  await screen.findByRole("link", {name: /Optional tidy up/});
  expect(screen.queryByRole("button", {name: "Up next"})).toBeNull();
  queryClient.clear();
});
