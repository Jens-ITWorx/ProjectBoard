import {useLayoutEffect, useMemo, useRef, useState} from "react";
import {Link, useLocation} from "react-router";
import {useQuery} from "@tanstack/react-query";
import {Flag, Plus, Trash2} from "lucide-react";
import {errorText, keys, useAction, useApi} from "../api/react";
import {Dependencies} from "../Dependencies";
import {daysUntil, locales, useI18n} from "../i18n";
import {paths} from "../routes";
import {useShell} from "../shell/Layout";
import {todayISO} from "../time";
import {Button, Checkbox, ConfirmButton, Dialog, Input, LoadError, Skeleton, StatusBadge, useToast} from "../ui";
import {useCards} from "./Board";
import type {BoardTask} from "./boardModel";
import {dayLabel, Due, isOpen} from "./TaskCard";
import {DAY, pack, REACH, scales, span, ticks, toDay, toISO, type Scale, type Tick} from "./timelineModel";
import {useCardDrag} from "./useCardDrag";
import {taskScopes} from "./useTask";
import type {Schemas} from "../api/queries";
import "./cards.css";
import "./timeline.css";

type Milestone = Schemas["RoadmapMilestone"];
const progress = (m: Milestone) => ({
  total: m.tasks.filter(x => x.status !== "cancelled").length,
  done: m.tasks.filter(x => x.status === "done").length,
});

const CHIP = 210;
const ROW = 44;
const TRAY = 24;
const SCALE_KEY = "pref:timeline";
function savedScale(): Scale {
  try {
    const value = localStorage.getItem(SCALE_KEY);
    return scales.find(s => s === value) ?? "month";
  } catch {
    return "month";
  }
}

/** A project in time (PB-1701): milestones as flags, tasks on their deadline. Drag a task to give it another day. */
export function Timeline({pid}: {pid: string}) {
  const api = useApi();
  const {t, lang} = useI18n();
  const toast = useToast();
  const action = useAction();
  const location = useLocation();
  const {wid, projects, workspace, color} = useShell();
  const project = projects.find(p => p.id === pid);
  const canEdit = !!workspace && workspace.role !== "viewer" && project?.status !== "archived";
  const today = todayISO();
  const cards = useCards(pid);
  const roadmap = useQuery({
    queryKey: keys.project(pid, "roadmap"),
    queryFn: ({signal}) => api.get<Milestone[]>(`/projects/${pid}/roadmap`, signal),
  });
  const [scale, setScale] = useState<Scale>(savedScale);
  const [showDone, setShowDone] = useState(false);
  const [allUndated, setAllUndated] = useState(false);
  const [editing, setEditing] = useState<Milestone | "new" | null>(null);

  const tasks = useMemo(() => cards.data ?? [], [cards.data]);
  const visible = tasks.filter(x => x.status !== "cancelled" && (showDone || x.status !== "done"));
  const dated = visible.filter(x => x.due_date);
  const undated = tasks.filter(x => !x.due_date && isOpen(x.status));
  const flags = (roadmap.data ?? []).filter(m => m.due_date);
  const loose = (roadmap.data ?? []).filter(m => !m.due_date);
  const {from: start, to} = span(
    [...dated, ...flags].map(x => x.due_date!),
    today,
    scale,
  );
  const width = DAY[scale];
  // Keep the Monday boundary while allowing today to sit in the middle on wide screens.
  const from = start - 7 * Math.ceil(90 / width);
  const clamp = (day: number) => Math.min(Math.max(day, toDay(today) - REACH), toDay(today) + REACH);
  const at = (iso: string) => (clamp(toDay(iso)) - from) * width;
  const header = ticks(from, to, scale);
  const flagRows = pack(
    flags.map(m => ({x: at(m.due_date!), m})),
    170,
  );
  const taskRows = pack(
    dated.map(task => ({x: at(task.due_date!), task})),
    CHIP,
  );
  const flagsHeight = flagRows.rows * ROW;

  const scroller = useRef<HTMLDivElement>(null);
  const position = useRef<{pid: string; scale: Scale; now: number} | null>(null);
  const ready = cards.data !== undefined || roadmap.data !== undefined;
  const now = at(today);
  const cardsError = errorText(cards.error);
  const roadmapError = errorText(roadmap.error);
  const pending = cards.isPending || roadmap.isPending;
  const centerToday = () => {
    const el = scroller.current;
    const marker = el?.querySelector<HTMLElement>(".timeline-now");
    if (el && marker) el.scrollLeft = marker.offsetLeft - el.clientWidth / 2;
  };
  // The pane can still be resizing when its lazy route resolves.
  useLayoutEffect(() => {
    if (!scroller.current || typeof ResizeObserver === "undefined") return;
    const resize = new ResizeObserver(centerToday);
    resize.observe(scroller.current);
    return () => resize.disconnect();
  }, [ready, scale]);

  useLayoutEffect(() => {
    const node = scroller.current;
    if (!ready || !node) {
      position.current = null;
      return;
    }
    const previous = position.current;
    if (!previous || previous.pid !== pid || previous.scale !== scale) {
      centerToday();
    } else {
      // A late feed can extend the track to the left without shifting the visible dates.
      node.scrollLeft += now - previous.now;
    }
    position.current = {pid, scale, now};
  }, [ready, pid, scale, now]);

  const plan = (x: BoardTask, due: string | null) => {
    const old = {assignee: x.assignee, due_date: x.due_date, milestone_id: x.milestone_id};
    if (due === old.due_date) return;
    const put = (next: string | null, expected: typeof old) =>
      action.run(
        () => api.put(`/projects/${pid}/tasks/${x.id}/plan`, {...expected, due_date: next, expected}),
        ...taskScopes(wid, pid),
      );
    void put(due, old).then(ok => {
      if (!ok) return;
      toast(
        due ? t("timeline.planned", {key: x.key, date: dayLabel(due, lang)}) : t("timeline.unplanned", {key: x.key}),
        {
          action: {label: t("common.undo"), run: () => void put(old.due_date, {...old, due_date: due})},
        },
      );
    });
  };
  const {drag, onPointerDown} = useCardDrag((id, target) => {
    const x = tasks.find(row => row.id === id);
    if (x) plan(x, target.zone === "undated" ? null : target.zone);
  });

  const chip = (x: BoardTask, style?: {left: number; top: number; width: number}) => (
    <div
      key={x.id}
      className={`chip-card ${color(pid)} ${isOpen(x.status) ? "" : "closed"} ${drag?.id === x.id ? "lifted" : ""}`}
      style={style}
      data-card-id={x.id}
      onPointerDown={canEdit ? onPointerDown : undefined}
      onDragStart={e => e.preventDefault()}
    >
      <Link
        to={paths.task(wid, pid, x.id) + location.search}
        state={{inApp: true}}
        draggable={false}
        title={x.title}
        aria-label={t("planning.openTask", {key: x.key, title: x.title})}
      >
        {x.title}
      </Link>
      <Due value={x.due_date} status={x.status} />
    </div>
  );
  const pickScale = (s: Scale) => {
    setScale(s);
    try {
      localStorage.setItem(SCALE_KEY, s);
    } catch {
      /* this visit only */
    }
  };
  const tick = (x: Tick, upper: boolean) => {
    const date = new Date(x.day * 864e5);
    const f = (o: Intl.DateTimeFormatOptions) =>
      new Intl.DateTimeFormat(locales[lang], {...o, timeZone: "UTC"}).format(date);
    if (x.kind === "quarter")
      return t("timeline.quarterOf", {quarter: Math.floor(date.getUTCMonth() / 3) + 1, year: f({year: "numeric"})});
    if (x.kind === "month") return upper ? f({month: "long", year: "numeric"}) : f({month: "short"});
    if (x.kind === "day") return f({weekday: "narrow"}) + " " + date.getUTCDate();
    return String(date.getUTCDate());
  };
  const target = drag?.target?.zone;
  const nothing = cards.isSuccess && roadmap.isSuccess && !dated.length && !flags.length;

  return (
    <section className="timeline" aria-label={t("timeline.label")}>
      <div className="actions timeline-bar">
        <div className="segments" role="group" aria-label={t("timeline.scale")}>
          {scales.map(s => (
            <button key={s} type="button" aria-pressed={s === scale} onClick={() => pickScale(s)}>
              {t(`timeline.${s}`)}
            </button>
          ))}
        </div>
        <Button onClick={centerToday} disabled={!ready}>
          {t("timeline.today")}
        </Button>
        <Checkbox label={t("timeline.showDone")} checked={showDone} onChange={e => setShowDone(e.target.checked)} />
        <span className="spacer" />
        {canEdit && (
          <Button icon={Plus} onClick={() => setEditing("new")}>
            {t("timeline.addMilestone")}
          </Button>
        )}
      </div>
      <LoadError
        error={cardsError ? t("timeline.tasksError", {detail: cardsError}) : ""}
        busy={cards.isFetching}
        onRetry={() => void cards.refetch()}
      />
      <LoadError
        error={roadmapError ? t("timeline.milestonesError", {detail: roadmapError}) : ""}
        busy={roadmap.isFetching}
        onRetry={() => void roadmap.refetch()}
      />
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {!ready && pending && <Skeleton lines={1} height={260} />}
      {ready && pending && (
        <p className="meta" role="status">
          {t("timeline.loadingRemaining")}
        </p>
      )}
      {ready && (
        <div
          ref={scroller}
          className="timeline-scroll"
          data-scroll-x
          tabIndex={0}
          role="group"
          aria-label={t("timeline.label")}
        >
          <div className={"timeline-track scale-" + scale} style={{width: (to - from) * width}}>
            {[header.upper, header.lower].map((row, i) => (
              <div key={i} className={"timeline-ticks " + (i ? "lower" : "upper")} aria-hidden>
                {row.map(x => (
                  <span
                    key={x.day}
                    className={x.kind === "day" && (x.day + 3) % 7 > 4 ? "weekend" : undefined}
                    style={{width: x.days * width}}
                  >
                    <i>{x.days * width > 18 || x.kind === "day" ? tick(x, i === 0) : ""}</i>
                  </span>
                ))}
              </div>
            ))}
            <div
              className="timeline-lanes"
              style={{
                height: Math.max(flagsHeight + taskRows.rows * ROW + 56, 240),
                backgroundSize: `${7 * width}px 100%`,
              }}
            >
              {/* Every day is a place to drop a task, but only while one is being dragged. */}
              {drag &&
                Array.from({length: to - from}, (_, i) => toISO(from + i)).map((day, i) => (
                  <div
                    key={day}
                    className={"timeline-day" + (target === day ? " over" : "")}
                    data-zone={day}
                    style={{left: i * width, width}}
                  >
                    {target === day && <span>{dayLabel(day, lang)}</span>}
                  </div>
                ))}
              <div className="timeline-now" style={{left: now}}>
                <span>{t("timeline.today")}</span>
              </div>
              {flagRows.placed.map(({m, x, row}) => {
                const {done, total} = progress(m);
                const late = daysUntil(m.due_date!) < 0 && (done < total || !total);
                return (
                  <div
                    key={m.id}
                    className={"timeline-flag" + (total && done === total ? " complete" : late ? " late" : "")}
                    style={{left: x, top: 30 + row * ROW}}
                  >
                    <button
                      type="button"
                      title={m.name}
                      aria-label={t("timeline.milestone", {
                        name: m.name,
                        date: dayLabel(m.due_date!, lang),
                        done,
                        total,
                      })}
                      onClick={() => setEditing(m)}
                    >
                      <Flag size={13} aria-hidden /> <span>{m.name}</span>
                    </button>
                  </div>
                );
              })}
              {taskRows.placed.map(({task, x, row}) =>
                chip(task, {left: x, top: 38 + flagsHeight + row * ROW, width: CHIP}),
              )}
              {nothing && !drag && <p className="timeline-empty">{t("timeline.empty")}</p>}
            </div>
          </div>
        </div>
      )}
      {loose.length > 0 && (
        <div className="timeline-loose">
          <h2>{t("timeline.undatedMilestones")}</h2>
          {loose.map(m => (
            <Button key={m.id} icon={Flag} onClick={() => setEditing(m)}>
              {m.name}
            </Button>
          ))}
        </div>
      )}
      {ready && (undated.length > 0 || drag) && (
        <section className={"tray" + (target === "undated" ? " over" : "")} data-zone="undated">
          <h2>
            {t("timeline.undated")} <span className="num muted">{undated.length}</span>
          </h2>
          {canEdit && <p className="meta">{t("timeline.undatedHint")}</p>}
          <div className="tray-cards">{undated.slice(0, allUndated ? undefined : TRAY).map(x => chip(x))}</div>
          {!allUndated && undated.length > TRAY && (
            <Button variant="ghost" onClick={() => setAllUndated(true)}>
              {t("board.more", {count: undated.length - TRAY})}
            </Button>
          )}
        </section>
      )}
      <details className="waiting">
        <summary>{t("timeline.waiting")}</summary>
        <Dependencies wid={wid} pid={pid} />
      </details>
      {editing && (
        <MilestoneDialog
          key={editing === "new" ? "new" : editing.id}
          pid={pid}
          milestone={editing === "new" ? null : editing}
          canEdit={canEdit}
          onClose={() => setEditing(null)}
        />
      )}
    </section>
  );
}

function MilestoneDialog({
  pid,
  milestone: m,
  canEdit,
  onClose,
}: {
  pid: string;
  milestone: Milestone | null;
  canEdit: boolean;
  onClose: () => void;
}) {
  const api = useApi();
  const {t, number, date} = useI18n();
  const {wid} = useShell();
  const action = useAction();
  const base = `/projects/${pid}/milestones`;
  const scopes = [keys.project(pid, "roadmap"), keys.workspace(wid, "portfolio")];
  const {done, total} = m ? progress(m) : {done: 0, total: 0};
  return (
    <Dialog
      title={m?.name ?? t("timeline.newMilestone")}
      onClose={onClose}
      actions={
        canEdit && (
          <>
            {m && (
              <ConfirmButton
                variant="ghost"
                icon={Trash2}
                disabled={m.tasks.length > 0}
                title={t("planning.deleteMilestoneTitle")}
                message={t("planning.deleteMilestoneText", {name: m.name})}
                confirmLabel={t("common.delete")}
                busy={action.busy}
                error={errorText(action.error)}
                onConfirm={() =>
                  action
                    .run(() => api.del(`${base}/${m.id}`), ...scopes)
                    .then(ok => {
                      if (ok) onClose();
                      return ok;
                    })
                }
              >
                {t("planning.deleteMilestone")}
              </ConfirmButton>
            )}
            <span className="spacer" />
            <Button type="submit" form="milestone" variant="primary" busy={action.busy}>
              {m ? t("common.update") : t("planning.addMilestone")}
            </Button>
          </>
        )
      }
    >
      {canEdit ? (
        <form
          id="milestone"
          className="stack"
          onSubmit={e => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const body = {name: f.get("name"), due_date: f.get("due") || null};
            void action
              .run(() => (m ? api.put(`${base}/${m.id}`, body) : api.post(base, body)), ...scopes)
              .then(ok => ok && onClose());
          }}
        >
          {action.error && <p role="alert">{errorText(action.error)}</p>}
          <Input
            data-autofocus
            name="name"
            label={t("planning.milestoneName")}
            defaultValue={m?.name}
            required
            maxLength={200}
          />
          <Input
            name="due"
            type="date"
            max="9998-12-31"
            label={t("planning.milestoneDue")}
            defaultValue={m?.due_date ?? ""}
          />
        </form>
      ) : (
        m?.due_date && <p>{date(m.due_date)}</p>
      )}
      {m && (
        <div className="milestone-tasks">
          {total > 0 ? (
            <p className="progress-line meta">
              <progress value={done} max={total} aria-hidden />
              <span className="num">{t("project.progress", {done: number(done), total: number(total)})}</span>
            </p>
          ) : (
            <p className="meta">{t("timeline.milestoneHint")}</p>
          )}
          {m.tasks.map(x => (
            <div key={x.id} className="actions">
              <Link className="row-link grow" to={paths.task(wid, pid, x.id) + "?view=plan"} onClick={onClose}>
                {x.title}
              </Link>
              <StatusBadge status={x.status} />
            </div>
          ))}
        </div>
      )}
    </Dialog>
  );
}
