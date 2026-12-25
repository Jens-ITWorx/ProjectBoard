// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, expect, it, vi} from "vitest";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import type {ApiClient} from "../api/client";
import {ApiProvider, createQueryClient} from "../api/react";
import {I18nProvider} from "../i18n";
import {ToastProvider} from "../ui";
import {Composer} from "./BoardTools";
import {clearTaskDrafts} from "./useTask";

function mount(post: () => Promise<{key: string}>) {
  const request = vi.fn(post);
  const close = vi.fn();
  const api = {get: async () => [], post: request} as unknown as ApiClient;
  render(
    <ApiProvider client={api} queryClient={createQueryClient()}>
      <I18nProvider initial="en">
        <ToastProvider>
          <MemoryRouter>
            <Routes>
              <Route element={<Outlet context={{account: "operator", wid: "ws", projects: [], pid: "project"}} />}>
                <Route
                  index
                  element={
                    <>
                      <Composer pid="project" status="inbox" compose={close} />
                      <button type="button">Other board control</button>
                    </>
                  }
                />
              </Route>
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </I18nProvider>
    </ApiProvider>,
  );
  return {request, close, field: screen.getByRole("textbox") as HTMLTextAreaElement};
}

afterEach(() => {
  cleanup();
  clearTaskDrafts();
});

it("does not pull focus back from another control after a delayed save", async () => {
  let complete!: (task: {key: string}) => void;
  const pending = new Promise<{key: string}>(resolve => {
    complete = resolve;
  });
  const {request, field} = mount(() => pending);
  const user = userEvent.setup();
  await user.type(field, "First task{Enter}");
  expect(request).toHaveBeenCalledTimes(1);
  await user.clear(field);
  await user.type(field, "Next draft");
  const outside = screen.getByRole("button", {name: "Other board control"});
  await user.click(outside);
  await act(async () => {
    complete({key: "PB-1234"});
  });
  await screen.findByText(/PB-1234/);
  expect(document.activeElement).toBe(outside);
  expect(field.value).toBe("Next draft");
});

it("leaves Enter and Escape to the input method while composing a task title", async () => {
  const {request, close, field} = mount(async () => ({key: "PB-5678"}));
  fireEvent.change(field, {target: {value: "日本語"}});
  await act(async () => {
    fireEvent.keyDown(field, {key: "Enter", isComposing: true});
    fireEvent.keyDown(field, {key: "Escape", isComposing: true});
  });
  expect(request).not.toHaveBeenCalled();
  expect(close).not.toHaveBeenCalled();
  await act(async () => {
    fireEvent.keyDown(field, {key: "Enter"});
  });
  expect(request).toHaveBeenCalledWith("/projects/project/tasks", expect.objectContaining({title: "日本語"}));
  // Adding a task reports its column to the board; only Escape closes the composer.
  close.mockClear();
  fireEvent.keyDown(field, {key: "Escape"});
  expect(close).toHaveBeenCalledExactlyOnceWith(null);
});
