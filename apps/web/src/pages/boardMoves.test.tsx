// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {BrowserRouter, Outlet, Route, Routes} from "react-router";
import {ApiError, type ApiClient} from "../api/client";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import type {Shell} from "../shell/Layout";
import {ToastProvider} from "../ui";
import {BoardPage} from "./BoardPage";
import type {BoardTask} from "./boardModel";
import {isOpen} from "./TaskCard";

// Counts how often each card really renders; the card itself is the real one.
const renders = vi.hoisted(() => new Map<string, number>());
vi.mock("./TaskCard", async importOriginal => {
  const actual = await importOriginal<typeof import("./TaskCard")>();
  const {createElement, memo} = await import("react");
  type Props = import("react").ComponentProps<typeof actual.TaskCard>;
  const Counted = (props: Props) => {
    renders.set(props.task.id, (renders.get(props.task.id) ?? 0) + 1);
    return createElement(actual.TaskCard, props);
  };
  return {...actual, TaskCard: memo(Counted)};
});

const base: BoardTask = {
  id: "a",
  project_id: "project",
  project: "Internal IT",
  key: "IT-0001",
  title: "First card",
  priority: "normal",
  status: "ready",
  assignee: null,
  due_date: null,
  milestone_id: null,
  board_position: 0,
  blocked: false,
  checklist_done: 0,
  checklist_total: 0,
  comments: 0,
};
const cardA = base;
const cardB: BoardTask = {...base, id: "b", key: "IT-0002", title: "Second card", board_position: 1};
const finished: BoardTask = {...base, id: "d", key: "IT-0003", title: "Finished card", status: "done"};

const shell = {
  account: "tester",
  wid: "ws",
  pid: null,
  workspace: {id: "ws", name: "Workspace", role: "owner"},
  projects: [{id: "project", name: "Internal IT", key: "IT", status: "active", description: "", workspace_id: "ws"}],
  projectsLoaded: true,
  loadFailed: false,
  color: () => "",
} satisfies Shell;

type Put = {
  url: string;
  body: {status: string; expected_status: string};
  settle: (ok: boolean, refusal?: ApiError) => void;
};

/** A server that answers board moves only when the test says so. */
function mount(tasks: BoardTask[], url = "/w/ws/board") {
  const server = tasks.map(x => ({...x}));
  const puts: Put[] = [];
  const plans: URLSearchParams[] = [];
  const api = {
    get: vi.fn(async (path: string) => {
      if (path.includes("/planning?")) {
        const query = new URLSearchParams(path.split("?")[1]);
        plans.push(query);
        const rows = server.filter(x => query.get("only") !== "open" || isOpen(x.status));
        return {tasks: rows.map(x => ({...x})), has_more: false};
      }
      if (path.startsWith("/projects/")) throw new ApiError(404, "Task not found", "Task not found");
      return [];
    }),
    put: vi.fn(
      (path: string, body: Put["body"]) =>
        new Promise((resolve, reject) =>
          puts.push({
            url: path,
            body,
            settle: (ok, refusal = new ApiError(409, "Task changed", "Task changed")) => {
              const row = server.find(x => x.id === path.split("/")[4])!;
              if (ok && row.status === body.expected_status) {
                row.status = body.status as BoardTask["status"];
                resolve({});
              } else reject(refusal);
            },
          }),
        ),
    ),
  };
  history.replaceState(null, "", url);
  render(
    <ApiProvider client={api as unknown as ApiClient} queryClient={createQueryClient()}>
      <I18nProvider initial="en">
        <ToastProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/w/ws" element={<Outlet context={shell} />}>
                <Route path="board" element={<BoardPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  return {api, puts, plans, server};
}

const column = (name: RegExp) => within(screen.getByRole("region", {name}));
const settle = (put: Put, ok: boolean, refusal?: ApiError) => act(async () => put.settle(ok, refusal));

beforeEach(() => {
  renders.clear();
  vi.stubGlobal("matchMedia", () => ({matches: false, addEventListener: () => {}, removeEventListener: () => {}}));
  Element.prototype.scrollIntoView = () => {};
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("sends one move for a double click and keeps the card where the server put it (M11)", async () => {
  const {puts} = mount([cardA]);
  const next = await screen.findByRole("button", {name: "IT-0001 to In progress"});
  fireEvent.click(next);
  fireEvent.click(next);
  await waitFor(() => expect(puts).toHaveLength(1));
  expect(puts[0].body).toMatchObject({status: "in_progress", expected_status: "ready"});
  expect(column(/^In progress/).getByText("First card")).toBeTruthy();
  await settle(puts[0], true);
  await waitFor(() => expect(column(/^In progress/).getByText("First card")).toBeTruthy());
  expect(puts).toHaveLength(1);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("ignores a second Alt+Arrow while the first move of that card is on its way (M11)", async () => {
  const {puts} = mount([cardA]);
  const link = await screen.findByRole("link", {name: /IT-0001/});
  fireEvent.keyDown(link, {key: "ArrowRight", altKey: true});
  fireEvent.keyDown(link, {key: "ArrowRight", altKey: true});
  await waitFor(() => expect(puts).toHaveLength(1));
  await settle(puts[0], true);
  // Once the first move is done, the next press moves on from where the card is now.
  fireEvent.keyDown(screen.getByRole("link", {name: /IT-0001/}), {key: "ArrowRight", altKey: true});
  await waitFor(() => expect(puts).toHaveLength(2));
  expect(puts[1].body).toMatchObject({status: "verification", expected_status: "in_progress"});
});

it("puts only the refused card back and leaves another card's move alone (M11)", async () => {
  const {puts, server} = mount([cardA, cardB]);
  fireEvent.click(await screen.findByRole("button", {name: "IT-0001 to In progress"}));
  fireEvent.click(screen.getByRole("button", {name: "IT-0002 to In progress"}));
  await waitFor(() => expect(puts).toHaveLength(2));
  // Someone else moved the first card meanwhile: the server refuses this move.
  server[0].status = "backlog";
  await settle(puts[0], false);
  expect(column(/^Ready/).getByText("First card")).toBeTruthy();
  expect(column(/^In progress/).getByText("Second card")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("IT-0001");
  // After the last answer the board shows what the server has.
  await settle(puts[1], true);
  await waitFor(() => expect(column(/^Backlog/).getByText("First card")).toBeTruthy());
  expect(column(/^In progress/).getByText("Second card")).toBeTruthy();
});

it("sends one undo for a double click on Undo (M11)", async () => {
  const {puts} = mount([cardA]);
  fireEvent.click(await screen.findByRole("button", {name: "IT-0001 to In progress"}));
  await waitFor(() => expect(puts).toHaveLength(1));
  await settle(puts[0], true);
  const undo = await screen.findByRole("button", {name: "Undo"});
  fireEvent.click(undo);
  fireEvent.click(undo);
  await waitFor(() => expect(puts).toHaveLength(2));
  expect(puts[1].body).toMatchObject({status: "ready", expected_status: "in_progress"});
  await settle(puts[1], true);
  await waitFor(() => expect(column(/^Ready/).getByText("First card")).toBeTruthy());
  expect(puts).toHaveLength(2);
});

it.each([
  {to: "Done", status: "done"},
  {to: "Cancelled", status: "cancelled"},
])("undoes a move to $to, also once the board shows finished work (PB-2103)", async ({status}) => {
  const {puts} = mount([{...cardA, status: "verification"}, finished]);
  const card = (await screen.findByText("First card")).closest<HTMLElement>("[data-card-id]")!;
  if (status === "done") fireEvent.click(within(card).getByRole("button", {name: "IT-0001 to Done"}));
  else {
    // jsdom has no popovers: say what the browser says when the card's menu opens.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    const menu = document.getElementById(
      within(card).getByRole("button", {name: "Actions for IT-0001"}).getAttribute("popovertarget")!,
    )!;
    fireEvent(menu, Object.assign(new Event("toggle"), {newState: "open"}));
    fireEvent.change(await screen.findByLabelText("Column"), {target: {value: "cancelled"}});
  }
  await waitFor(() => expect(puts).toHaveLength(1));
  expect(puts[0].body).toMatchObject({status, expected_status: "verification"});
  await settle(puts[0], true);
  // The refresh after the move has landed: the board now shows finished work, from another query than before.
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  await waitFor(() => expect(column(/^Verification/).queryByText("First card")).toBeNull());
  fireEvent.click(screen.getByRole("button", {name: "Undo"}));
  await waitFor(() => expect(puts).toHaveLength(2));
  expect(puts[1].body).toMatchObject({status: "verification", expected_status: status});
  await settle(puts[1], true);
  await waitFor(() => expect(column(/^Verification/).getByText("First card")).toBeTruthy());
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says so when the server refuses an undo (PB-2103)", async () => {
  const {puts, server} = mount([cardA, cardB]);
  fireEvent.click(await screen.findByRole("button", {name: "IT-0001 to In progress"}));
  await waitFor(() => expect(puts).toHaveLength(1));
  await settle(puts[0], true);
  server[0].status = "backlog";
  fireEvent.click(await screen.findByRole("button", {name: "Undo"}));
  await waitFor(() => expect(puts).toHaveLength(2));
  await settle(puts[1], true);
  expect((await screen.findByRole("alert")).textContent).toContain("IT-0001");
});

it("shows no empty message when a move fails on an expired session (PB-2103)", async () => {
  const {puts} = mount([cardA]);
  fireEvent.click(await screen.findByRole("button", {name: "IT-0001 to In progress"}));
  await waitFor(() => expect(puts).toHaveLength(1));
  await settle(puts[0], false, new ApiError(401, null, "expired"));
  // The card is back and only the app's sign-in banner (not part of this page) explains why.
  await waitFor(() => expect(column(/^Ready/).getByText("First card")).toBeTruthy());
  expect(screen.queryByRole("alert")).toBeNull();
});

it("survives a ?task= that is no valid selector (PB-2103)", async () => {
  vi.useFakeTimers({shouldAdvanceTime: true});
  try {
    mount([cardA], "/w/ws/board?task=" + encodeURIComponent('"]'));
    expect(await screen.findByText("First card")).toBeTruthy();
    await act(async () => vi.advanceTimersByTimeAsync(200));
    expect(screen.getByText("First card")).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});

it("loads open cards first and finished work only when asked (M15)", async () => {
  const {plans} = mount([cardA, finished]);
  await screen.findByText("First card");
  expect(plans.every(q => q.get("only") === "open")).toBe(true);
  expect(screen.queryByText("Finished card")).toBeNull();
  // The Done column does not claim to be empty; it offers to load its cards.
  expect(column(/^Done$/).queryByText("Still empty")).toBeNull();
  fireEvent.click(column(/^Done$/).getByRole("button", {name: "Show done and cancelled tasks"}));
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  expect(plans.at(-1)!.get("only")).toBeNull();
  // The board keeps this out of the address.
  expect(new URLSearchParams(location.search).get("closed")).toBeNull();
  // The open cards stayed on screen meanwhile and are still there.
  expect(column(/^Ready/).getByText("First card")).toBeTruthy();
});

it("loads finished work when a card is moved to Done (M15)", async () => {
  const {puts, plans} = mount([{...cardA, status: "verification"}, finished]);
  fireEvent.click(await screen.findByRole("button", {name: "IT-0001 to Done"}));
  await waitFor(() => expect(puts).toHaveLength(1));
  await settle(puts[0], true);
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  expect(column(/^Done/).getByText("First card")).toBeTruthy();
  expect(plans.at(-1)!.get("only")).toBeNull();
});

it("loads finished work for a finished task opened by its link (M15)", async () => {
  const {plans} = mount([cardA, finished], "/w/ws/board?task=d");
  await waitFor(() => expect(new URLSearchParams(location.search).get("closed")).toBe("1"));
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  expect(plans.some(q => q.get("only") === null)).toBe(true);
  expect(screen.queryByText("This task does not exist (anymore).")).toBeNull();
});

it("re-renders only the cards whose own props change (M15)", async () => {
  const {puts} = mount([cardA, cardB]);
  await screen.findByText("Second card");
  await waitFor(() => expect(screen.getByRole("button", {name: "IT-0002 to In progress"})).toBeTruthy());
  const before = new Map(renders);
  // The board re-renders (the filter panel opens) but no card changes.
  fireEvent.click(screen.getByRole("button", {name: "Filters"}));
  expect(renders).toEqual(before);
  // Moving one card re-renders that card, not its neighbour.
  fireEvent.click(screen.getByRole("button", {name: "IT-0001 to In progress"}));
  await waitFor(() => expect(puts).toHaveLength(1));
  expect(renders.get("a")).toBeGreaterThan(before.get("a")!);
  expect(renders.get("b")).toBe(before.get("b"));
});

it("keeps focus on a card that Alt+Arrow moved, also when the server refuses the move (PB-1702)", async () => {
  const {puts} = mount([cardA]);
  const link = await screen.findByRole("link", {name: /IT-0001/});
  link.focus();
  fireEvent.keyDown(link, {key: "ArrowRight", altKey: true});
  await waitFor(() => expect(puts).toHaveLength(1));
  const moved = () => column(/^In progress/).getByRole("link", {name: /IT-0001/});
  await waitFor(() => expect(document.activeElement).toBe(moved()));
  await settle(puts[0], true);
  await waitFor(() => expect(puts.length === 1 && document.activeElement === moved()).toBe(true));
  // A refused move goes back, and the card keeps focus there.
  fireEvent.keyDown(moved(), {key: "ArrowRight", altKey: true});
  await waitFor(() => expect(puts).toHaveLength(2));
  await waitFor(() =>
    expect(document.activeElement).toBe(column(/^Verification/).getByRole("link", {name: /IT-0001/})),
  );
  await settle(puts[1], false);
  await waitFor(() => expect(document.activeElement).toBe(moved()));
});

it("shows finished work at once when a board has no open cards (M15)", async () => {
  const {plans} = mount([finished]);
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  expect(plans[0].get("only")).toBe("open");
  expect(plans.at(-1)!.get("only")).toBeNull();
});

it("loads finished work when a phone reaches the Done tab, and does not count it before (M15)", async () => {
  vi.stubGlobal("matchMedia", () => ({matches: true, addEventListener: () => {}, removeEventListener: () => {}}));
  Element.prototype.scrollTo = () => {};
  const {plans} = mount([cardA, finished]);
  await screen.findByText("First card");
  const tab = screen.getByRole("button", {name: "Done"});
  expect(tab.querySelector(".num")).toBeNull();
  expect(screen.getByRole("button", {name: "Ready 1"})).toBeTruthy();
  fireEvent.click(tab);
  expect(await column(/^Done/).findByText("Finished card")).toBeTruthy();
  expect(plans.at(-1)!.get("only")).toBeNull();
  expect(screen.getByRole("button", {name: "Done 1"})).toBeTruthy();
});
