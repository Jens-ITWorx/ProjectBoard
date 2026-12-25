// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {MemoryRouter, Route, Routes, useLocation} from "react-router";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {ApiClient} from "../api/client";
import type {Project} from "../api/queries";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import {recent} from "../routes";
import {Palette} from "./Palette";

const projects = [
  {id: "p1", key: "WEB", name: "Website relaunch"},
  {id: "p2", key: "APP", name: "Mobile app"},
] as Project[];

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname + JSON.stringify(location.state ?? null)}</div>;
}

function setup(search: unknown[] = [], tasks: unknown[] = []) {
  const get = vi.fn(async (path: string) => {
    if (path.includes("/search?q=")) return search;
    if (path.includes("/shortcuts?")) return tasks;
    throw new Error("unexpected GET " + path);
  });
  const pages = vi.fn(async () => tasks);
  const onClose = vi.fn();
  const onSwitchProject = vi.fn();
  const onNewTask = vi.fn();
  render(
    <MemoryRouter initialEntries={["/w/w1/p/p1"]}>
      <I18nProvider initial="en">
        <ApiProvider client={{get, pages} as unknown as ApiClient} queryClient={createQueryClient()}>
          <Routes>
            <Route
              path="*"
              element={
                <>
                  <Palette
                    wid="w1"
                    pid="p1"
                    projects={projects}
                    onSwitchProject={onSwitchProject}
                    onNewTask={onNewTask}
                    onClose={onClose}
                  />
                  <Where />
                </>
              }
            />
          </Routes>
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
  const input = screen.getByRole("combobox");
  const options = () => screen.queryAllByRole("option");
  const selected = () => options().find(o => o.getAttribute("aria-selected") === "true");
  const key = (k: string) => fireEvent.keyDown(input, {key: k});
  return {input, options, selected, key, onClose, onSwitchProject, onNewTask, get};
}

beforeEach(() => {
  localStorage.clear();
  // jsdom has no modal dialogs; open it so its content is in the accessibility tree like in a browser.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
});
afterEach(cleanup);

describe("command palette", () => {
  it("is usable with the keyboard only: move, wrap and run", () => {
    const {input, options, selected, key, onClose, onSwitchProject} = setup();
    expect(options().map(o => o.textContent)).toEqual(["New taskWebsite relaunch", "Switch to Mobile appAPP"]);
    expect(input.getAttribute("aria-activedescendant")).toBe(selected()!.id);
    key("ArrowDown");
    expect(selected()!.textContent).toContain("Switch to Mobile app");
    key("ArrowDown"); // wraps to the first
    expect(selected()!.textContent).toContain("New task");
    key("ArrowUp"); // wraps to the last option
    expect(selected()!.textContent).toContain("Switch to Mobile app");
    key("Home");
    expect(selected()!.textContent).toContain("New task");
    key("End");
    key("Enter");
    expect(onSwitchProject).toHaveBeenCalledWith("p2");
    expect(onClose).toHaveBeenCalled();
    expect(recent.list("w1")).toEqual([{kind: "project", id: "p2"}]);
  });

  it("groups search results by type and opens a task with Enter", async () => {
    const {input, key, selected} = setup([
      {kind: "project", id: "p2", project_id: "p2", title: "Mobile app"},
      {kind: "task", id: "t1", project_id: "p1", title: "WEB-0001 · Login fix"},
      {kind: "evidence", id: "e1", project_id: "p1", task_id: "t1", title: "ci · run 1"},
      {kind: "repository", id: "r1", project_id: null, title: "org/login"},
    ]);
    fireEvent.change(input, {target: {value: "login"}});
    const list = screen.getByRole("listbox");
    await waitFor(() => expect(within(list).getByRole("group", {name: "Tasks"})).toBeTruthy());
    expect(
      within(list)
        .getAllByRole("group")
        .map(
          g =>
            g.getAttribute("aria-labelledby") &&
            document.getElementById(g.getAttribute("aria-labelledby")!)!.textContent,
        ),
    ).toEqual(["Tasks", "Evidence", "Repositories", "Actions"]);
    // The search's project result is not repeated: projects come from the switch list (none match "login").
    expect(screen.queryByText("Mobile app")).toBeNull();
    expect(selected()!.textContent).toBe("WEB-0001 · Login fix");
    key("Enter");
    expect(screen.getByTestId("where").textContent).toBe('/w/w1/p/p1/t/t1{"inApp":true}');
    expect(recent.list("w1")[0]).toEqual({kind: "task", id: "t1", pid: "p1"});
  });

  it("opens the task whose key was typed first, also by number inside the project (PB-1406)", async () => {
    const {input, key, selected, get} = setup([
      {kind: "task", id: "t3", project_id: "p1", title: "WEB-0003 · Betaalpagina", exact: true},
    ]);
    fireEvent.change(input, {target: {value: "3"}});
    const list = screen.getByRole("listbox");
    await waitFor(() => expect(within(list).getByRole("group", {name: "Go to task"})).toBeTruthy());
    expect(get).toHaveBeenCalledWith("/workspaces/w1/search?q=3&project=p1", expect.anything());
    expect(selected()!.textContent).toBe("WEB-0003 · Betaalpagina");
    key("Enter");
    expect(screen.getByTestId("where").textContent).toBe('/w/w1/p/p1/t/t3{"inApp":true}');
  });

  it("creates a task from the typed text and switches projects", async () => {
    const {input, key, onSwitchProject, onNewTask, selected} = setup();
    fireEvent.change(input, {target: {value: "Fix footer"}});
    await waitFor(() => expect(selected()!.textContent).toContain("New task: “Fix footer”"));
    key("Enter");
    expect(onNewTask).toHaveBeenCalledWith("Fix footer");
    cleanup();
    const second = setup();
    fireEvent.change(second.input, {target: {value: "mobile"}});
    expect(second.selected()!.textContent).toContain("Switch to Mobile app");
    second.key("Enter");
    expect(second.onSwitchProject).toHaveBeenCalledWith("p2");
    expect(onSwitchProject).not.toHaveBeenCalled();
  });

  it("shows recent items for an empty query and says when nothing matches", async () => {
    recent.add("w1", {kind: "page", id: "board"});
    recent.add("w1", {kind: "task", id: "t1", pid: "p1"});
    recent.add("w1", {kind: "project", id: "p2"});
    const {input} = setup([], [{id: "t1", key: "WEB-0001", title: "Login fix"}]);
    const group = await screen.findByRole("group", {name: "Recent"});
    await waitFor(() =>
      expect(
        within(group)
          .getAllByRole("option")
          .map(o => o.textContent),
      ).toEqual(["Mobile appProject", "WEB-0001 · Login fixTask", "BoardPage"]),
    );
    fireEvent.change(input, {target: {value: "x"}});
    expect(screen.getByRole("status").textContent).toMatch(/one more character/);
    fireEvent.change(input, {target: {value: "zzz"}});
    await act(async () => {
      await new Promise(r => setTimeout(r, 300));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Nothing found for “zzz”."));
  });
});
