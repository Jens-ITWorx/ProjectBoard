// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {useState, type ReactNode} from "react";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider} from "./i18n";
import {Integrations} from "./Integrations";
import {undoBulk} from "./pages/TaskTable";
import {Repositories} from "./Repositories";
import {ConfirmButton, Dialog, OfflineBanner, ToastProvider, useToast} from "./ui";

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

function setup(routes: Record<string, unknown>, node: ReactNode, post = vi.fn(async () => ({}))) {
  const put = vi.fn(async (_path: string, body?: unknown) => body ?? {});
  const del = vi.fn(async () => undefined);
  const lookup = async (path: string) => {
    const hit = Object.entries(routes).find(([prefix]) => path.startsWith(prefix));
    if (!hit) throw new Error("unexpected GET " + path);
    return hit[1];
  };
  const client = {get: vi.fn(lookup), pages: vi.fn(lookup), post, put, del} as unknown as ApiClient;
  render(
    <MemoryRouter>
      <I18nProvider initial="en">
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
  return {post, put, del};
}

const repo = {id: "r1", full_name: "org/zeta", default_branch: "main", private: false, provider: "gitea"};

describe("undo", () => {
  it("offers Undo after unlinking a repository and links it again", async () => {
    const {put, del} = setup(
      {
        "/workspaces/w1/repositories": [repo],
        "/projects/p1/repositories": [repo],
        "/projects/p1/repository-activity": [],
        "/projects/p1/issue-sync": {enabled: false},
        "/projects/p1/tasks": [],
      },
      <Repositories wid="w1" pid="p1" canManage />,
    );
    fireEvent.click(await screen.findByRole("button", {name: "Unlink"}));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/projects/p1/repositories/r1"));
    const toast = await screen.findByText("org/zeta unlinked from this project");
    fireEvent.click(within(toast.parentElement!).getByRole("button", {name: "Undo"}));
    await waitFor(() => expect(put).toHaveBeenCalledWith("/projects/p1/repositories/r1"));
    expect(await screen.findByText("Undone")).toBeTruthy();
  });

  it("restores the old values of a bulk change, grouped per old value", () => {
    const rows = [
      {id: "a", status: "backlog", priority: "high", assignee: "bob"},
      {id: "b", status: "ready", priority: "normal", assignee: null},
      {id: "c", status: "backlog", priority: "low", assignee: null},
    ] as never;
    expect(undoBulk({status: "done"}, rows, new Set(["a", "b", "c"]))).toEqual([
      {status: "backlog", task_ids: ["a", "c"]},
      {status: "ready", task_ids: ["b"]},
    ]);
    expect(undoBulk({assignee: "ann", set_assignee: true}, rows, new Set(["a", "b"]))).toEqual([
      {assignee: "bob", set_assignee: true, task_ids: ["a"]},
      {assignee: null, set_assignee: true, task_ids: ["b"]},
    ]);
    // A selected task that is not on this page: its old value is unknown, so no Undo.
    expect(undoBulk({status: "done"}, rows, new Set(["a", "zz"]))).toBeNull();
  });

  it("runs a toast's Undo once and removes the toast", () => {
    const undo = vi.fn();
    function Trigger() {
      const toast = useToast();
      return <button onClick={() => toast("WEB-1 is now Done", {action: {label: "Undo", run: undo}})}>go</button>;
    }
    render(
      <I18nProvider initial="en">
        <ToastProvider>
          <Trigger />
        </ToastProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByText("go"));
    fireEvent.click(screen.getByRole("button", {name: "Undo"}));
    expect(undo).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("WEB-1 is now Done")).toBeNull();
  });
});

describe("toasts and modal dialogs", () => {
  it("shows toasts inside an open dialog, where the page around it is inert, and back outside after", () => {
    function Page() {
      const toast = useToast();
      const [open, setOpen] = useState(true);
      return (
        <>
          {open && (
            <Dialog title="WEB-1" onClose={() => setOpen(false)}>
              <button onClick={() => toast("Saved", {action: {label: "Undo", run: () => {}}})}>save</button>
            </Dialog>
          )}
          <button onClick={() => toast("Outside")}>outside</button>
        </>
      );
    }
    render(
      <I18nProvider initial="en">
        <ToastProvider>
          <Page />
        </ToastProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByText("save"));
    const dialog = document.querySelector("dialog")!;
    expect(dialog.contains(screen.getByRole("button", {name: "Undo"}))).toBe(true);
    fireEvent.click(screen.getByRole("button", {name: "Close"}));
    expect(document.querySelector("dialog")).toBeNull();
    expect(screen.getByText("Saved").closest(".toasts")!.parentElement).toBe(document.body.firstElementChild);
  });
});

describe("confirmation", () => {
  it("asks before a destructive action; Cancel does nothing", async () => {
    const confirm = vi.fn(async () => true);
    render(
      <I18nProvider initial="en">
        <ConfirmButton
          aria-label="Delete Q3"
          title="Delete milestone?"
          message="The milestone “Q3” is removed permanently."
          confirmLabel="Delete"
          onConfirm={confirm}
        />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", {name: "Delete Q3"}));
    expect(screen.getByText("The milestone “Q3” is removed permanently.")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", {name: "Cancel"}));
    fireEvent.click(screen.getByRole("button", {name: "Cancel"}));
    expect(confirm).not.toHaveBeenCalled();
    expect(screen.queryByText("Delete milestone?")).toBeNull();
    fireEvent.click(screen.getByRole("button", {name: "Delete Q3"}));
    await act(async () => fireEvent.click(screen.getByRole("button", {name: "Delete"})));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Delete milestone?")).toBeNull();
  });

  it("keeps the dialog open with the error when the action fails", async () => {
    render(
      <I18nProvider initial="en">
        <ConfirmButton
          aria-label="Delete Q3"
          title="Delete milestone?"
          message="Gone for good."
          confirmLabel="Delete"
          error="Milestone still has tasks"
          onConfirm={async () => false}
        />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", {name: "Delete Q3"}));
    await act(async () => fireEvent.click(screen.getByRole("button", {name: "Delete"})));
    expect(screen.getByText("Delete milestone?")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Milestone still has tasks");
  });
});

describe("offline and busy states", () => {
  it("shows the offline banner while the browser is offline", () => {
    const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    render(
      <I18nProvider initial="nl">
        <OfflineBanner />
      </I18nProvider>,
    );
    expect(screen.queryByText("Je bent offline.")).toBeNull();
    onLine.mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));
    expect(screen.getByRole("status").textContent).toContain("Je bent offline.");
    onLine.mockReturnValue(true);
    act(() => void window.dispatchEvent(new Event("online")));
    expect(screen.queryByText("Je bent offline.")).toBeNull();
    onLine.mockRestore();
  });

  it("marks only the pressed button busy; the rest of the page stays usable", async () => {
    const post = vi.fn(() => new Promise(() => {}));
    setup(
      {
        "/projects/p1/integrations": [{id: "i1", source: "repopulse", enabled: true}],
        "/projects/p1/integration-health": [
          {id: "i1", source: "repopulse", enabled: true, native_configured: true, state: "waiting", counts: {}},
        ],
        "/projects/p1/integration-sync-history": {runs: []},
        "/projects/p1/integration-events": {events: []},
      },
      <Integrations pid="p1" />,
      post as never,
    );
    const sync = await screen.findByRole("button", {name: "Synchronize"});
    fireEvent.click(sync);
    await waitFor(() => expect(sync.getAttribute("aria-busy")).toBe("true"));
    expect(document.querySelector("fieldset")).toBeNull();
    expect((screen.getByRole("button", {name: "Disable"}) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getAllByRole("button", {name: "Enable"})[0] as HTMLButtonElement).disabled).toBe(false);
  });
});
