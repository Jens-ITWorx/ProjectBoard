import {useCanEdit, useDraft, useTask, taskScopes} from "./useTask";
import {ApiError} from "../api/client";
import {Favorite} from "../shell/Favorite";
import {Recurrence} from "../Recurrence";
import "./taskEditing.css";
import {ActivityEntry} from "../ActivityEntry";
import {AgentHold} from "../AgentHold";
import {useRef, useState} from "react";
import {Link, useLocation} from "react-router";
import {useInfiniteQuery, useQuery} from "@tanstack/react-query";
import {CircleAlert, CircleCheck, OctagonX, Pencil, Plus, Trash2} from "lucide-react";
import {Comments, useComments} from "../Comments";
import {TaskPlan} from "../TaskPlan";
import {Verification} from "../Verification";
import {errorText, keys, useAction, useApi, useDebounced} from "../api/react";
import {taskPriorities, taskStatuses, type Schemas, type Task, type TaskStatus} from "../api/queries";
import {useI18n} from "../i18n";
import {paths} from "../routes";
import {
  Button,
  Checkbox,
  Combobox,
  EmptyState,
  Input,
  Markdown,
  LoadError,
  Select,
  Skeleton,
  StatusBadge,
  Tabs,
  Textarea,
  useToast,
} from "../ui";

type Details = Schemas["TaskDetails"];
type Readiness = Schemas["Readiness"];
type Tab = "details" | "comments" | "checklist" | "relations" | "verification" | "activity";

const STARTED: TaskStatus[] = ["ready", "in_progress", "verification", "done"];

/** Everything about one task, in tabs. Errors stay inside the drawer, next to what failed. */
export function TaskDrawer({wid, pid, task, details: d}: {wid: string; pid: string; task: Task; details?: Details}) {
  const {t} = useI18n();
  const location = useLocation();
  const [tab, setTab] = useState<Tab>(location.state?.review ? "verification" : "details");
  const comments = useComments(pid, task.id);
  const done = d?.checklist.filter(i => i.done).length ?? 0;
  return (
    <>
      {task.status === "done" && (
        <div
          className={
            "readiness " + (task.historical_done || d?.readiness.unverified_criteria ? "tone-warning" : "tone-info")
          }
        >
          <span>{task.historical_done ? t("tasks.importedDone") : t("status.done")}</span>
          <button type="button" className="link-button" onClick={() => setTab("verification")}>
            {d?.readiness.unverified_criteria
              ? t("tasks.reasonCriteria", {count: d.readiness.unverified_criteria})
              : t("tasks.tabVerification")}
          </button>
        </div>
      )}
      <AgentHold wid={wid} pid={pid} task={task} />
      {d && <ReadinessPanel wid={wid} pid={pid} task={task} details={d} onShow={setTab} />}
      <Tabs
        label={t("tasks.sections")}
        active={tab}
        onChange={setTab}
        tabs={[
          {id: "details", label: t("tasks.tabDetails")},
          {id: "comments", label: t("tasks.tabComments"), badge: comments.data?.length || undefined},
          {
            id: "checklist",
            label: t("tasks.tabChecklist"),
            badge: d?.checklist.length ? `${done}/${d.checklist.length}` : undefined,
          },
          {
            id: "relations",
            label: t("tasks.tabRelations"),
            badge: d ? d.prerequisites.length + d.subtasks.length || undefined : undefined,
          },
          {id: "verification", label: t("tasks.tabVerification"), badge: d?.readiness.unverified_criteria || undefined},
          {id: "activity", label: t("tasks.tabActivity")},
        ]}
      >
        {tab === "details" && <DetailsTab wid={wid} pid={pid} task={task} readiness={d?.readiness} />}
        {tab === "comments" && <Comments wid={wid} pid={pid} tid={task.id} />}
        {tab === "checklist" &&
          (d ? (
            <ChecklistTab wid={wid} pid={pid} task={task} items={d.checklist} done={done} />
          ) : (
            <Skeleton lines={3} />
          ))}
        {tab === "relations" &&
          (d ? <RelationsTab key={task.id} wid={wid} pid={pid} task={task} details={d} /> : <Skeleton lines={3} />)}
        {tab === "verification" && <Verification pid={pid} tid={task.id} done={task.status === "done"} />}
        {tab === "activity" && <TaskActivity wid={wid} pid={pid} tid={task.id} />}
      </Tabs>
    </>
  );
}

/** The blocker banner and, before anyone tries, why the task cannot start or be completed. */
function ReadinessPanel({
  wid,
  pid,
  task,
  details,
  onShow,
}: {
  wid: string;
  pid: string;
  task: Task;
  details: Details;
  onShow: (tab: Tab) => void;
}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const canEdit = useCanEdit(pid);
  const toast = useToast();
  const r = details.readiness;
  const closed = task.status === "done" || task.status === "cancelled";
  const reasons: {text: string; tab: Tab; id?: string}[] = [
    ...r.open_prerequisites.map(x => ({
      text: t("tasks.reasonPrerequisite", {key: x.key, status: t(`status.${x.status}`)}),
      id: x.id,
      tab: "relations" as Tab,
    })),
    ...(r.open_checklist
      ? [{text: t("tasks.reasonChecklist", {count: r.open_checklist}), tab: "checklist" as Tab}]
      : []),
    ...(r.unverified_criteria
      ? [{text: t("tasks.reasonCriteria", {count: r.unverified_criteria}), tab: "verification" as Tab}]
      : []),
    ...r.open_subtasks.map(x => ({
      text: t("tasks.reasonSubtask", {key: x.key, status: t(`status.${x.status}`)}),
      id: x.id,
      tab: "relations" as Tab,
    })),
  ];
  return (
    <>
      {r.blocker && (
        <div className="banner tone-critical" role="note">
          <OctagonX size={20} aria-hidden />
          <p className="grow">{t("tasks.blocked", {reason: r.blocker})}</p>
          {canEdit && (
            <Button
              busy={action.busy}
              onClick={() =>
                void action
                  .run(
                    () =>
                      api.put(`/projects/${pid}/tasks/${task.id}/relations`, {
                        parent_id: details.parent_id,
                        blocker: null,
                        expected: relationSnapshot(details),
                        prerequisites: details.prerequisites,
                      }),
                    ...taskScopes(wid, pid),
                  )
                  .then(ok => {
                    if (ok) toast(t("tasks.saved"));
                  })
              }
            >
              {t("tasks.resolveBlocker")}
            </Button>
          )}
        </div>
      )}
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {/* PB-1412: "ready to finish" only for work that has started; an untouched task is not "ready". */}
      {!closed && r.can_finish && (task.status === "in_progress" || task.status === "verification") && (
        <p className="readiness tone-success">
          <CircleCheck size={18} aria-hidden /> {t("tasks.readyToFinish")}
        </p>
      )}
      {!closed && !r.can_finish && reasons.length > 0 && (
        <div className="readiness tone-warning">
          <CircleAlert size={18} aria-hidden />
          <div className="grow">
            <details open={reasons.length === 1}>
              <summary>
                <strong>
                  {r.can_start ? t("tasks.notReady") : t("tasks.cannotStart")} ({reasons.length})
                </strong>
              </summary>
              <ul>
                {reasons.slice(reasons.length > 1 && reasons[0].id ? 1 : 0).map(x => (
                  <li key={x.text}>
                    {x.id ? (
                      <Link className="link-button" state={{inApp: true}} to={paths.task(wid, pid, x.id)}>
                        {x.text}
                      </Link>
                    ) : (
                      <button type="button" className="link-button" onClick={() => onShow(x.tab)}>
                        {x.text}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </details>
            {reasons.length > 1 && reasons[0].id && (
              <Link className="link-button" state={{inApp: true}} to={paths.task(wid, pid, reasons[0].id)}>
                {reasons[0].text}
              </Link>
            )}
          </div>
        </div>
      )}
    </>
  );
}

/**
 * PB-1412: one editing model. Every field saves when it changes (a text field when you leave it or press Enter) and the
 * toast offers Undo; Escape in a text field puts back the saved value. No separate "Bewerken" or "Opslaan" steps.
 */
function DetailsTab({wid, pid, task, readiness}: {wid: string; pid: string; task: Task; readiness?: Readiness}) {
  const api = useApi();
  const {t} = useI18n();
  const canEdit = useCanEdit(pid);
  const toast = useToast();
  const action = useAction();
  const record = useTask(pid, task.id);
  const title = useDraft(`title/${task.id}`);
  const description = useDraft(`description/${task.id}`);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const url = `/projects/${pid}/tasks/${task.id}`;
  const blocked = (s: TaskStatus) =>
    s !== task.status &&
    !!readiness &&
    ((STARTED.includes(s) && !readiness.can_start) || (s === "done" && !readiness.can_finish));
  const conflict = action.error instanceof ApiError && action.error.detail === "Task changed";
  const save = async (
    field: "title" | "description" | "priority" | "status",
    value: string,
    base: string,
    message: string,
  ) => {
    if (!canEdit || action.busy) return false;
    const change = {[field]: value};
    const expected = {[field]: base};
    const ok = await action.run(() => api.put(url, {...change, expected}), ...taskScopes(wid, pid));
    if (!ok) {
      await record.refetch();
      return false;
    }
    setSaved(true);
    toast(message, {
      action: {
        label: t("common.undo"),
        run: () =>
          void action
            .run(() => api.put(url, {...expected, expected: change}), ...taskScopes(wid, pid))
            .then(back => (back ? toast(t("common.undone")) : void record.refetch())),
      },
    });
    return true;
  };
  const submitText = async (field: "title" | "description", replace = false) => {
    const edit = field === "title" ? title : description;
    if (!edit.draft) {
      if (field === "description") setEditing(false);
      return;
    }
    const value = field === "title" ? edit.draft.value.trim() : edit.draft.value;
    if (field === "title" && !value) return;
    const original = replace ? task[field] : edit.draft.base;
    if (
      value === task[field] ||
      (await save(field, value, original, t(field === "title" ? "tasks.titleSaved" : "tasks.descriptionSaved")))
    ) {
      edit.clear();
      if (field === "description") setEditing(false);
    }
  };
  const dirty = title.draft || description.draft;
  // Only fold the known import header. The editor always receives the entire source.
  const source = task.description?.match(
    /^Roadmap ID: [^\r\n]+\r?\nRoadmap phase: [^\r\n]+\r?\nRecorded roadmap status: [^\r\n]+\r?\nSource: planning\/tasks\.json at\s+[a-f\d]{40}(?=\s|$)/i,
  )?.[0];
  const recovery = (field: "title" | "description") => {
    const edit = field === "title" ? title : description;
    if (!canEdit || !edit.draft) return null;
    const changed = task[field] !== edit.draft.base && task[field] !== edit.draft.value;
    if (!changed && !action.error) return null;
    return (
      <div className="draft-recovery">
        {changed && (
          <>
            <strong>{t("tasks.changedMeanwhile")}</strong>
            <p>{task[field] || "—"}</p>
          </>
        )}
        <div className="actions">
          <Button
            disabled={action.busy}
            onMouseDown={e => e.preventDefault()}
            onClick={() => void submitText(field, changed)}
          >
            {t(changed ? "tasks.useMine" : "common.retry")}
          </Button>
          <Button
            variant="ghost"
            onMouseDown={e => e.preventDefault()}
            onClick={() => {
              edit.clear();
              action.reset();
              if (field === "description") setEditing(false);
            }}
          >
            {t("tasks.discardDraft")}
          </Button>
        </div>
      </div>
    );
  };
  return (
    <div className="stack">
      <div className="task-save-bar">
        <Favorite kind="task" wid={wid} pid={pid} id={task.id} />
        {canEdit && readiness && !["done", "cancelled"].includes(task.status) && (
          <Button
            className="finish-task"
            icon={CircleCheck}
            variant="ghost"
            disabled={!!dirty || action.busy || !readiness.can_finish}
            onClick={() =>
              void save(
                "status",
                "done",
                task.status,
                t("tasks.statusChanged", {key: task.key, status: t("status.done")}),
              )
            }
          >
            {t("tasks.complete")}
          </Button>
        )}
        <span
          className="meta"
          role="status"
          data-save={action.busy ? "busy" : action.error ? "error" : !dirty && saved ? "saved" : undefined}
        >
          {t(
            !canEdit
              ? "tasks.readOnly"
              : action.busy
                ? "common.saving"
                : action.error
                  ? "tasks.notSaved"
                  : dirty
                    ? "tasks.localDraft"
                    : saved
                      ? "tasks.savedMark"
                      : "tasks.autoSave",
          )}
        </span>
      </div>
      {action.error && <p role="alert">{conflict ? t("tasks.conflict") : errorText(action.error)}</p>}
      <Input
        label={t("tasks.titleLabel")}
        className="title-field"
        required
        readOnly={!canEdit || action.busy}
        maxLength={300}
        value={title.draft?.value ?? task.title}
        onChange={e => title.set(e.target.value, title.draft?.base ?? task.title)}
        onBlur={() => void submitText("title")}
        onKeyDown={e => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape" && title.draft) {
            e.stopPropagation();
            title.clear();
            action.reset();
          }
        }}
      />
      {title.draft && !title.draft.value.trim() && <p role="alert">{t("tasks.titleRequired")}</p>}
      {recovery("title")}
      <section>
        {canEdit && (editing || description.draft) ? (
          <Textarea
            label={t("tasks.description")}
            hint={t("tasks.descriptionHint")}
            maxLength={20000}
            rows={8}
            autoFocus={editing}
            readOnly={action.busy}
            value={description.draft?.value ?? task.description}
            onChange={e => description.set(e.target.value, description.draft?.base ?? task.description)}
            onBlur={() => void submitText("description")}
            onKeyDown={e => {
              if (e.key === "Escape") {
                e.stopPropagation();
                description.clear();
                action.reset();
                setEditing(false);
              }
            }}
          />
        ) : (
          <>
            <div className="actions">
              <h3 className="grow">{t("tasks.description")}</h3>
              {canEdit && (
                <Button variant="ghost" icon={Pencil} onClick={() => setEditing(true)}>
                  {t("tasks.editDescription")}
                </Button>
              )}
            </div>
            {task.description ? (
              <>
                {source && (
                  <details className="task-source">
                    <summary>
                      {t("tasks.source")} &middot; {source.split("\n")[0].slice(12)}
                    </summary>
                    <pre>{source}</pre>
                  </details>
                )}
                <Markdown text={task.description.slice(source?.length ?? 0)} />
              </>
            ) : (
              <p className="muted">{t("tasks.noDescription")}</p>
            )}
          </>
        )}
        {recovery("description")}
      </section>
      <div className="form-row">
        <Select
          label={t("tasks.status")}
          value={task.status}
          disabled={!canEdit || action.busy}
          onChange={e => {
            const status = e.target.value as TaskStatus;
            void save(
              "status",
              status,
              task.status,
              t("tasks.statusChanged", {key: task.key, status: t(`status.${status}`)}),
            );
          }}
        >
          {taskStatuses.map(s => (
            <option key={s} value={s} disabled={blocked(s)}>
              {blocked(s) ? t("tasks.notPossible", {status: t(`status.${s}`)}) : t(`status.${s}`)}
            </option>
          ))}
        </Select>
        <Select
          label={t("tasks.priority")}
          value={task.priority}
          disabled={!canEdit || action.busy}
          onChange={e => {
            const priority = e.target.value as Task["priority"];
            void save(
              "priority",
              priority,
              task.priority,
              t("tasks.priorityChanged", {priority: t(`priority.${priority}`)}),
            );
          }}
        >
          {taskPriorities.map(s => (
            <option key={s} value={s}>
              {t(`priority.${s}`)}
            </option>
          ))}
        </Select>
      </div>
      <TaskPlan wid={wid} pid={pid} tid={task.id} />
      <Recurrence wid={wid} pid={pid} task={task} />
    </div>
  );
}

/** Enter adds an item and keeps the cursor in the field for the next one. */
function ChecklistTab({
  wid,
  pid,
  task,
  items,
  done,
}: {
  done: number;
  wid: string;
  pid: string;
  task: Task;
  items: Details["checklist"];
}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const toast = useToast();
  const canEdit = useCanEdit(pid);
  const draft = useDraft(`check/${task.id}`);
  const item = draft.draft?.value ?? "";
  const input = useRef<HTMLInputElement>(null);
  const url = `/projects/${pid}/tasks/${task.id}/checklist`;
  const scopes = [
    keys.task(pid, task.id, "details"),
    keys.project(pid, "table"),
    keys.workspace(wid, "dashboard"),
    keys.workspace(wid, "planning"),
    keys.project(pid, "activity"),
    keys.task(pid, task.id, "activity"),
  ];
  return (
    <div className="stack task-checklist" aria-busy={action.busy}>
      <div role="status" className="meta">
        {action.busy ? t("common.saving") : items.length ? t("board.checklist", {done, total: items.length}) : null}
        {items.length > 0 && <progress aria-label={t("tasks.tabChecklist")} value={done} max={items.length} />}
      </div>
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {items.length === 0 ? (
        <p className="muted">{t("tasks.noChecklist")}</p>
      ) : (
        <ul className="list">
          {items.map(i => (
            <li key={i.id}>
              <Checkbox
                className="grow"
                label={i.title}
                checked={i.done}
                disabled={!canEdit || action.busy}
                onChange={e => {
                  const done = e.target.checked;
                  void action.run(() => api.put(`${url}/${i.id}`, {title: i.title, done}), ...scopes);
                }}
              />
              {canEdit && (
                <Button
                  variant="ghost"
                  icon={Trash2}
                  disabled={action.busy}
                  aria-label={`${t("common.remove")} ${i.title}`}
                  onClick={() =>
                    void action
                      .run(() => api.del(`${url}/${i.id}`), ...scopes)
                      .then(
                        ok =>
                          ok &&
                          toast(t("tasks.itemRemoved", {title: i.title}), {
                            // The item comes back as a new item with the same text and state.
                            action: {
                              label: t("common.undo"),
                              run: () =>
                                void action
                                  .run(() => api.post(url, {title: i.title, done: i.done}), ...scopes)
                                  .then(back => back && toast(t("common.undone"))),
                            },
                          }),
                      )
                  }
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (
        <form
          className="form-row"
          onSubmit={e => {
            e.preventDefault();
            const title = item.trim();
            if (!title || action.busy) return;
            void action
              .run(
                async () => {
                  await api.post(url, {title});
                  draft.clear();
                },
                ...scopes,
              )
              .then(() => input.current?.focus());
          }}
        >
          <Input
            ref={input}
            className="grow"
            label={t("tasks.checklistItem")}
            hideLabel
            placeholder={t("tasks.checklistItem")}
            value={item}
            onChange={e => draft.set(e.target.value)}
          />
          <Button type="submit" icon={Plus} disabled={!item.trim()} busy={action.busy}>
            {t("tasks.addItem")}
          </Button>
        </form>
      )}
    </div>
  );
}

function relationSnapshot(d: Details) {
  return {parent_id: d.parent_id, blocker: d.blocker, prerequisites: d.prerequisites};
}

function RelationsTab({wid, pid, task, details}: {wid: string; pid: string; task: Task; details: Details}) {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  const canEdit = useCanEdit(pid);
  const [expected, setExpected] = useState(() => relationSnapshot(details));
  const [parent, setParent] = useState(details.parent_id ?? "");
  const [blocker, setBlocker] = useState(details.blocker ?? "");
  const [prerequisites, setPrerequisites] = useState(details.prerequisites);
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim(), 250);
  const results = useQuery({
    queryKey: keys.project(pid, "relation-options", q),
    queryFn: ({signal}) =>
      api.get<Schemas["TaskTable"]>(`/projects/${pid}/task-table?limit=50&q=${encodeURIComponent(q)}`, signal),
    enabled: canEdit,
  });
  const [chosen, setChosen] = useState(details.prerequisite_tasks);
  const others = [
    ...new Map(
      [...chosen, ...(details.parent ? [details.parent] : []), ...(results.data?.tasks ?? [])]
        .filter(x => x.id !== task.id)
        .map(x => [x.id, x]),
    ).values(),
  ];
  const options = others.map(x => ({value: x.id, label: `${x.key} · ${x.title} · ${t(`status.${x.status}`)}`}));
  const linked = (x: {id: string; key: string; title: string; status: TaskStatus}) => (
    <li key={x.id}>
      <span className="meta num">{x.key}</span>
      <Link className="grow" state={{inApp: true}} to={paths.task(wid, pid, x.id)}>
        {x.title}
      </Link>
      <StatusBadge status={x.status} />
    </li>
  );
  return (
    <div className="stack">
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {canEdit && (
        <form
          className="stack"
          onSubmit={e => {
            e.preventDefault();
            void action
              .run(
                () =>
                  api.put(`/projects/${pid}/tasks/${task.id}/relations`, {
                    expected,
                    parent_id: parent || null,
                    blocker: blocker.trim() || null,
                    prerequisites,
                  }),
                ...taskScopes(wid, pid),
              )
              .then(ok => {
                if (ok) {
                  setExpected({parent_id: parent || null, blocker: blocker.trim() || null, prerequisites});
                  toast(t("tasks.saved"));
                }
              });
          }}
        >
          <LoadError
            error={errorText(results.error)}
            busy={results.isFetching}
            onRetry={() => void results.refetch()}
          />
          <Combobox
            label={t("tasks.parent")}
            value={parent ? [parent] : []}
            options={options}
            onSearch={setSearch}
            placeholder={t("tasks.parentPlaceholder")}
            onChange={ids => {
              const selected = ids.at(-1) ?? "";
              setParent(selected);
              setChosen(others.filter(x => x.id === selected || prerequisites.includes(x.id)));
            }}
          />
          <Input
            label={t("tasks.blocker")}
            placeholder={t("tasks.blockerPlaceholder")}
            maxLength={2000}
            value={blocker}
            onChange={e => setBlocker(e.target.value)}
          />
          <Combobox
            label={t("tasks.prerequisites")}
            placeholder={t("tasks.prerequisitesPlaceholder")}
            options={options}
            value={prerequisites}
            onSearch={setSearch}
            onChange={ids => {
              setPrerequisites(ids);
              setChosen(others.filter(x => x.id === parent || ids.includes(x.id)));
            }}
          />
          <p className="actions">
            <Button type="submit" variant="primary" busy={action.busy}>
              {t("tasks.saveRelations")}
            </Button>
          </p>
        </form>
      )}
      <section className="dependency-map">
        {details.parent && (
          <>
            <h3>{t("tasks.parent")}</h3>
            <ul className="list">{linked(details.parent)}</ul>
          </>
        )}
        <h3>{t("tasks.prerequisites")}</h3>
        {details.prerequisite_tasks.length ? (
          <ul className="list">{details.prerequisite_tasks.map(linked)}</ul>
        ) : (
          <p className="muted">{t("tasks.noPrerequisites")}</p>
        )}
      </section>
      <div className="dependency-current">
        {task.key} · {task.title}
      </div>
      <section className="dependency-map">
        <h3>{t("tasks.subtasks")}</h3>
        {details.subtasks.length ? (
          <ul className="list">{details.subtasks.map(linked)}</ul>
        ) : (
          <p className="muted">{t("tasks.noSubtasks")}</p>
        )}
      </section>
    </div>
  );
}

function TaskActivity({wid, pid, tid}: {wid: string; pid: string; tid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const activity = useInfiniteQuery({
    queryKey: keys.task(pid, tid, "activity"),
    queryFn: ({signal, pageParam}) =>
      api.get<Schemas["ActivityPage"]>(
        `/projects/${pid}/activity?task=${tid}` + (pageParam === null ? "" : `&before=${pageParam}`),
        signal,
      ),
    initialPageParam: null as number | null,
    getNextPageParam: last => last.next ?? undefined,
  });
  const events = activity.data?.pages.flatMap(p => p.events).filter(e => !e.quiet) ?? [];
  const olderError = activity.isFetchNextPageError ? errorText(activity.error) : "";
  return (
    <>
      <LoadError
        error={olderError ? "" : errorText(activity.error)}
        busy={activity.isFetching}
        onRetry={() => void activity.refetch()}
      />
      {activity.isPending && <Skeleton lines={4} />}
      {activity.isSuccess && events.length === 0 && <EmptyState title={t("tasks.activityEmpty")} />}
      {events.length > 0 && (
        <ul className="activity-list">
          {events.map(e => (
            <ActivityEntry key={e.seq} event={e} wid={wid} pid={pid} showTask={false} />
          ))}
        </ul>
      )}
      {activity.hasNextPage && (
        <div className={olderError ? "inline-error" : "actions"}>
          {olderError && <p role="alert">{olderError}</p>}
          <Button
            aria-disabled={activity.isFetchingNextPage || undefined}
            onClick={() => {
              if (!activity.isFetchingNextPage) void activity.fetchNextPage({cancelRefetch: false});
            }}
          >
            {t(activity.isFetchingNextPage ? "common.loading" : olderError ? "common.retry" : "activity.older")}
          </Button>
        </div>
      )}
    </>
  );
}
