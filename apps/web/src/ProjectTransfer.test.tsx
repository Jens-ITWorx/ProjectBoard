// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import {afterEach, describe, expect, it, vi} from "vitest";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider} from "./i18n";
import {clearTaskDrafts} from "./pages/useTask";
import {ProjectTransfer} from "./ProjectTransfer";
import {ToastProvider} from "./ui";

afterEach(() => {
  cleanup();
  clearTaskDrafts();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((accept, fail) => {
    resolve = accept;
    reject = fail;
  });
  return {promise, resolve, reject};
}

const a = "- [ ] Write docs";
const b = "- [ ] Review receipts";
const preview = (title: string) => ({new: 1, duplicates: 0, tasks: [{source_id: "one", title}]});

function fixture(post: ApiClient["post"]) {
  const client = {post} as ApiClient;
  const queryClient = createQueryClient();
  const view = (project = "p1", canImport = true) => (
    <I18nProvider>
      <ApiProvider client={client} queryClient={queryClient}>
        <ToastProvider>
          <ProjectTransfer
            account="me"
            wid="w1"
            project={{id: project, key: project}}
            canImport={canImport}
            canExport={false}
          />
        </ToastProvider>
      </ApiProvider>
    </I18nProvider>
  );
  return {app: render(view()), view};
}

function edit(value: string) {
  fireEvent.change(screen.getByLabelText("Import content"), {target: {value}});
}

function requestPreview() {
  fireEvent.click(screen.getByRole("button", {name: "Preview import"}));
}

describe("task import preview", () => {
  it("discards a late preview for edited content and imports only the newly previewed document", async () => {
    const first = deferred<ReturnType<typeof preview>>();
    const post = vi
      .fn()
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce(preview("Review receipts"))
      .mockResolvedValueOnce({created: 1, duplicates: 0});
    fixture(post);
    edit(a);
    requestPreview();
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    edit(b);
    await act(async () => first.resolve(preview("Write docs")));
    await waitFor(() =>
      expect((screen.getByRole("button", {name: "Preview import"}) as HTMLButtonElement).disabled).toBe(false),
    );
    expect(screen.queryByText("Write docs", {selector: "li"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
    requestPreview();
    expect(await screen.findByText("Review receipts", {selector: "li"})).toBeTruthy();
    fireEvent.click(screen.getByRole("button", {name: "Import tasks"}));
    expect(await screen.findByText("1 task imported")).toBeTruthy();
    expect(post).toHaveBeenLastCalledWith("/projects/p1/imports", {format: "markdown", document: b});
  });

  it("does not surface a rejected preview from the previous format", async () => {
    const first = deferred<ReturnType<typeof preview>>();
    const post = vi.fn().mockReturnValueOnce(first.promise);
    fixture(post);
    edit(a);
    requestPreview();
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Import format"), {target: {value: "snapshot"}});
    await act(async () => first.reject(new Error("Previous format failed")));
    await waitFor(() =>
      expect((screen.getByRole("button", {name: "Preview import"}) as HTMLButtonElement).disabled).toBe(false),
    );
    expect(screen.queryByText("Previous format failed")).toBeNull();
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
  });

  it("does not restore previews or drafts across projects or when import permission is removed", async () => {
    const first = deferred<ReturnType<typeof preview>>();
    const post = vi.fn().mockReturnValueOnce(first.promise).mockResolvedValueOnce(preview("Review receipts"));
    const {app, view} = fixture(post);
    edit(a);
    requestPreview();
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    app.rerender(view("p2"));
    await act(async () => first.resolve(preview("Write docs")));
    expect((screen.getByLabelText("Import content") as HTMLTextAreaElement).value).toBe("");
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
    edit(b);
    requestPreview();
    expect(await screen.findByText("Review receipts", {selector: "li"})).toBeTruthy();
    expect(post).toHaveBeenLastCalledWith("/projects/p2/imports/preview", {format: "markdown", document: b});
    app.rerender(view("p2", false));
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
  });

  it("keeps the text and its format when the page is left, until it is imported", async () => {
    const post = vi
      .fn()
      .mockResolvedValueOnce(preview("Write docs"))
      .mockResolvedValueOnce({created: 1, duplicates: 0});
    const first = fixture(post);
    fireEvent.change(screen.getByLabelText("Import format"), {target: {value: "snapshot"}});
    edit(a);
    first.app.unmount(); // signing in again, or another page
    fixture(post);
    expect((screen.getByLabelText("Import content") as HTMLTextAreaElement).value).toBe(a);
    expect((screen.getByLabelText("Import format") as HTMLSelectElement).value).toBe("snapshot");
    requestPreview();
    await screen.findByText("Write docs", {selector: "li"});
    fireEvent.click(screen.getByRole("button", {name: "Import tasks"}));
    await waitFor(() => expect((screen.getByLabelText("Import content") as HTMLTextAreaElement).value).toBe(""));
    expect((screen.getByLabelText("Import format") as HTMLSelectElement).value).toBe("markdown");
  });

  it("does not clear a new draft when an earlier approved import finishes", async () => {
    const apply = deferred<{created: number; duplicates: number}>();
    const post = vi.fn().mockResolvedValueOnce(preview("Write docs")).mockReturnValueOnce(apply.promise);
    fixture(post);
    edit(a);
    requestPreview();
    await screen.findByText("Write docs", {selector: "li"});
    fireEvent.click(screen.getByRole("button", {name: "Import tasks"}));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    edit(b);
    await act(async () => apply.resolve({created: 1, duplicates: 0}));
    expect(await screen.findByText("1 task imported")).toBeTruthy();
    expect((screen.getByLabelText("Import content") as HTMLTextAreaElement).value).toBe(b);
    expect(screen.queryByRole("button", {name: "Import tasks"})).toBeNull();
    expect(post).toHaveBeenLastCalledWith("/projects/p1/imports", {format: "markdown", document: a});
  });
});
