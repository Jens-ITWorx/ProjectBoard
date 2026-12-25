import type {ReactNode} from "react";
import {Link} from "react-router";
import {Bot, User} from "lucide-react";
import {formatDate, useI18n, type MessageKey} from "./i18n";
import {paths} from "./routes";
import {RelativeTime} from "./ui";
import type {Schemas} from "./api/queries";

type Entry = Schemas["ActivityEntry"];
/** One entry of any activity list; the dashboard and the workspace's news leave some of the marks out. */
export type ActivityEvent = Omit<Entry, "quiet" | "seqs" | "unread"> &
  Partial<Pick<Entry, "quiet" | "seqs" | "unread">>;

/** OIDC subjects are often opaque ids; never show those as a name. */
const OPAQUE = /^[0-9a-f-]{20,}$/i;
export function usePerson() {
  const {t} = useI18n();
  return (name: string | null | undefined) =>
    !name ? t("activity.system") : OPAQUE.test(name) ? t("activity.someone") : name;
}

const VERBS: Record<string, string[]> = {
  task: ["insert", "update", "delete"],
  checklist_item: ["insert", "update", "delete"],
  task_dependency: ["insert", "delete"],
  task_plan: ["insert", "update"],
  verification_criterion: ["insert", "update", "delete"],
  verification_evidence: ["insert", "update", "delete"],
  verification_review: ["insert"],
  milestone: ["insert", "update", "delete"],
  project: ["insert", "update"],
  project_repository: ["insert", "delete"],
  repository_activity: ["insert", "update"],
  agent_event: ["insert"],
  task_comment: ["insert", "delete"],
  task_repeat: ["insert", "update", "delete"],
};

/** "Alice changed PB-0012 'Login fix': status Backlog → Done · 5 min ago", with a link to the task. */
export function ActivityEntry({
  event,
  wid,
  pid,
  showTask = true,
  compact = false,
  children,
}: {
  event: ActivityEvent;
  wid: string;
  pid: string;
  showTask?: boolean;
  /** PB-1423: two lines at most; the changes join the time on the second line. */
  compact?: boolean;
  /** Trailing actions, such as "mark read". */
  children?: ReactNode;
}) {
  const {t, lang} = useI18n();
  const person = usePerson();
  const known = VERBS[event.entity]?.includes(event.operation);
  const verb = known
    ? t(`activity.verb.${event.entity}.${event.operation}` as MessageKey)
    : t(`activity.verb.generic.${event.operation}` as MessageKey);
  const value = (field: string, v: unknown): string => {
    if (v === null || v === undefined || v === "") return t("activity.none");
    if (typeof v === "boolean") return v ? t("activity.yes") : t("activity.no");
    if (field === "status") return t(`status.${String(v)}` as MessageKey);
    if (field === "priority") return t(`priority.${String(v)}` as MessageKey);
    if (field === "assignee") return person(String(v));
    if (field === "decision") return t(`verification.${String(v)}` as MessageKey);
    if (field === "due_date") return formatDate(String(v), lang);
    return String(v);
  };
  const fieldName = (f: string) => {
    const key = `activity.field.${f}` as MessageKey;
    const label = t(key);
    return label === key ? f.replaceAll("_", " ") : label;
  };
  const extra: ReactNode[] = [];
  if (event.entity === "verification_review" && event.detail.decision)
    extra.push(value("decision", event.detail.decision));
  const agentAction = event.entity === "agent_event" && event.detail.action ? String(event.detail.action) : null;
  const agentVerb = agentAction ? t(`agents.action.${agentAction}` as MessageKey) : null;
  const ActorIcon = event.actor?.kind === "agent" ? Bot : User;

  return (
    <li className={event.unread ? "activity-entry unread" : "activity-entry"}>
      <p className="activity-line">
        {event.unread && (
          <span className="unread-dot" title={t("activity.unreadOne")} aria-label={t("activity.unreadOne")} />
        )}
        <ActorIcon size={14} aria-hidden className="meta" />
        <strong>{person(event.actor?.name)}</strong>{" "}
        <span>{agentVerb && !agentVerb.startsWith("agents.") ? agentVerb : verb}</span>
        {event.label && event.entity !== "task" && <span className="activity-label"> “{event.label}”</span>}
        {extra.length > 0 && <span className="meta"> ({extra.join(", ")})</span>}
        {showTask && event.task && (
          <>
            {" · "}
            {event.task.exists ? (
              <Link state={{inApp: true}} to={paths.task(wid, pid, event.task.id)}>
                <span className="num">{event.task.key}</span> {event.task.title}
              </Link>
            ) : (
              <span>
                <span className="num">{event.task.key}</span> {event.task.title}
              </span>
            )}
          </>
        )}
      </p>
      {!compact && event.changes.length > 0 && (
        <ul className="activity-changes">
          {event.changes.map(c => (
            <li key={c.field}>
              {"from" in c || "to" in c ? (
                <>
                  {fieldName(c.field)}: {value(c.field, c.from)} → <strong>{value(c.field, c.to)}</strong>
                </>
              ) : (
                t("activity.fieldChanged", {field: fieldName(c.field)})
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="activity-foot">
        {compact && event.changes.length > 0 && (
          <span className="meta activity-summary">
            {event.changes
              .map(c =>
                "from" in c || "to" in c
                  ? `${fieldName(c.field)}: ${value(c.field, c.to)}`
                  : t("activity.fieldChanged", {field: fieldName(c.field)}),
              )
              .join(" · ")}
          </span>
        )}
        <span className="meta">
          <RelativeTime value={event.recorded_at} />
        </span>
        {children}
      </div>
    </li>
  );
}
