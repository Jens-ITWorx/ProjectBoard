// @vitest-environment jsdom
import {cleanup, render, screen, waitFor} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, describe, expect, it, vi} from "vitest";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {TaskPlan} from "./TaskPlan";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider} from "./i18n";
import {ToastProvider} from "./ui";

afterEach(cleanup);

const subject = "a".repeat(64);
const path = "/projects/p/tasks/t/hermes-auto";

function setup({
  assigned = false,
  hermes = false,
  canEdit = true,
  viewer = false,
  mismatch = false,
  failRead = false,
  failWrite = false,
  mode = "labeled" as "all" | "labeled" | null,
} = {}) {
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  const assignee = assigned || hermes ? subject : null;
  const routing = {enabled: hermes, can_edit: canEdit, assignee, assigned_to_hermes: hermes, hermes_mode: mode};
  const get = vi.fn(async (url: string) => {
    if (url === path) {
      if (failRead) {
        failRead = false;
        throw new Error("Offline");
      }
      return {...routing, assignee: mismatch ? subject : assignee};
    }
    if (url.endsWith("/plan")) return {assignee, due_date: null, milestone_id: null};
    if (url.endsWith("/planning-members")) return assigned ? [{subject, name: "Eva"}] : [];
    if (url.endsWith("/roadmap")) return [];
    throw new Error("Unexpected route");
  });
  const put = vi.fn(async (_url: string, body: {enabled: boolean}) => {
    if (failWrite) throw new Error("Save failed");
    routing.enabled = body.enabled;
    return {...routing};
  });
  render(
    <I18nProvider initial="en">
      <ApiProvider client={{get, put} as unknown as ApiClient} queryClient={queryClient}>
        <MemoryRouter>
          <ToastProvider>
            <Routes>
              <Route
                element={
                  <Outlet
                    context={{workspace: {role: viewer ? "viewer" : "owner"}, projects: [{id: "p", status: "active"}]}}
                  />
                }
              >
                <Route path="*" element={<TaskPlan wid="w" pid="p" tid="t" />} />
              </Route>
            </Routes>
          </ToastProvider>
        </MemoryRouter>
      </ApiProvider>
    </I18nProvider>,
  );
  return {put, user: userEvent.setup()};
}

describe("PB-2001 Hermes routing", () => {
  it("uses the keyboard to change only the label and preserves another assignee", async () => {
    const {user, put} = setup({assigned: true});
    const control = await screen.findByRole<HTMLInputElement>("switch", {name: "hermes-auto"});
    control.focus();
    await user.keyboard(" ");
    await waitFor(() => expect(control.checked).toBe(true));
    expect(put.mock.calls).toEqual([[path, {enabled: true}]]);
    expect(screen.getByText("Eva remains assigned. Hermes cannot take over.")).toBeTruthy();
    expect(screen.getByDisplayValue("Eva")).toBeTruthy();
  });

  it("explains eligibility only when unassigned", async () => {
    const {user, put} = setup();
    await user.click(await screen.findByRole("switch"));
    expect(await screen.findByText("Hermes may pick up this task when it is ready.")).toBeTruthy();
    await user.click(screen.getByRole("switch"));
    await waitFor(() => expect(put).toHaveBeenLastCalledWith(path, {enabled: false}));
  });

  it("shows assigned Hermes even outside the member list and respects read-only responses", async () => {
    const {user, put} = setup({hermes: true, canEdit: false});
    const control = await screen.findByRole<HTMLInputElement>("switch");
    expect(control.disabled).toBe(true);
    expect(screen.getByDisplayValue("Hermes")).toBeTruthy();
    expect(screen.getByText("Assigned to Hermes.")).toBeTruthy();
    expect(screen.queryByText(subject)).toBeNull();
    await user.click(control);
    expect(put).not.toHaveBeenCalled();
  });

  it("does not grant access when a viewer gets an unexpected editable response", async () => {
    const {user, put} = setup({viewer: true});
    const control = await screen.findByRole<HTMLInputElement>("switch");
    expect(control.disabled).toBe(true);
    await user.click(control);
    expect(put).not.toHaveBeenCalled();
  });

  it("does not offer automatic pickup when the plan has become stale", async () => {
    const {put} = setup({mismatch: true});
    expect(await screen.findByText("The assignment has changed. Refresh the plan.")).toBeTruthy();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(put).not.toHaveBeenCalled();
  });

  it("keeps the previous state after an unsuccessful save and allows retrying a failed read", async () => {
    const {user, put} = setup({failRead: true, failWrite: true});
    await user.click(await screen.findByRole("button", {name: "Try again"}));
    const control = await screen.findByRole<HTMLInputElement>("switch");
    await user.click(control);
    expect(await screen.findByText("Save failed")).toBeTruthy();
    expect(control.checked).toBe(false);
    expect(put).toHaveBeenCalledTimes(1);
  });
});

describe("PB-2002 Hermes task mode", () => {
  it("shows that Hermes takes the unassigned card without offering a label that changes nothing", async () => {
    const {put} = setup({mode: "all"});
    expect(
      await screen.findByText("Hermes picks up this task from the board when it is ready (mode: all tasks)."),
    ).toBeTruthy();
    expect(screen.queryByRole("switch", {name: "hermes-auto"})).toBeNull();
    expect(put).not.toHaveBeenCalled();
  });

  it("keeps another person's card out of Hermes' hands in all-tasks mode", async () => {
    setup({assigned: true, mode: "all"});
    expect(await screen.findByText("Eva remains assigned. Hermes cannot take over.")).toBeTruthy();
  });

  it("hides Hermes routing when no Hermes worker may claim in the project", async () => {
    setup({mode: null});
    await waitFor(() => expect(screen.queryByText("Loading…")).toBeNull());
    expect(screen.queryByRole("switch", {name: "hermes-auto"})).toBeNull();
    expect(screen.queryByText(/Hermes/)).toBeNull();
  });
});
