// @vitest-environment jsdom
import {cleanup, render, screen, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, expect, it, vi} from "vitest";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import type {ApiClient} from "../api/client";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import type {Shell} from "../shell/Layout";
import {todayISO} from "../time";
import {ToastProvider} from "../ui";
import type {BoardTask} from "./boardModel";
import {Timeline} from "./Timeline";
import {toDay, toISO} from "./timelineModel";

const shell = {
  account: "tester",
  wid: "ws",
  pid: "project",
  workspace: undefined,
  projects: [{id: "project", name: "Internal IT", key: "IT", status: "active", description: "", workspace_id: "ws"}],
  projectsLoaded: true,
  loadFailed: false,
  color: () => "",
} satisfies Shell;
const task: BoardTask = {
  id: "task",
  project_id: "project",
  project: "Internal IT",
  key: "IT-0001",
  title: "Verify rollout",
  priority: "normal",
  status: "in_progress",
  assignee: null,
  due_date: todayISO(),
  milestone_id: null,
  board_position: null,
  blocked: false,
  checklist_done: 0,
  checklist_total: 0,
  comments: 0,
};
const roadmapData = [{id: "ms", name: "Pilot milestone", due_date: todayISO(), tasks: []}];
const cardsData = {tasks: [task], has_more: false};

function mount(cards: () => Promise<unknown>, roadmap: () => Promise<unknown>) {
  const api = {
    get: (path: string) => {
      if (path.includes("/planning?")) return cards();
      if (path.endsWith("/roadmap")) return roadmap();
      return Promise.resolve({tasks: [], has_more: false});
    },
  } as unknown as ApiClient;
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  render(
    <ApiProvider client={api} queryClient={queryClient}>
      <I18nProvider initial="en">
        <ToastProvider>
          <MemoryRouter>
            <Routes>
              <Route element={<Outlet context={shell} />}>
                <Route index element={<Timeline pid="project" />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  return queryClient;
}

afterEach(cleanup);

it("shows dated milestones even if tasks fail and retries only the task feed", async () => {
  const cards = vi.fn().mockRejectedValueOnce(new Error("Task feed unavailable")).mockResolvedValueOnce(cardsData);
  const roadmap = vi.fn().mockResolvedValue(roadmapData);
  const client = mount(cards, roadmap);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Task feed unavailable");
  await screen.findByRole("button", {name: /Pilot milestone/});
  await userEvent.click(within(alert).getByRole("button", {name: "Try again"}));
  await screen.findByRole("link", {name: /Verify rollout/});
  expect(cards).toHaveBeenCalledTimes(2);
  expect(roadmap).toHaveBeenCalledTimes(1);
  client.clear();
});

it("keeps dated tasks available and retries only the failed milestone feed", async () => {
  const cards = vi.fn().mockResolvedValue(cardsData);
  const roadmap = vi
    .fn()
    .mockRejectedValueOnce(new Error("Milestone feed unavailable"))
    .mockResolvedValueOnce(roadmapData);
  const client = mount(cards, roadmap);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Milestone feed unavailable");
  await screen.findByRole("link", {name: /Verify rollout/});
  await userEvent.click(within(alert).getByRole("button", {name: "Try again"}));
  await screen.findByRole("button", {name: /Pilot milestone/});
  expect(cards).toHaveBeenCalledTimes(1);
  expect(roadmap).toHaveBeenCalledTimes(2);
  client.clear();
});

it("keeps the visible dates anchored when the other feed extends the timeline", async () => {
  let complete!: (rows: typeof roadmapData) => void;
  const pendingRoadmap = new Promise<typeof roadmapData>(resolve => {
    complete = resolve;
  });
  const client = mount(
    () => Promise.resolve(cardsData),
    () => pendingRoadmap,
  );
  await screen.findByRole("link", {name: /Verify rollout/});
  await screen.findByText("Loading the rest of the timeline.");
  const region = screen.getByRole("group", {name: "Timeline"});
  const todayMarker = region.querySelector<HTMLElement>(".timeline-now")!;
  region.scrollLeft = 100;
  const visibleToday = parseFloat(todayMarker.style.left) - region.scrollLeft;
  complete([{...roadmapData[0], due_date: toISO(toDay(todayISO()) - 90)}]);
  await screen.findByRole("button", {name: /Pilot milestone/});
  expect(parseFloat(todayMarker.style.left) - region.scrollLeft).toBe(visibleToday);
  expect(screen.queryByText("Loading the rest of the timeline.")).toBeNull();
  client.clear();
});
