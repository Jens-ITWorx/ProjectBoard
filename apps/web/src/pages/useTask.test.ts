// @vitest-environment jsdom
import {act, cleanup, renderHook} from "@testing-library/react";
import {afterEach, expect, it, vi} from "vitest";
import {clearTaskDrafts, useDraft} from "./useTask";

const shell = vi.hoisted(() => ({account: "owner", wid: "ws"}));
vi.mock("../shell/Layout", () => ({useShell: () => shell}));
afterEach(() => {
  cleanup();
  clearTaskDrafts();
  shell.account = "owner";
});

it("only clears the submitted text, even when the response arrives after the next keystroke", () => {
  const {result} = renderHook(() => useDraft("quick/p"));
  act(() => result.current.set("first"));
  const sent = result.current;
  act(() => result.current.set("second"));
  act(() => sent.clear());
  expect(result.current.draft?.value).toBe("second");
  act(() => result.current.clear());
  expect(result.current.draft).toBeNull();
});

it("retains a failed edit and original version across remounts for the same account only", () => {
  const editor = renderHook(() => useDraft("description/t"));
  act(() => editor.result.current.set("", "original"));
  editor.unmount();
  const reopened = renderHook(() => useDraft("description/t"));
  expect(reopened.result.current.draft).toEqual({value: "", base: "original"});
  shell.account = "different";
  reopened.rerender();
  expect(reopened.result.current.draft).toBeNull();
  clearTaskDrafts();
  shell.account = "owner";
  reopened.rerender();
  expect(reopened.result.current.draft).toBeNull();
});
