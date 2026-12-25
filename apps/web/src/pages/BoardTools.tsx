import {useEffect, useLayoutEffect, useRef, useState} from "react";
import {useNavigate} from "react-router";
import {useQuery} from "@tanstack/react-query";
import {Bookmark, Check, MoreHorizontal, Plus, Trash2, X} from "lucide-react";
import {errorText, keys, useAction, useApi} from "../api/react";
import {taskPriorities, taskStatuses, useMembers, usePeople, type Task, type TaskStatus} from "../api/queries";
import {useI18n, type MessageKey} from "../i18n";
import {lastUsed, paths} from "../routes";
import {useShell} from "../shell/Layout";
import {Button, ConfirmButton, Input, LoadError, Select, useToast} from "../ui";
import {Popover} from "../ui/Popover";
import {viewQuery, type BoardTask, type Only, type SavedView} from "./boardModel";
import {parseQuickAdd} from "./quickAdd";
import {reducedMotion} from "./useCardDrag";
import {taskScopes, useDraft} from "./useTask";

export function usePhone() {
  const [phone, setPhone] = useState(() => window.matchMedia("(max-width: 700px)").matches);
  useEffect(() => {
    const query = window.matchMedia("(max-width: 700px)");
    const update = () => setPhone(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return phone;
}

// Cards that change place slide there. Rectangles are captured only for actual moves.
export function useCardMotion() {
  const positions = useRef(new Map<string, DOMRect>());
  const cards = () => Array.from(document.querySelectorAll<HTMLElement>(".board [data-card-id]"));
  useLayoutEffect(() => {
    const prev = positions.current;
    if (!prev.size) return;
    for (const el of cards()) {
      const old = prev.get(el.dataset.cardId!);
      if (!old) continue;
      const rect = el.getBoundingClientRect();
      const [x, y] = [old.x - rect.x, old.y - rect.y];
      if (x || y)
        el.animate([{transform: `translate(${x}px,${y}px)`}, {transform: "translate(0,0)"}], {
          duration: 180,
          easing: "ease-out",
        });
    }
    prev.clear();
  });
  return () => {
    if (reducedMotion()) return;
    for (const el of cards()) {
      const rect = el.getBoundingClientRect();
      if (rect.height && rect.bottom > 0 && rect.top < window.innerHeight && rect.right > 0 && rect.left < innerWidth)
        positions.current.set(el.dataset.cardId!, rect);
    }
  };
}

/**
 * Types a task straight into its column (PB-1701): Enter adds it and keeps the field open for the next one, Escape
 * or the cross closes it. On the board of all projects you also choose the project.
 */
export function Composer({
  pid,
  status,
  compose,
}: {
  pid: string | null;
  status: TaskStatus;
  compose: (s: TaskStatus | null) => void;
}) {
  const {t} = useI18n();
  const api = useApi();
  const action = useAction();
  const toast = useToast();
  const {wid, projects, pid: current} = useShell();
  const members = useMembers(wid);
  const open = projects.filter(p => p.status !== "archived");
  const [chosen, choose] = useState(current);
  const project = pid ?? open.find(p => p.id === chosen)?.id ?? open[0]?.id;
  const draft = useDraft("board/" + project + "/" + status);
  const text = draft.draft?.value ?? "";
  const parsed = parseQuickAdd(text, members.data ?? []);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    field.current?.focus({preventScroll: true});
  }, []);
  useEffect(() => {
    field.current?.closest(".composer")?.scrollIntoView?.({block: "nearest", inline: "nearest"});
  }, [text, action.error]);
  const add = () => {
    if (!parsed.title || parsed.problems.length || action.busy || !project) return;
    compose(status);
    void action
      .run(
        async () => {
          const task = await api.post<Task>("/projects/" + project + "/tasks", {
            title: parsed.title.slice(0, 300),
            status,
            priority: parsed.priority ?? "normal",
            due_date: parsed.due ?? null,
            ...(parsed.assignee ? {assignee: parsed.assignee} : {}),
          });
          draft.clear();
          toast(t("table.added", {key: task.key}));
        },
        ...taskScopes(wid, project),
      )
      .then(() => {
        const input = field.current;
        const active = document.activeElement;
        if (input && (active === document.body || input.closest(".composer")?.contains(active))) input.focus();
      });
  };
  return (
    <form
      className="composer"
      onSubmit={e => {
        e.preventDefault();
        add();
      }}
    >
      {!pid && open.length > 1 && (
        <Select
          label={t("app.project")}
          hideLabel
          value={project}
          onChange={e => {
            choose(e.target.value);
            lastUsed.setProject(wid, e.target.value);
          }}
        >
          {open.map(p => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      )}
      <textarea
        ref={field}
        rows={2}
        maxLength={400}
        aria-label={t("board.addTo", {status: t(`status.${status}`)})}
        placeholder={t("board.composer")}
        value={text}
        // The field stays enabled while saving, so the next title can be typed right away.
        onChange={e => draft.set(e.target.value.replace(/\n/g, " "))}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Enter") {
            e.preventDefault();
            add();
          }
          if (e.key === "Escape") {
            e.stopPropagation();
            compose(null);
          }
        }}
      />
      {parsed.problems.map(p => (
        <span key={p.token} className="field-error" role="alert">
          {t(`quick.${p.reason}` as MessageKey, {token: p.token})}
        </span>
      ))}
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      <div className="actions">
        <Button
          type="submit"
          variant="primary"
          icon={Plus}
          busy={action.busy}
          disabled={!parsed.title || parsed.problems.length > 0}
        >
          {t("tasks.add")}
        </Button>
        <Button variant="ghost" icon={X} aria-label={t("common.close")} onClick={() => compose(null)} />
      </div>
      <small className="field-hint">{t("board.composerHint")}</small>
    </form>
  );
}

/** Everything you change about a card without opening it: column, priority, person and deadline. */
export function CardMenu({
  task: x,
  solo,
  onMove,
}: {
  task: BoardTask;
  solo: boolean;
  onMove: (status: TaskStatus) => void;
}) {
  const {t} = useI18n();
  return (
    <Popover
      label={t("board.menu", {key: x.key})}
      icon={MoreHorizontal}
      className="card-button"
      panelClass="card-menu"
      content={close => <CardFields task={x} solo={solo} onMove={onMove} close={close} />}
    />
  );
}

function CardFields({
  task: x,
  solo,
  onMove,
  close,
}: {
  task: BoardTask;
  solo: boolean;
  onMove: (status: TaskStatus) => void;
  close: () => void;
}) {
  const {t} = useI18n();
  const api = useApi();
  const action = useAction();
  const {wid} = useShell();
  const members = useMembers(wid);
  const person = usePeople(wid);
  const [date, setDate] = useState(x.due_date ?? "");
  const url = `/projects/${x.project_id}/tasks/${x.id}`;
  const scopes = taskScopes(wid, x.project_id);
  const plan = {assignee: x.assignee, due_date: x.due_date, milestone_id: x.milestone_id};
  const save = (change: Partial<typeof plan>) =>
    void action.run(() => api.put(url + "/plan", {...plan, ...change, expected: plan}), ...scopes);
  return (
    <>
      <Select
        label={t("board.moveTo")}
        data-autofocus
        value={x.status}
        onChange={e => {
          close();
          onMove(e.target.value as TaskStatus);
        }}
      >
        {taskStatuses.map(s => (
          <option key={s} value={s}>
            {t(`status.${s}`)}
          </option>
        ))}
      </Select>
      <Select
        label={t("tasks.priority")}
        value={x.priority}
        disabled={action.busy}
        onChange={e =>
          void action.run(() => api.put(url, {priority: e.target.value, expected: {priority: x.priority}}), ...scopes)
        }
      >
        {taskPriorities.map(p => (
          <option key={p} value={p}>
            {t(`priority.${p}`)}
          </option>
        ))}
      </Select>
      {!solo && (
        <Select
          label={t("plan.assignee")}
          value={x.assignee ?? ""}
          disabled={action.busy}
          onChange={e => save({assignee: e.target.value || null})}
        >
          <option value="">{t("common.unassigned")}</option>
          {(members.data ?? []).map(m => (
            <option key={m.subject} value={m.subject}>
              {person(m.subject)}
            </option>
          ))}
        </Select>
      )}
      {/* A date saves when you leave the field, so a half-typed year is never stored. */}
      <Input
        label={t("plan.deadline")}
        type="date"
        max="9998-12-31"
        disabled={action.busy}
        value={date}
        onChange={e => setDate(e.target.value)}
        onBlur={() => date !== (x.due_date ?? "") && save({due_date: date || null})}
        onKeyDown={e => e.key === "Enter" && e.currentTarget.blur()}
      />
      {action.error && <p role="alert">{errorText(action.error)}</p>}
    </>
  );
}

/** Saved filter combinations of the board of all projects, kept per person on the server. */
export function Views({
  project,
  status,
  only,
  mode,
}: {
  project: string;
  status: string;
  only: Only;
  mode: "all" | "mine" | "focus";
}) {
  const {t} = useI18n();
  const api = useApi();
  const action = useAction();
  const navigate = useNavigate();
  const {wid} = useShell();
  const key = keys.workspace(wid, "saved-views");
  const views = useQuery({
    queryKey: key,
    queryFn: ({signal}) => api.get<SavedView[]>(`/workspaces/${wid}/saved-views`, signal),
  });
  const state = {mode, status: status || null, only: only || null, project: project || null};
  const here = viewQuery({id: "", name: "", ...state} as SavedView);
  const current = here ? views.data?.find(v => viewQuery(v) === here) : undefined;
  return (
    <Popover
      label={t("board.views")}
      icon={Bookmark}
      variant="ghost"
      panelClass="views-panel"
      content={close => (
        <>
          <LoadError error={errorText(views.error)} busy={views.isFetching} onRetry={() => void views.refetch()} />
          {views.data?.map(v => (
            <div key={v.id} className="view-row">
              <button
                type="button"
                className="side-link"
                aria-pressed={v.id === current?.id}
                onClick={() => {
                  close();
                  navigate(paths.section(wid, "board") + "?" + viewQuery(v));
                }}
              >
                <span className="side-label">{v.name}</span>
                {v.id === current?.id && <Check size={16} aria-hidden />}
              </button>
              <ConfirmButton
                variant="ghost"
                icon={Trash2}
                aria-label={t("planning.deleteView", {name: v.name})}
                title={t("planning.deleteViewTitle")}
                message={t("planning.deleteViewText", {name: v.name})}
                confirmLabel={t("common.delete")}
                busy={action.busy}
                error={errorText(action.error)}
                onConfirm={() => action.run(() => api.del(`/workspaces/${wid}/saved-views/${v.id}`), key)}
              />
            </div>
          ))}
          <form
            className="stack"
            onSubmit={e => {
              e.preventDefault();
              const form = e.currentTarget;
              const name = String(new FormData(form).get("name"));
              void action
                .run(() => api.post(`/workspaces/${wid}/saved-views`, {name, ...state}), key)
                .then(ok => ok && form.reset());
            }}
          >
            <Input
              name="name"
              label={t("planning.viewName")}
              hint={t("board.viewsHint")}
              maxLength={100}
              required
              autoComplete="off"
            />
            {action.error && <p role="alert">{errorText(action.error)}</p>}
            <Button type="submit" icon={Plus} busy={action.busy}>
              {t("planning.saveView")}
            </Button>
          </form>
        </>
      )}
    >
      {current?.name ?? t("board.views")}
    </Popover>
  );
}
