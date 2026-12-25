// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import {MemoryRouter} from "react-router";
import {afterEach, expect, it, vi} from "vitest";
import type {ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider} from "./i18n";
import {Readiness} from "./Readiness";

afterEach(cleanup);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return {promise, resolve, reject};
}

function report(title: string) {
  return {
    total: 1,
    done: 0,
    approved: 0,
    required: 1,
    blocked: 0,
    ready: true,
    tasks: [
      {
        id: "task-1",
        key: "PB-1",
        title,
        status: "verification",
        blocked: false,
        dependency: false,
        required: 1,
        approved: 0,
        missing: 1,
      },
    ],
  };
}

function setup(get: (path: string, signal?: AbortSignal) => Promise<unknown>) {
  const client = {get} as unknown as ApiClient;
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({queries: {retry: false}});
  const view = (pid: string) => (
    <MemoryRouter>
      <I18nProvider initial="en">
        <ApiProvider client={client} queryClient={queryClient}>
          <Readiness wid="w1" pid={pid} />
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>
  );
  return {view, rendered: render(view("a"))};
}

it("shows cached release figures without a verdict during a refresh, and not at all after it fails", async () => {
  const refreshing = deferred<ReturnType<typeof report>>();
  const get = vi
    .fn<(path: string, signal?: AbortSignal) => Promise<unknown>>()
    .mockResolvedValueOnce(report("Old verdict"))
    .mockReturnValueOnce(refreshing.promise);
  setup(get);
  expect(await screen.findByText(/Old verdict/)).toBeTruthy();
  expect(screen.getByText("Ready")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "Refresh"}));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  // PB-2103: the page keeps its shape, but nothing calls the old figures a current verdict.
  expect(screen.getByText(/Old verdict/)).toBeTruthy();
  expect(screen.getByText("Being checked again")).toBeTruthy();
  expect(screen.queryByText("Ready")).toBeNull();
  await act(async () => refreshing.reject(new Error("Read failed")));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(/Old verdict/)).toBeNull();
});

it("retains the current project's report when an old request resolves late", async () => {
  const old = deferred<ReturnType<typeof report>>();
  const get = vi.fn((path: string) =>
    path.startsWith("/projects/a/") ? old.promise : Promise.resolve(report("Project B")),
  );
  const {view, rendered} = setup(get);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  rendered.rerender(view("b"));
  expect(await screen.findByText(/Project B/)).toBeTruthy();
  await act(async () => old.resolve(report("Project A")));
  expect(screen.queryByText(/Project A/)).toBeNull();
  expect(screen.getByText(/Project B/)).toBeTruthy();
});
