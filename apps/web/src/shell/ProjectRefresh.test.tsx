// @vitest-environment jsdom
import {QueryClient} from "@tanstack/react-query";
import {act, cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import {MemoryRouter, Route, Routes} from "react-router";
import {afterEach, expect, it, vi} from "vitest";
import {ApiError, type ApiClient} from "../api/client";
import {ApiProvider, keys} from "../api/react";
import {I18nProvider} from "../i18n";
import {ProjectGuard} from "../pages/ProjectPage";
import {ToastProvider} from "../ui";
import {WorkspaceLayout, useShell} from "./Layout";

afterEach(cleanup);

function Draft() {
  const shell = useShell();
  return <input aria-label="Task draft" data-ready={shell.projectsLoaded} />;
}

it("keeps a known project's open draft through a transient project refresh but not a refusal", async () => {
  const queryClient = new QueryClient({defaultOptions: {queries: {retry: false}}});
  let status = 200;
  const client = {
    get: vi.fn(async (path: string) => {
      if (path === "/workspaces") return [{id: "ws", name: "Team", role: "owner"}];
      if (path.endsWith("/notifications")) return {events: []};
      return [];
    }),
    post: vi.fn(async () => null),
    pages: vi.fn(async (path: string) => {
      if (path !== "/workspaces/ws/projects") throw new Error("Unexpected listing: " + path);
      if (status !== 200) throw new ApiError(status, null, "Catalog read failed");
      return [{id: "p1", name: "Inventory", description: "", key: "INV", status: "active", workspace_id: "ws"}];
    }),
  } as unknown as ApiClient;
  render(
    <ApiProvider client={client} queryClient={queryClient}>
      <I18nProvider initial="en">
        <ToastProvider>
          <MemoryRouter initialEntries={["/w/ws/p/p1/t/t1"]}>
            <Routes>
              <Route path="/w/:wid" element={<WorkspaceLayout user="Tester" account="me" onSignOut={vi.fn()} />}>
                <Route path="p/:pid" element={<ProjectGuard />}>
                  <Route path="t/:tid" element={<Draft />} />
                </Route>
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  const draft = (await screen.findByRole("textbox", {name: "Task draft"})) as HTMLInputElement;
  fireEvent.change(draft, {target: {value: "Keep my unsaved note"}});
  draft.focus();
  const refresh = async (value: number) => {
    status = value;
    await act(() => queryClient.refetchQueries({queryKey: keys.workspace("ws", "projects")}));
    await screen.findByRole("alert");
  };
  await refresh(503);
  expect(screen.queryByRole("textbox", {name: "Task draft"})).toBe(draft);
  expect(draft.value).toBe("Keep my unsaved note");
  expect(document.activeElement).toBe(draft);
  expect(draft.dataset.ready).toBe("true");
  await refresh(403);
  await waitFor(() => expect(screen.queryByRole("textbox", {name: "Task draft"})).toBeNull());
  queryClient.clear();
});
