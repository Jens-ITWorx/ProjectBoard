import {useState, type FormEvent} from "react";
import {Link} from "react-router";
import {useQuery, type QueryKey} from "@tanstack/react-query";
import {Check, CircleCheck, CircleDot, FilePlus, Pencil, Plus, ShieldCheck, Undo2, X} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import {usePeople, type Schemas} from "./api/queries";
import {useI18n, type MessageKey} from "./i18n";
import {taskScopes} from "./pages/useTask";
import {isManager, paths} from "./routes";
import {useShell} from "./shell/Layout";
import {Badge, Button, Checkbox, Dialog, Input, RelativeTime, Select, Skeleton, Textarea, type Tone} from "./ui";

type Evidence = Schemas["EvidenceOut"];
type Execution = Schemas["ExecutionOut"];
type WorkType = NonNullable<Result["work_type"]>;
type Result = Schemas["VerificationOut"];
type Repo = Schemas["RepositoryOut"];
type Commit = Schemas["CommitOut"];
type QueueItem = Schemas["QueueItem"];
/** approve and reject are reviews of pending evidence; revoke withdraws an approval. */
type ReviewMode = "approve" | "reject" | "revoke";
/** `own`: the reviewer submitted this evidence (allowed only for the workspace's only reviewer). */
type ReviewTarget = {mode: ReviewMode; pid: string; tid: string; evidence: string; label: string; own?: boolean};

const evidenceKinds = ["test", "commit", "ci", "log", "document", "manual"];
/** Evidence kinds come from a fixed API enum; show the translated label. */
const kindKey = (kind: string) => `verification.kind.${kind}` as never;
const decisionTone: Record<string, Tone> = {approved: "success", rejected: "critical", pending: "warning"};

const recommendations: Record<string, MessageKey> = {
  merge_recommended: "verification.adviseMerge",
  already_present: "verification.advisePresent",
  changes_required: "verification.adviseChanges",
  review_ready: "verification.adviseReview",
};

/** What the executor did for this task. `onWithdraw` is there for someone who may take the task back from it. */
function ExecutionPanel({execution, onWithdraw}: {execution: Execution; onWithdraw?: () => void}) {
  const {t} = useI18n();
  const labels = {
    queued: "verification.executionQueued",
    running: "verification.executionRunning",
    validated: "verification.executionValidated",
    failed: "verification.executionFailed",
    stale: "verification.executionStale",
    withdrawn: "verification.executionWithdrawn",
  } as const;
  const label = labels[execution.state as keyof typeof labels];
  const advice = execution.review_decision && recommendations[execution.review_decision];
  const tone: Tone = execution.state === "failed" || execution.state === "stale" ? "critical" : "neutral";
  return (
    <article className="card criterion" aria-label={t("verification.executionTitle")}>
      <div className="actions">
        <h4 className="grow">{t("verification.executionTitle")}</h4>
        <Badge tone={tone}>{label ? t(label) : t("verification.executionUnknown")}</Badge>
      </div>
      <p className="meta">
        {execution.repository} · {t("verification.executionAttempts", {count: execution.attempts})}
      </p>
      {execution.retry_after && (
        <p className="meta">
          {t("verification.executionRetry")} <RelativeTime value={execution.retry_after} />
        </p>
      )}
      {execution.failure_category === "expired" ? (
        <p>{t("verification.executionExpired")}</p>
      ) : (
        execution.failure_detail && <p className="muted">{execution.failure_detail}</p>
      )}
      {execution.state === "validated" && execution.receipt && (
        <>
          <p>
            {t("verification.executionCandidate")}{" "}
            <code title={execution.receipt.candidate_sha}>{execution.receipt.candidate_sha.slice(0, 12)}</code>
          </p>
          <ul className="evidence-list">
            {execution.receipt.checks.map(check => (
              <li key={check.name}>
                {check.name} · {t("verification.executionExit", {code: check.exit_code})}
              </li>
            ))}
          </ul>
          <p className="meta">
            {execution.review_decision
              ? t(execution.self_review ? "verification.executionSelfReviewed" : "verification.executionReviewed", {
                  decision: advice ? t(advice) : execution.review_decision,
                })
              : t("verification.executionAwaitingReview")}
          </p>
        </>
      )}
      {onWithdraw && execution.state !== "withdrawn" && (
        <div className="actions">
          <Button icon={Undo2} onClick={onWithdraw}>
            {t("verification.withdraw")}
          </Button>
        </div>
      )}
    </article>
  );
}

/** Takes a task back from the executor. The reason is posted on the task, for whoever goes on with it. */
function WithdrawDialog({
  url,
  scopes,
  onDone,
  onClose,
}: {
  url: string;
  scopes: QueryKey[];
  onDone: (execution: Execution) => void;
  onClose: () => void;
}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const reason = String(new FormData(e.currentTarget).get("reason")).trim();
    void action
      .run(async () => onDone(await api.post<Execution>(url, {reason})), ...scopes)
      .then(ok => ok && onClose());
  };
  return (
    <Dialog
      title={t("verification.withdrawTitle")}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" form="withdraw-form" busy={action.busy} variant="destructive" icon={Undo2}>
            {t("verification.withdraw")}
          </Button>
        </>
      }
    >
      <p>{t("verification.withdrawExplain")}</p>
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      <form id="withdraw-form" onSubmit={submit}>
        <Textarea name="reason" label={t("verification.withdrawReason")} required maxLength={2000} data-autofocus />
      </form>
    </Dialog>
  );
}

const decisionLabels: Record<string, MessageKey> = {
  approved: "verification.approved",
  rejected: "verification.rejected",
  pending: "verification.pendingDecision",
};
function Decision({value}: {value: string}) {
  const {t} = useI18n();
  const label = decisionLabels[value];
  return <Badge tone={decisionTone[value] ?? "neutral"}>{label ? t(label) : value}</Badge>;
}

/**
 * Approve, reject or revoke with a written reason. Reject and revoke are destructive, so the dialog states the
 * consequence and the confirm button repeats the action: the dialog itself is the confirmation step.
 */
function ReviewDialog({target, onClose}: {target: ReviewTarget; onClose: () => void}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const {mode, pid, tid, evidence} = target;
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const note = String(new FormData(e.currentTarget).get("note"));
    const url = `/projects/${pid}/tasks/${tid}/evidence/${evidence}/${mode === "revoke" ? "revoke" : "reviews"}`;
    void action
      .run(
        () => api.post(url, {decision: mode === "approve" ? "approved" : "rejected", note}),
        keys.task(pid, tid),
        keys.project(pid, "readiness"),
        keys.project(pid, "review-queue"),
      )
      .then(ok => ok && onClose());
  };
  const confirm = {
    approve: "verification.confirmApprove",
    reject: "verification.confirmReject",
    revoke: "verification.confirmRevoke",
  } as const;
  return (
    <Dialog
      title={t(`verification.${mode}Title`)}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit"
            form="review-form"
            busy={action.busy}
            variant={mode === "approve" ? "primary" : "destructive"}
            icon={mode === "approve" ? Check : mode === "reject" ? X : Undo2}
          >
            {t(confirm[mode])}
          </Button>
        </>
      }
    >
      <p className="meta">{target.label}</p>
      <p>{t(target.own && mode === "approve" ? "verification.selfApproveExplain" : `verification.${mode}Explain`)}</p>
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      <form id="review-form" onSubmit={submit}>
        {/* PB-1403: a reason is needed to reject or withdraw, and to confirm your own evidence; approving is enough by itself. */}
        <Textarea
          name="note"
          label={t(
            mode === "revoke"
              ? "verification.revokeReason"
              : target.own && mode === "approve"
                ? "verification.selfRationale"
                : mode === "approve"
                  ? "verification.rationaleOptional"
                  : "verification.rationale",
          )}
          required={mode !== "approve" || !!target.own}
          data-autofocus
        />
      </form>
    </Dialog>
  );
}

export function Verification({pid, tid, done = false}: {pid: string; tid: string; done?: boolean}) {
  const api = useApi();
  const {t} = useI18n();
  const {wid, workspace} = useShell();
  const person = usePeople(wid);
  const action = useAction();
  const base = "/projects/" + pid + "/tasks/" + tid;
  const [withdrawing, setWithdrawing] = useState(false);
  // The server no longer mentions an execution once it is withdrawn; whoever did that still sees the outcome.
  const [withdrawn, setWithdrawn] = useState<Execution | null>(null);
  const result = useQuery({
    queryKey: keys.task(pid, tid, "verification"),
    queryFn: ({signal}) => api.get<Result>(base + "/verification", signal),
    refetchInterval: query =>
      ["queued", "running"].includes(query.state.data?.execution?.state ?? "") ? 10000 : false,
  });
  const [panel, setPanel] = useState<{criterion: string; kind: "evidence" | "attest" | "revise"} | null>(null);
  const [review, setReview] = useState<ReviewTarget | null>(null);
  // Verification affects this task, project readiness, the review queue and the task's completion gate.
  const run = (fn: () => Promise<unknown>) =>
    void action
      .run(fn, keys.task(pid, tid), keys.project(pid, "readiness"), keys.project(pid, "review-queue"))
      .then(ok => ok && setPanel(null));
  const error = errorText(action.error, result.error);
  const viewer = result.data?.viewer;
  const execution = result.data?.execution ?? withdrawn;
  const workTypes = {
    analysis: "verification.workAnalysis",
    implementation: "verification.workBuild",
    existing_patch: "verification.workExisting",
  } as const;
  const names = (subjects: string[]) => subjects.map(person).join(", ");
  /** PB-1403: review controls appear only where the server would accept them. */
  const mayReview = (v: Evidence) => !!viewer?.can_review && (v.submitted_by !== viewer.subject || viewer.solo);
  const whoReviews = (v: Evidence) =>
    !viewer?.reviewers.length && !viewer?.can_review
      ? t("verification.noReviewer")
      : viewer?.can_review && v.submitted_by === viewer.subject
        ? t("verification.awaitingReview", {names: names(viewer.reviewers)})
        : t("verification.reviewersAre", {names: names(viewer?.reviewers ?? [])});
  const toggle = (criterion: string, kind: "evidence" | "attest" | "revise") =>
    setPanel(p => (p?.criterion === criterion && p.kind === kind ? null : {criterion, kind}));

  return (
    <section className="section">
      <div className="actions">
        <h3>{t("verification.criteria")}</h3>
        {/* PB-1412: no "criteria met" badge when there are no criteria to meet. */}
        {!!result.data?.criteria.length &&
          (result.data.passed ? (
            <Badge tone="success" icon={CircleCheck}>
              {t("verification.passed")}
            </Badge>
          ) : (
            <Badge tone="warning" icon={CircleDot}>
              {t("verification.pending")}
            </Badge>
          ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {result.isPending && <Skeleton lines={2} />}
      {result.data?.work_type !== undefined && (
        <article className="card criterion">
          <div className="actions">
            <h4 className="grow">{t("verification.workType")}</h4>
            <Badge tone={result.data.classification_pending ? "warning" : "neutral"}>
              {result.data.work_type
                ? t(workTypes[result.data.work_type])
                : t(result.data.classification_pending ? "verification.workAwaiting" : "verification.workUnclassified")}
            </Badge>
          </div>
          {viewer?.can_manage && (
            <form
              key={result.data.work_type ?? "unclassified"}
              onSubmit={event => {
                event.preventDefault();
                const mode = new FormData(event.currentTarget).get("workType");
                if (typeof mode !== "string" || !(mode in workTypes)) return;
                run(() => api.put(`/projects/${pid}/execution/types`, {items: [{task_id: tid, mode}]}));
              }}
            >
              <Select name="workType" label={t("verification.workType")} defaultValue={result.data.work_type ?? ""}>
                <option value="" disabled>
                  {t("verification.workUnclassified")}
                </option>
                {(Object.keys(workTypes) as WorkType[]).map(mode => (
                  <option value={mode} key={mode}>
                    {t(workTypes[mode])}
                  </option>
                ))}
              </Select>
              <Button type="submit" busy={action.busy}>
                {t("verification.workSave")}
              </Button>
            </form>
          )}
        </article>
      )}
      {execution && (
        <ExecutionPanel
          execution={execution}
          onWithdraw={!done && isManager(workspace?.role) ? () => setWithdrawing(true) : undefined}
        />
      )}
      {execution && withdrawing && (
        <WithdrawDialog
          url={`${base}/execution/${execution.id}/withdraw`}
          scopes={taskScopes(wid, pid)}
          onDone={setWithdrawn}
          onClose={() => setWithdrawing(false)}
        />
      )}
      {result.data?.criteria.length === 0 && <p className="muted">{t("verification.noCriteria")}</p>}
      <div className="stack">
        {result.data?.criteria.map(c => {
          const open = panel?.criterion === c.id ? panel.kind : null;
          return (
            <article key={c.id} className="card criterion">
              <div className="actions">
                <h4 className="grow criterion-title">{c.description}</h4>
                {c.passed ? (
                  <Badge tone="success" icon={CircleCheck}>
                    {t("verification.criterionPassed")}
                  </Badge>
                ) : (
                  <Badge tone="warning" icon={CircleDot}>
                    {t("verification.criterionPending")}
                  </Badge>
                )}
                <Badge>{c.required ? t("common.required") : t("common.optional")}</Badge>
              </div>
              {c.evidence.length === 0 ? (
                <p className="muted">{t("verification.noEvidence")}</p>
              ) : (
                <ul className="evidence-list">
                  {c.evidence.map(v => {
                    const label = `${c.description} · ${t(kindKey(v.kind))} · ${v.reference}`;
                    return (
                      <li key={v.id}>
                        <div className="actions">
                          <Badge>{t(kindKey(v.kind))}</Badge>
                          <span className="grow evidence-ref">{v.reference}</span>
                        </div>
                        <dl className="evidence-proof">
                          <div>
                            <dt>{t(v.attestation ? "verification.attestedRevision" : "verification.providerProof")}</dt>
                            <dd>
                              {v.attestation ? (
                                <>
                                  <ShieldCheck size={14} aria-hidden />
                                  <code title={v.attestation.sha}>{v.attestation.sha.slice(0, 12)}</code>
                                  <RelativeTime value={v.attestation.verified_at} />
                                </>
                              ) : (
                                t("verification.noAttestation")
                              )}
                            </dd>
                          </div>
                          <div>
                            <dt>{t("verification.reviewStage")}</dt>
                            <dd>
                              {v.decision === "pending" ? (
                                <Badge tone="warning">{t("verification.pendingReview")}</Badge>
                              ) : (
                                <Decision value={v.decision} />
                              )}
                              {v.self_reviewed && (
                                <Badge tone="info" title={t("verification.selfConfirmedHint")}>
                                  {t("verification.selfConfirmed")}
                                </Badge>
                              )}
                            </dd>
                          </div>
                        </dl>
                        <p className="meta">{t("verification.submittedBy", {name: person(v.submitted_by)})}</p>
                        {v.decision === "pending" && !mayReview(v) && viewer && <p className="meta">{whoReviews(v)}</p>}
                        <div className="actions">
                          {v.decision === "pending" && mayReview(v) && (
                            <>
                              <Button
                                icon={Check}
                                onClick={() =>
                                  setReview({
                                    mode: "approve",
                                    pid,
                                    tid,
                                    evidence: v.id,
                                    label,
                                    own: v.submitted_by === viewer?.subject,
                                  })
                                }
                              >
                                {t("verification.approve")}
                              </Button>
                              <Button
                                variant="ghost"
                                icon={X}
                                onClick={() => setReview({mode: "reject", pid, tid, evidence: v.id, label})}
                              >
                                {t("verification.reject")}
                              </Button>
                            </>
                          )}
                          {v.decision === "approved" && mayReview(v) && (
                            <Button
                              variant="ghost"
                              icon={Undo2}
                              onClick={() => setReview({mode: "revoke", pid, tid, evidence: v.id, label})}
                            >
                              {t("verification.revoke")}
                            </Button>
                          )}
                        </div>
                        {v.reviews.length > 0 && (
                          <details>
                            <summary>{t("verification.history", {count: v.reviews.length})}</summary>
                            <ul className="list">
                              {v.reviews.map(r => (
                                <li key={r.id}>
                                  <Decision value={r.decision} />
                                  <span className="meta">
                                    {person(r.reviewer)}
                                    {r.self_review && ` · ${t("verification.selfConfirmed")}`}
                                  </span>
                                  <span className="grow">{r.note}</span>
                                  <RelativeTime value={r.created_at} />
                                </li>
                              ))}
                            </ul>
                          </details>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              <div className="actions criterion-actions">
                {(
                  [
                    ["evidence", FilePlus, "verification.addEvidence"],
                    ["attest", ShieldCheck, "verification.attest"],
                    ["revise", Pencil, "verification.revise"],
                  ] as const
                )
                  .filter(([kind]) => !viewer || (kind === "evidence" ? viewer.can_submit : viewer.can_manage))
                  .map(([kind, icon, label]) => (
                    <Button
                      key={kind}
                      variant={open === kind ? "secondary" : "ghost"}
                      icon={icon}
                      aria-expanded={open === kind}
                      aria-controls={`panel-${c.id}`}
                      onClick={() => toggle(c.id, kind)}
                    >
                      {t(label)}
                    </Button>
                  ))}
              </div>
              {open && (
                <div id={`panel-${c.id}`} className="criterion-panel">
                  {open === "evidence" && (
                    <form
                      className="form-row"
                      onSubmit={e => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        run(() =>
                          api.post(base + "/criteria/" + c.id + "/evidence", {
                            kind: f.get("kind"),
                            reference: f.get("reference"),
                          }),
                        );
                      }}
                    >
                      <Select name="kind" label={t("verification.evidenceKind")}>
                        {evidenceKinds.map(k => (
                          <option key={k} value={k}>
                            {t(kindKey(k))}
                          </option>
                        ))}
                      </Select>
                      <Input
                        className="grow"
                        name="reference"
                        label={t("verification.evidenceRef")}
                        placeholder={t("verification.evidenceRefPlaceholder")}
                        required
                        autoFocus
                      />
                      <Button type="submit" icon={Plus} busy={action.busy}>
                        {t("verification.submitEvidence")}
                      </Button>
                    </form>
                  )}
                  {open === "attest" && (
                    <AttestForm
                      pid={pid}
                      busy={action.busy}
                      onSubmit={body => run(() => api.post(base + "/criteria/" + c.id + "/attest", body))}
                    />
                  )}
                  {open === "revise" && (
                    <form
                      className="form-row"
                      onSubmit={e => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        run(() =>
                          api.post(base + "/criteria/" + c.id + "/revision", {
                            description: f.get("description"),
                            required: f.has("required"),
                          }),
                        );
                      }}
                    >
                      <Input
                        className="grow"
                        name="description"
                        label={t("verification.revised")}
                        hint={t("verification.reviseHint")}
                        defaultValue={c.description}
                        required
                        autoFocus
                      />
                      <Checkbox name="required" label={t("common.required")} defaultChecked={c.required} />
                      <Button type="submit" busy={action.busy}>
                        {t("verification.revise")}
                      </Button>
                    </form>
                  )}
                </div>
              )}
            </article>
          );
        })}
        <form
          className="form-row"
          onSubmit={e => {
            e.preventDefault();
            const form = e.currentTarget;
            const f = new FormData(form);
            void action
              .run(
                () => api.post(base + "/criteria", {description: f.get("description"), required: f.has("required")}),
                keys.task(pid, tid),
                keys.project(pid, "readiness"),
              )
              .then(ok => ok && form.reset());
          }}
        >
          <Input
            className="grow"
            name="description"
            label={t("verification.criterion")}
            placeholder={t("verification.criterionPlaceholder")}
            required
          />
          <Checkbox name="required" label={t("common.required")} defaultChecked />
          <Button type="submit" icon={Plus} busy={action.busy}>
            {t("verification.addCriterion")}
          </Button>
        </form>
      </div>
      {review && <ReviewDialog target={review} onClose={() => setReview(null)} />}
    </section>
  );
}

/** Pick a linked repository and a synced commit; nobody types a repository id. */
function AttestForm({
  pid,
  onSubmit,
  busy,
}: {
  pid: string;
  busy?: boolean;
  onSubmit: (body: {repository_id: string; sha: string; kind: string}) => void;
}) {
  const api = useApi();
  const {t} = useI18n();
  const {wid} = useShell();
  const repos = useQuery({
    queryKey: keys.project(pid, "repositories"),
    queryFn: ({signal}) => api.get<Repo[]>(`/projects/${pid}/repositories`, signal),
  });
  const [repo, setRepo] = useState("");
  const chosen = repo || repos.data?.[0]?.id || "";
  const commits = useQuery({
    queryKey: keys.project(pid, "repositories", chosen, "commits"),
    queryFn: ({signal}) => api.get<Commit[]>(`/projects/${pid}/repositories/${chosen}/commits?limit=100`, signal),
    enabled: !!chosen,
  });
  if (repos.isPending) return <Skeleton lines={1} />;
  if (repos.error) return <p role="alert">{errorText(repos.error)}</p>;
  if (!repos.data?.length)
    return (
      <p className="muted">
        {t("verification.noRepositories")}{" "}
        <Link to={paths.projectSettings(wid, pid, "connections")}>{t("verification.linkRepository")}</Link>
      </p>
    );
  const listId = `commits-${chosen}`;
  return (
    <form
      className="form-row"
      onSubmit={e => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        onSubmit({repository_id: chosen, sha: String(f.get("sha")).trim().toLowerCase(), kind: String(f.get("kind"))});
      }}
    >
      <Select label={t("verification.repository")} value={chosen} onChange={e => setRepo(e.target.value)}>
        {repos.data.map(r => (
          <option key={r.id} value={r.id}>
            {r.full_name} ({r.provider})
          </option>
        ))}
      </Select>
      <Input
        className="grow"
        name="sha"
        label={t("verification.sha")}
        hint={
          commits.data?.length ? t("verification.shaHint", {count: commits.data.length}) : t("verification.shaHintNone")
        }
        pattern="[a-fA-F0-9]{40}"
        list={listId}
        autoComplete="off"
        spellCheck={false}
        required
        autoFocus
      />
      <datalist id={listId}>
        {commits.data?.map(c => (
          <option key={c.sha} value={c.sha}>
            {c.message}
          </option>
        ))}
      </datalist>
      <Select name="kind" label={t("verification.attestationType")}>
        <option value="ci">{t("verification.kind.ci")}</option>
        <option value="commit">{t("verification.kind.commit")}</option>
      </Select>
      <Button type="submit" icon={ShieldCheck} busy={busy}>
        {t("verification.attest")}
      </Button>
    </form>
  );
}

/** Project review queue: all evidence nobody has reviewed yet, oldest first. */
export function ReviewQueue({pid}: {pid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const {wid} = useShell();
  const person = usePeople(wid);
  const queue = useQuery({
    queryKey: keys.project(pid, "review-queue"),
    queryFn: ({signal}) => api.get<QueueItem[]>(`/projects/${pid}/review-queue`, signal),
  });
  const [review, setReview] = useState<ReviewTarget | null>(null);
  const me = useQuery({
    queryKey: ["me"],
    queryFn: ({signal}) => api.get<Schemas["Me"]>("/me", signal),
    staleTime: Infinity,
  });
  return (
    <section className="section" aria-labelledby="review-queue">
      <h2 id="review-queue">
        {t("verification.queue")} {queue.data && <span className="meta num">({queue.data.length})</span>}
      </h2>
      {queue.error && <p role="alert">{errorText(queue.error)}</p>}
      {queue.isPending && <Skeleton lines={2} />}
      {queue.data?.length === 0 && <p className="muted">{t("verification.queueEmpty")}</p>}
      {!!queue.data?.length && (
        <ul className="dash-list review-queue">
          {queue.data.map(x => {
            const label = `${x.task_key} · ${x.criterion} · ${t(kindKey(x.kind))} · ${x.reference}`;
            const target = (mode: ReviewMode) =>
              setReview({
                mode,
                pid,
                tid: x.task_id,
                evidence: x.evidence_id,
                label,
                own: x.submitted_by === me.data?.subject,
              });
            return (
              <li key={x.evidence_id}>
                <div className="dash-row">
                  <span className="meta num">{x.task_key}</span>
                  <Link to={paths.verifyTask(wid, pid, x.task_id)}>{x.task_title}</Link>
                </div>
                <div className="dash-row">
                  <span className="grow">{x.criterion}</span>
                  {!x.required && <Badge>{t("common.optional")}</Badge>}
                </div>
                <div className="dash-row meta">
                  <Badge>{t(kindKey(x.kind))}</Badge>
                  <span className="evidence-ref">{x.reference}</span>
                  {x.provider_verified && (
                    <Badge tone="success" icon={ShieldCheck}>
                      {t("verification.attested")}
                    </Badge>
                  )}
                </div>
                <div className="dash-row meta">
                  <span>{t("verification.submittedBy", {name: person(x.submitted_by)})}</span>
                  <RelativeTime value={x.created_at} />
                </div>
                {x.can_review ? (
                  <div className="actions">
                    <Button icon={Check} onClick={() => target("approve")}>
                      {t("verification.approve")}
                    </Button>
                    <Button variant="ghost" icon={X} onClick={() => target("reject")}>
                      {t("verification.reject")}
                    </Button>
                  </div>
                ) : (
                  <p className="meta">{t("verification.cannotReview")}</p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {review && <ReviewDialog target={review} onClose={() => setReview(null)} />}
    </section>
  );
}
