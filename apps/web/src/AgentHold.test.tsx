// @vitest-environment jsdom
import {cleanup, render, screen, waitFor, within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {AgentHold} from "./AgentHold";
import {ApiError, type ApiClient} from "./api/client";
import type {Task} from "./api/queries";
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

const task = {id: "t1", key: "PB-0001", title: "Report", status: "in_progress"} as Task;
const event = (action: string, minutesAgo: number, tid = "t1") => ({
  id: action + minutesAgo + tid,
  action,
  agent: {subject: "hermes:svc", name: "Hermes"},
  task: {id: tid, key: "PB", title: ""},
  note: "",
  created_at: new Date(Date.now() - minutesAgo * 60_000).toISOString(),
});

function setup(events: object[], {role = "owner", del = vi.fn(async (_path: string) => {}), shown = task} = {}) {
  const get = vi.fn(async (_path: string) => events);
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  render(
    <I18nProvider initial="en">
      <ApiProvider client={{get, del} as unknown as ApiClient} queryClient={queryClient}>
        <ToastProvider>
          <MemoryRouter>
            <Routes>
              <Route element={<Outlet context={{workspace: {role}, projects: []}} />}>
                <Route index element={<AgentHold wid="w1" pid="p1" task={shown} />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </ApiProvider>
    </I18nProvider>,
  );
  return {get, del, user: userEvent.setup()};
}

it("lets an owner take a task back from the agent that holds it, after asking", async () => {
  // The server records nothing when the claim had just lapsed: the old event then stays the last one.
  const {get, del, user} = setup([event("claim", 1, "other"), event("heartbeat", 2), event("claim", 6)]);
  await user.click(await screen.findByRole("button", {name: "Release task"}));
  expect(del).not.toHaveBeenCalled();
  const dialog = screen.getByRole("dialog", {name: "Release this task?"});
  expect(dialog.textContent).toContain("Hermes stops working on it");
  await user.click(within(dialog).getByRole("button", {name: "Release task"}));
  expect(del).toHaveBeenCalledExactlyOnceWith("/projects/p1/tasks/t1/lease");
  expect(await screen.findByText("PB-0001 released")).toBeTruthy();
  expect(screen.queryByRole("button", {name: "Release task"})).toBeNull();
  expect(get).toHaveBeenCalledTimes(2);
});

it("keeps the question open with the reason when releasing fails", async () => {
  const del = vi.fn().mockRejectedValue(new ApiError(403, "Workspace access denied", "Forbidden"));
  const {user} = setup([event("claim", 1)], {del});
  await user.click(await screen.findByRole("button", {name: "Release task"}));
  const dialog = screen.getByRole("dialog");
  await user.click(within(dialog).getByRole("button", {name: "Release task"}));
  expect(await within(dialog).findByRole("alert")).toBeTruthy();
  expect(screen.queryByText("PB-0001 released")).toBeNull();
});

it.each(["handoff", "block", "changed", "propose"])("offers nothing after %s", async action => {
  const {get} = setup([event(action, 1), event("claim", 2)]);
  await waitFor(() => expect(get).toHaveBeenCalled());
  await Promise.resolve();
  expect(screen.queryByRole("note")).toBeNull();
});

it("offers nothing when the last claim must have lapsed", async () => {
  const {get} = setup([event("claim", 31)]);
  await waitFor(() => expect(get).toHaveBeenCalled());
  await Promise.resolve();
  expect(screen.queryByRole("note")).toBeNull();
});

it.each([{role: "member"}, {shown: {...task, status: "done"} as Task}])("does not even ask for %o", options => {
  const {get} = setup([event("claim", 1)], options);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole("note")).toBeNull();
});
