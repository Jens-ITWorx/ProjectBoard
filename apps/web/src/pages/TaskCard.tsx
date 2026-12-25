import {memo, type KeyboardEvent, type PointerEvent, type ReactNode} from "react";
import {Link} from "react-router";
import {Ban, CalendarDays, CalendarX, ChevronsUp, ArrowDown, ArrowUp, ListChecks, MessageSquare} from "lucide-react";
import {daysUntil, locales, useI18n, type Lang} from "../i18n";
import type {BoardTask} from "./boardModel";
import {initials} from "./boardModel";
import "./cards.css";

/** What a card needs. The board knows everything; Today knows a little less. */
export type CardTask = Pick<
  BoardTask,
  "id" | "project_id" | "project" | "key" | "title" | "status" | "assignee" | "due_date" | "blocked"
> &
  Partial<Pick<BoardTask, "checklist_done" | "checklist_total" | "comments" | "historical_done">> & {
    priority: string;
    /** Why it is stuck, when that is known. */
    reason?: string | null;
  };

const PRIORITY = {critical: ChevronsUp, high: ArrowUp, low: ArrowDown};

/** "Vandaag", "Morgen", "vr 18 dec"; the year only when it is far enough away to be unclear. */
export function useShortDate() {
  const {lang, t} = useI18n();
  return (day: string) => {
    const diff = daysUntil(day);
    if (diff === 0) return t("board.today");
    if (diff === 1) return t("board.tomorrow");
    if (diff === -1) return t("board.yesterday");
    return dayLabel(day, lang);
  };
}
export function dayLabel(day: string, lang: Lang) {
  const [y, m, d] = day.slice(0, 10).split("-").map(Number);
  return new Intl.DateTimeFormat(locales[lang], {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(Math.abs(daysUntil(day)) < 300 ? {} : {year: "numeric"}),
    timeZone: "UTC",
  }).format(Date.UTC(y, m - 1, d));
}

export const isOpen = (status: string) => status !== "done" && status !== "cancelled";

export function Due({value, status}: {value: string | null; status: string}) {
  const {t} = useI18n();
  const short = useShortDate();
  if (!value) return null;
  const late = isOpen(status) && daysUntil(value) < 0;
  const soon = isOpen(status) && !late && daysUntil(value) === 0;
  const Icon = late ? CalendarX : CalendarDays;
  return (
    <span className={"card-due" + (late ? " late" : soon ? " soon" : "")}>
      <Icon size={13} aria-hidden />
      <time dateTime={value}>{short(value)}</time>
      {late && <span className="sr-only">, {t("time.overdue")}</span>}
    </span>
  );
}

/**
 * One task, with what you need to decide. `named` adds the project's name, for places where projects are mixed.
 * Memoized (M15): with stable props a card does not re-render when the board around it does.
 */
export const TaskCard = memo(function TaskCard({
  task: x,
  color,
  href,
  linkState,
  person,
  named = false,
  busy = false,
  className = "",
  actions,
  onKeyDown,
  onPointerDown,
}: {
  task: CardTask;
  color: string;
  href: string;
  linkState?: unknown;
  /** Readable name of an assignee; leave it out where everyone is the same person. */
  person?: (subject: string) => string;
  named?: boolean;
  busy?: boolean;
  className?: string;
  actions?: ReactNode;
  onKeyDown?: (e: KeyboardEvent) => void;
  onPointerDown?: (e: PointerEvent<HTMLElement>) => void;
}) {
  const {t} = useI18n();
  const Priority = PRIORITY[x.priority as keyof typeof PRIORITY];
  const stuck = !!x.blocked && isOpen(x.status);
  const more = !!Priority || !!x.due_date || !!x.checklist_total || !!x.comments || (!!person && !!x.assignee);
  return (
    <article
      className={`task-card ${color} ${named ? "named" : ""} ${isOpen(x.status) ? "" : "closed"} ${className}`}
      data-card-id={x.id}
      aria-busy={busy || undefined}
      onPointerDown={onPointerDown}
      onDragStart={e => e.preventDefault()}
    >
      <span className="card-top">
        {named && <span className="card-head">{x.project}</span>}
        <span className="card-key num">{x.key}</span>
      </span>
      <Link
        className="card-title"
        to={href}
        state={linkState ?? {inApp: true}}
        draggable={false}
        onKeyDown={onKeyDown}
        aria-label={t("planning.openTask", {key: x.key, title: x.title})}
      >
        {x.title}
      </Link>
      {x.historical_done && <span className="card-stuck">{t("tasks.importPending")}</span>}
      {stuck && (
        <span className="card-stuck">
          <Ban size={13} aria-hidden /> <span>{x.reason || t("overview.blocked")}</span>
        </span>
      )}
      {more && (
        <span className="card-meta">
          {Priority && (
            <span className={"card-priority " + x.priority}>
              <Priority size={13} aria-hidden /> {t(`priority.${x.priority}` as never)}
            </span>
          )}
          <Due value={x.due_date} status={x.status} />
          {!!x.checklist_total && (
            <span
              className="card-count num"
              role="img"
              title={t("board.checklist", {done: x.checklist_done ?? 0, total: x.checklist_total})}
              aria-label={t("board.checklist", {done: x.checklist_done ?? 0, total: x.checklist_total})}
            >
              <ListChecks size={13} aria-hidden /> {x.checklist_done}/{x.checklist_total}
            </span>
          )}
          {!!x.comments && (
            <span
              className="card-count num"
              role="img"
              title={t("board.comments", {count: x.comments})}
              aria-label={t("board.comments", {count: x.comments})}
            >
              <MessageSquare size={13} aria-hidden /> {x.comments}
            </span>
          )}
          {person && x.assignee && (
            <span className="avatar" title={person(x.assignee)} aria-label={person(x.assignee)} role="img">
              {initials(person(x.assignee))}
            </span>
          )}
        </span>
      )}
      {actions}
    </article>
  );
});
