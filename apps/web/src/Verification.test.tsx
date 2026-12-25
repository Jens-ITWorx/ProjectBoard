// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import type {ReactNode} from "react";
import {MemoryRouter, Outlet, Route, Routes} from "react-router";
import {afterEach, beforeEach, describe, expect, it, vi, type Mock} from "vitest";
import {ApiError, type ApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider, type Lang} from "./i18n";
import {ReviewQueue, Verification} from "./Verification";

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
const SHA = "a".repeat(40);

function setup(
  routes: Record<string, unknown>,
  node: ReactNode,
  lang: Lang = "en",
  {
    role,
    post = vi.fn(async (_path: string, _body?: unknown): Promise<unknown> => ({})),
  }: {role?: string; post?: Mock} = {},
) {
  const get = vi.fn(async (path: string) => {
    const hit = Object.entries(routes).find(([prefix]) => path.startsWith(prefix));
    if (!hit) throw new Error("unexpected GET " + path);
    return hit[1];
  });
  const put = vi.fn(async (_path: string, _body?: unknown) => ({}));
  const client = {get, post, put} as unknown as ApiClient;
  render(
    <MemoryRouter>
      <I18nProvider initial={lang}>
        <ApiProvider client={client} queryClient={createQueryClient()}>
          <Routes>
            <Route element={<Outlet context={{wid: "w1", workspace: role && {role}}} />}>
              <Route path="*" element={node} />
            </Route>
          </Routes>
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
  return {get, post, put};
}

const result = {
  passed: false,
  criteria: [
    {
      id: "c1",
      description: "Login works",
      required: true,
      passed: false,
      evidence: [{id: "e1", kind: "ci", reference: "run 1", decision: "pending", submitted_by: "bob", reviews: []}],
    },
  ],
};

describe("criterion card", () => {
  it("shows evidence and actions, and opens one form at a time", async () => {
    setup({"/projects/p1/tasks/t1/verification": result}, <Verification pid="p1" tid="t1" />);
    await screen.findByText("Login works");
    expect(screen.getByText("Submitted by bob")).toBeTruthy();
    expect(screen.queryByLabelText("Evidence reference")).toBeNull();
    fireEvent.click(screen.getByRole("button", {name: "Add evidence"}));
    expect(screen.getByLabelText("Evidence reference")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", {name: "Revise criterion"}));
    expect(screen.queryByLabelText("Evidence reference")).toBeNull();
    expect(screen.getByLabelText("Revised criterion")).toBeTruthy();
  });

  it("separates attested revision from review without treating it as the latest revision", async () => {
    const {get} = setup(
      {
        "/projects/p1/tasks/t1/verification": {
          ...result,
          criteria: [
            {
              ...result.criteria[0],
              evidence: [
                {...result.criteria[0].evidence[0], attestation: {sha: SHA, verified_at: "2026-12-10T10:00:00Z"}},
                {
                  id: "e2",
                  kind: "manual",
                  reference: "Local notes",
                  decision: "approved",
                  submitted_by: "bob",
                  self_reviewed: true,
                  reviews: [],
                },
              ],
            },
          ],
        },
      },
      <Verification pid="p1" tid="t1" />,
    );
    const provider = (await screen.findByText("Attested revision")).closest("li")!;
    expect(within(provider).getByTitle(SHA).textContent).toBe(SHA.slice(0, 12));
    expect(within(provider).getByText("Pending review")).toBeTruthy();
    const local = screen.getByText("Local notes").closest("li")!;
    expect(within(local).getByText("No provider attestation")).toBeTruthy();
    expect(within(local).getByText("Self-confirmed")).toBeTruthy();
    expect(get.mock.calls.filter(([url]) => url.includes("/verification"))).toHaveLength(1);
  });

  it("attests by picking a linked repository and a synced commit, without typing an id", async () => {
    const {post} = setup(
      {
        "/projects/p1/tasks/t1/verification": result,
        "/projects/p1/repositories/r1/commits": [{sha: SHA, message: "Fix login"}],
        "/projects/p1/repositories": [{id: "r1", provider: "gitea", full_name: "org/app"}],
      },
      <Verification pid="p1" tid="t1" />,
    );
    fireEvent.click(await screen.findByRole("button", {name: "Attest"}));
    const repo = (await screen.findByLabelText("Repository")) as HTMLSelectElement;
    expect(repo.options[0].textContent).toBe("org/app (gitea)");
    const sha = screen.getByLabelText("Commit SHA") as HTMLInputElement;
    await waitFor(() =>
      expect(document.querySelector(`datalist option[value="${SHA}"]`)?.textContent).toBe("Fix login"),
    );
    fireEvent.change(sha, {target: {value: SHA.toUpperCase()}});
    fireEvent.submit(sha.form!);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/projects/p1/tasks/t1/criteria/c1/attest", {
        repository_id: "r1",
        sha: SHA,
        kind: "ci",
      }),
    );
  });

  it("points to linking a repository when none is linked", async () => {
    setup(
      {"/projects/p1/tasks/t1/verification": result, "/projects/p1/repositories": []},
      <Verification pid="p1" tid="t1" />,
    );
    fireEvent.click(await screen.findByRole("button", {name: "Attest"}));
    expect((await screen.findByRole("link", {name: "Link a repository"})).getAttribute("href")).toBe(
      "/w/w1/p/p1/settings/connections",
    );
  });
});

describe("review queue", () => {
  const item = {
    evidence_id: "e1",
    task_id: "t1",
    task_key: "PB-0001",
    task_title: "Login",
    criterion: "Login works",
    required: true,
    kind: "ci",
    reference: "run 1",
    provider_verified: false,
    submitted_by: "bob",
    created_at: "2026-12-10T10:00:00Z",
    can_review: true,
  };

  it("asks for confirmation and a reason before rejecting", async () => {
    const {post} = setup({"/projects/p1/review-queue": [item]}, <ReviewQueue pid="p1" />);
    expect((await screen.findByRole("link", {name: "Login"})).getAttribute("href")).toBe(
      "/w/w1/p/p1/settings/quality/t/t1",
    );
    fireEvent.click(screen.getByRole("button", {name: "Reject"}));
    const dialog = document.querySelector("dialog")!;
    expect(within(dialog).getByText(/no longer counts/)).toBeTruthy();
    expect(post).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Review rationale"), {target: {value: "Flaky run"}});
    fireEvent.submit(dialog.querySelector("form")!);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/projects/p1/tasks/t1/evidence/e1/reviews", {
        decision: "rejected",
        note: "Flaky run",
      }),
    );
  });

  it("explains why an item cannot be reviewed, and shows an empty state", async () => {
    setup({"/projects/p1/review-queue": [{...item, can_review: false}]}, <ReviewQueue pid="p1" />);
    expect(await screen.findByText(/another owner or admin/)).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Approve"})).toBeNull();
    cleanup();
    setup({"/projects/p1/review-queue": []}, <ReviewQueue pid="p1" />);
    expect(await screen.findByText(/Nothing to review/)).toBeTruthy();
  });
});

describe("names (PB-1401)", () => {
  it("shows the submitter's and reviewer's names, never an opaque subject", async () => {
    const opaque = "8f2c1d9e-4b7a-6c5d-3e2f-1a0b9c8d7e6f";
    const named = {
      ...result,
      criteria: [
        {
          ...result.criteria[0],
          evidence: [
            {
              ...result.criteria[0].evidence[0],
              reviews: [
                {id: "r1", decision: "rejected", reviewer: opaque, note: "Flaky", created_at: "2026-12-10T12:00:00Z"},
              ],
            },
          ],
        },
      ],
    };
    setup(
      {
        "/projects/p1/tasks/t1/verification": named,
        "/workspaces/w1/planning-members": [
          {subject: "bob", role: "member", display_name: "Bob Peeters", name: "Bob Peeters", kind: "member"},
          {subject: opaque, role: "member", display_name: null, name: opaque, kind: "member"},
        ],
      },
      <Verification pid="p1" tid="t1" />,
    );
    expect(await screen.findByText("Submitted by Bob Peeters")).toBeTruthy();
    expect(screen.getByText("Unknown user")).toBeTruthy();
    expect(screen.queryByText(opaque)).toBeNull();
  });
});

describe("honest review controls (PB-1403)", () => {
  const viewer = {
    subject: "bob",
    can_submit: true,
    can_review: true,
    can_manage: true,
    solo: false,
    reviewers: ["rita"],
  };
  const members = [
    {subject: "bob", role: "admin", display_name: "Bob", name: "Bob", kind: "member"},
    {subject: "rita", role: "admin", display_name: "Rita", name: "Rita", kind: "member"},
  ];

  it("offers no review of your own evidence while someone else can review, and says who will", async () => {
    setup(
      {"/projects/p1/tasks/t1/verification": {...result, viewer}, "/workspaces/w1/planning-members": members},
      <Verification pid="p1" tid="t1" />,
    );
    expect(await screen.findByText("Waiting for review by Rita.")).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Approve"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Reject"})).toBeNull();
  });

  it("lets the only reviewer confirm their own evidence with a required note", async () => {
    const {post} = setup(
      {"/projects/p1/tasks/t1/verification": {...result, viewer: {...viewer, solo: true, reviewers: []}}},
      <Verification pid="p1" tid="t1" />,
    );
    fireEvent.click(await screen.findByRole("button", {name: "Approve"}));
    const dialog = screen.getByRole("dialog");
    const note = within(dialog).getByLabelText("How did you check it?") as HTMLTextAreaElement;
    expect(note.required).toBe(true);
    expect(within(dialog).getByText(/recorded as self-confirmed/)).toBeTruthy();
    fireEvent.change(note, {target: {value: "Tested on two phones"}});
    fireEvent.submit(note.form!);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/projects/p1/tasks/t1/evidence/e1/reviews", {
        decision: "approved",
        note: "Tested on two phones",
      }),
    );
  });

  it("approves someone else's evidence without a motivation; members cannot manage criteria", async () => {
    setup(
      {"/projects/p1/tasks/t1/verification": {...result, viewer: {...viewer, subject: "rita", reviewers: ["bob"]}}},
      <Verification pid="p1" tid="t1" />,
    );
    fireEvent.click(await screen.findByRole("button", {name: "Approve"}));
    const note = within(screen.getByRole("dialog")).getByLabelText("Note (optional)") as HTMLTextAreaElement;
    expect(note.required).toBe(false);
    cleanup();
    setup(
      {
        "/projects/p1/tasks/t1/verification": {
          ...result,
          viewer: {...viewer, subject: "mo", can_review: false, can_manage: false},
        },
      },
      <Verification pid="p1" tid="t1" />,
    );
    await screen.findByText("Login works");
    expect(screen.getByRole("button", {name: "Add evidence"})).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Revise criterion"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Approve"})).toBeNull();
  });
});

describe("independent executor receipt", () => {
  it("does not turn a queued request into completed tests", async () => {
    setup(
      {
        "/projects/p1/tasks/t1/verification": {
          ...result,
          execution: {
            id: "job1",
            state: "queued",
            repository: "team/app",
            base_sha: SHA,
            attempts: 0,
            receipt: null,
          },
        },
      },
      <Verification pid="p1" tid="t1" />,
    );
    expect(await screen.findByText("Waiting for executor")).toBeTruthy();
    expect(screen.queryByText("Tested candidate")).toBeNull();
    expect(screen.queryByText("Test receipt verified")).toBeNull();
  });

  it("shows actual candidate checks without pretending the human review is complete", async () => {
    setup(
      {
        "/projects/p1/tasks/t1/verification": {
          ...result,
          execution: {
            id: "job1",
            state: "validated",
            repository: "team/app",
            base_sha: SHA,
            attempts: 1,
            receipt: {candidate_sha: SHA, checks: [{name: "regression", exit_code: 0}]},
          },
        },
      },
      <Verification pid="p1" tid="t1" />,
    );
    expect(await screen.findByText("Test receipt verified")).toBeTruthy();
    expect(screen.getByText("Actual checks recorded; independent review still required.")).toBeTruthy();
    expect(screen.getByText(/regression.*exit code 0/)).toBeTruthy();
    expect(screen.getByTitle(SHA).textContent).toBe(SHA.slice(0, 12));
  });
});

it.each([
  {lang: "nl" as const, attempts: 1, shown: "1 uitvoeringspoging", review: "Technische review: klaar om te mergen"},
  {lang: "nl" as const, attempts: 2, shown: "2 uitvoeringspogingen", review: "Technische review: klaar om te mergen"},
  {lang: "en" as const, attempts: 1, shown: "1 execution attempt", review: "Technical review: ready to merge"},
])("words $attempts execution(s) and the review in $lang (PB-2103)", async ({lang, attempts, shown, review}) => {
  const execution = {
    id: "job1",
    state: "validated",
    repository: "team/app",
    base_sha: SHA,
    attempts,
    review_decision: "merge_recommended",
    receipt: {candidate_sha: SHA, checks: []},
  };
  setup({"/projects/p1/tasks/t1/verification": {...result, execution}}, <Verification pid="p1" tid="t1" />, lang);
  expect((await screen.findByText(/team\/app/)).textContent).toBe("team/app · " + shown);
  expect(screen.getByText(new RegExp(review))).toBeTruthy();
});

describe("an execution someone can take back (PB-2103)", () => {
  const execution = {id: "job1", state: "queued", repository: "team/app", base_sha: SHA, attempts: 0, receipt: null};
  const path = "/projects/p1/tasks/t1/verification";

  it("asks an owner for a reason, then says it is withdrawn although the server no longer lists it", async () => {
    const routes: Record<string, unknown> = {[path]: {...result, execution}};
    const post = vi.fn(async () => {
      routes[path] = result;
      return {...execution, state: "withdrawn", failure_category: "withdrawn", failure_detail: "Wrong branch"};
    });
    setup(routes, <Verification pid="p1" tid="t1" />, "en", {role: "owner", post});
    fireEvent.click(await screen.findByRole("button", {name: "Withdraw execution"}));
    const dialog = screen.getByRole("dialog", {name: "Withdraw this execution?"});
    const reason = within(dialog).getByLabelText<HTMLTextAreaElement>("Reason");
    expect(reason.required).toBe(true);
    fireEvent.change(reason, {target: {value: " Wrong branch "}});
    fireEvent.submit(reason.form!);
    expect(await screen.findByText("Withdrawn")).toBeTruthy();
    expect(post).toHaveBeenCalledExactlyOnceWith("/projects/p1/tasks/t1/execution/job1/withdraw", {
      reason: "Wrong branch",
    });
    expect(screen.getByText("Wrong branch")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("button", {name: "Withdraw execution"})).toBeNull();
  });

  it("keeps the dialog open with the reason when the server refuses", async () => {
    const detail = "Only the current execution of an open task can be withdrawn";
    const post = vi.fn().mockRejectedValue(new ApiError(409, detail, "Conflict"));
    setup({[path]: {...result, execution}}, <Verification pid="p1" tid="t1" />, "en", {role: "admin", post});
    fireEvent.click(await screen.findByRole("button", {name: "Withdraw execution"}));
    const reason = screen.getByLabelText<HTMLTextAreaElement>("Reason");
    fireEvent.change(reason, {target: {value: "Late"}});
    fireEvent.submit(reason.form!);
    expect((await screen.findByRole("alert")).textContent).toContain("Only the current execution");
    expect(reason.value).toBe("Late");
  });

  it.each([
    {role: "member", done: false},
    {role: "owner", done: true},
  ])("does not offer it to $role when done is $done", async ({role, done}) => {
    setup({[path]: {...result, execution}}, <Verification pid="p1" tid="t1" done={done} />, "en", {role});
    expect(await screen.findByText("Waiting for executor")).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Withdraw execution"})).toBeNull();
  });

  it("explains an expired request in the reader's language", async () => {
    const failure_detail = "No executor picked this request up in time";
    const expired = {...execution, state: "failed", failure_category: "expired", failure_detail};
    setup({[path]: {...result, execution: expired}}, <Verification pid="p1" tid="t1" />, "nl");
    expect(await screen.findByText(/Geen uitvoerder pakte dit op tijd op/)).toBeTruthy();
    expect(screen.queryByText(failure_detail)).toBeNull();
  });

  it("shows a worker's view of its own change as a recommendation, not as a review", async () => {
    const receipt = {candidate_sha: SHA, checks: []};
    const own = {...execution, state: "validated", receipt, review_decision: "merge_recommended", self_review: true};
    setup({[path]: {...result, execution: own}}, <Verification pid="p1" tid="t1" />);
    expect(await screen.findByText(/Hermes recommends: ready to merge\. .* not an independent review/)).toBeTruthy();
    expect(screen.queryByText(/Technical review/)).toBeNull();
  });
});

it("lets only an authorized board editor confirm an unclassified analysis", async () => {
  const {put} = setup(
    {
      "/projects/p1/tasks/t1/verification": {
        ...result,
        work_type: null,
        classification_pending: true,
        viewer: {
          subject: "alice",
          can_submit: true,
          can_review: true,
          can_manage: true,
          solo: false,
          reviewers: ["bob"],
        },
      },
    },
    <Verification pid="p1" tid="t1" />,
  );
  expect(await screen.findByText("Waiting for author classification")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Author-defined work type"), {target: {value: "analysis"}});
  fireEvent.click(screen.getByRole("button", {name: "Save work type"}));
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith("/projects/p1/execution/types", {items: [{task_id: "t1", mode: "analysis"}]}),
  );
});
