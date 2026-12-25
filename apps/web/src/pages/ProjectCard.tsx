import {Link} from "react-router";
import {Ban, CalendarX, Flag} from "lucide-react";
import {taskStatuses, type Project, type Stats, type TaskStatus} from "../api/queries";
import {daysUntil, useI18n} from "../i18n";
import {projectMark} from "../projectOrder";
import {paths} from "../routes";
import {Favorite} from "../shell/Favorite";
import {useShell} from "../shell/Layout";
import {Badge, type Tone} from "../ui";
import {dayLabel} from "./TaskCard";
import "./cards.css";
import "./daily.css";

const projectTone: Record<string, Tone> = {
  active: "success",
  paused: "warning",
  archived: "neutral",
  maintenance: "info",
  planned: "info",
  idea: "neutral",
};

export function ProjectStatus({status}: {status: string}) {
  const {t} = useI18n();
  return (
    <Badge tone={projectTone[status] ?? "neutral"}>
      {status in projectTone ? t(`projectStatus.${status}` as never) : status}
    </Badge>
  );
}

/** From done to still to start, so progress reads from left to right. */
const ORDER = taskStatuses.filter(s => s !== "cancelled").reverse();

/** How the project's tasks are spread over the columns, as one thin bar. */
function FlowBar({flow}: {flow: Partial<Record<TaskStatus, number>>}) {
  const {t} = useI18n();
  const filled = ORDER.filter(s => flow[s]);
  const list = filled.map(s => `${t(`status.${s}`)} ${flow[s]}`).join(", ");
  return (
    <div className="flow-bar" role="img" aria-label={t("project.columns", {list})} title={list}>
      {filled.map(s => (
        <span key={s} className={"flow-" + s} style={{flexGrow: flow[s]}} />
      ))}
    </div>
  );
}

/** Only projects with open work and a known last change can be idle. */
export function idle(r?: Stats, now = Date.now()) {
  return !!(r && r.total > r.done && r.last_activity && Date.parse(r.last_activity) <= now - 14 * 86400000);
}

export function risk(r?: Stats) {
  return r ? r.overdue + r.blocked + Number(!!r.milestone?.due_date && daysUntil(r.milestone.due_date) < 0) : 0;
}

/** A project in the gallery: name, how far it is, and only what needs attention. */
export function ProjectCard({project: p, stats}: {project: Project; stats?: Stats}) {
  const {t, lang, number} = useI18n();
  const {wid, color} = useShell();
  const archived = p.status === "archived";
  const milestone = stats?.milestone;
  const passed = !!milestone?.due_date && daysUntil(milestone.due_date) < 0;
  return (
    <article className={`project-card ${color(p.id)} ${archived ? "closed" : ""}`}>
      <div className="project-card-head">
        <span className="project-chip" aria-hidden>
          {projectMark(p)}
        </span>
        <h3>
          <Link to={paths.project(wid, p.id)} title={p.name}>
            {p.name}
          </Link>
        </h3>
        <Favorite kind="project" wid={wid} id={p.id} />
      </div>
      {p.status !== "active" && <ProjectStatus status={p.status} />}
      {stats?.flow && stats.total > 0 && <FlowBar flow={stats.flow} />}
      {stats && (
        <p className="project-card-foot">
          <span className={stats.total > 0 && stats.done === stats.total ? "num all-finished" : "num"}>
            {!stats.total
              ? t("project.noTasks")
              : stats.done === stats.total
                ? t("project.allDone")
                : t("project.progress", {done: number(stats.done), total: number(stats.total)})}
          </span>
          {!archived && idle(stats) && <span>{t("project.idle")}</span>}
          {!archived && stats.overdue > 0 && (
            <span className="alert">
              <CalendarX size={13} aria-hidden /> {t("project.late", {count: number(stats.overdue)})}
            </span>
          )}
          {!archived && stats.blocked > 0 && (
            <span className="alert">
              <Ban size={13} aria-hidden /> {t("project.blocked", {count: number(stats.blocked)})}
            </span>
          )}
        </p>
      )}
      {!archived && milestone && (
        <p className={"project-card-milestone" + (passed ? " alert" : "")}>
          <Flag size={13} aria-hidden />
          <span>
            {milestone.name}
            {milestone.due_date && `, ${dayLabel(milestone.due_date, lang)}`}
            {passed && ` (${t("project.milestoneLate")})`}
          </span>
        </p>
      )}
    </article>
  );
}
