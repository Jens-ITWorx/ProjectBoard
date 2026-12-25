// @vitest-environment jsdom
import {QueryClient} from "@tanstack/react-query";
import {act, cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import {afterEach, expect, it, vi} from "vitest";
import type {ApiClient} from "./api/client";
import {ApiProvider, keys} from "./api/react";
import {I18nProvider} from "./i18n";
import {Recurring} from "./Recurring";

afterEach(cleanup);

const templates = [
  {id: "used", name: "Already scheduled"},
  {id: "free", name: "Available template"},
];
const saved = [{id: "s1", template_id: "used", interval_days: 7, next_due: "2027-01-04"}];

function deferred() {
  let resolve!: (value: typeof saved) => void;
  const promise = new Promise<typeof saved>(done => {
    resolve = done;
  });
  return {promise, resolve};
}

function setup(get: ReturnType<typeof vi.fn>, choices = templates) {
  const post = vi.fn(async () => ({}));
  const queryClient = new QueryClient({defaultOptions: {queries: {retry: false}}});
  const client = {get, post} as unknown as ApiClient;
  render(
    <I18nProvider initial="en">
      <ApiProvider client={client} queryClient={queryClient}>
        <Recurring pid="p1" project="Board" templates={choices} canWrite />
      </ApiProvider>
    </I18nProvider>,
  );
  return {post, queryClient};
}

it("only offers unused templates after the first read succeeds", async () => {
  const read = deferred();
  const get = vi.fn().mockReturnValueOnce(read.promise);
  const {post} = setup(get);
  expect(screen.queryByText("Repeat a template")).toBeNull();
  await act(async () => read.resolve(saved));
  expect(await screen.findByText("Repeat a template")).toBeTruthy();
  expect(screen.queryByRole("option", {name: "Already scheduled", hidden: true})).toBeNull();
  expect(screen.getByText("Available template", {selector: "option"})).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

it("shows a first-read failure even when no templates are listed and can retry", async () => {
  const get = vi.fn().mockRejectedValueOnce(new Error("Schedule read failed")).mockResolvedValueOnce([]);
  const {post} = setup(get, []);
  expect((await screen.findByRole("alert")).textContent).toContain("Schedule read failed");
  fireEvent.click(screen.getByRole("button", {name: "Try again"}));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(get).toHaveBeenCalledTimes(2);
  expect(get.mock.calls.map(([url]) => url)).toEqual([
    "/projects/p1/recurring?offset=0",
    "/projects/p1/recurring?offset=0",
  ]);
  expect(post).not.toHaveBeenCalled();
});

it("keeps the open form draft but blocks stale scheduling during a refresh", async () => {
  const read = deferred();
  const get = vi.fn().mockResolvedValueOnce(saved).mockReturnValueOnce(read.promise).mockResolvedValue(saved);
  const {post, queryClient} = setup(get);
  fireEvent.click(await screen.findByText("Repeat a template"));
  const button = screen.getByRole<HTMLButtonElement>("button", {name: "Schedule"});
  const date = screen.getByLabelText<HTMLInputElement>("First time");
  fireEvent.change(date, {target: {value: "2027-02-01"}});
  expect(button.disabled).toBe(false);
  act(() => {
    void queryClient.invalidateQueries({queryKey: keys.project("p1", "recurring")});
  });
  await waitFor(() => expect(button.disabled).toBe(true));
  const form = button.form;
  if (!form) throw new Error("Schedule form missing");
  fireEvent.submit(form);
  expect(post).not.toHaveBeenCalled();
  await act(async () => read.resolve(saved));
  await waitFor(() => expect(button.disabled).toBe(false));
  expect(date.value).toBe("2027-02-01");
  fireEvent.submit(form);
  await waitFor(() =>
    expect(post).toHaveBeenCalledExactlyOnceWith("/projects/p1/recurring", {
      template_id: "free",
      interval_days: 7,
      next_due: "2027-02-01",
    }),
  );
});
