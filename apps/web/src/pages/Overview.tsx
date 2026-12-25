import {useState} from "react";
import {ActivityEntry} from "../ActivityEntry";
import {Link} from "react-router";
import {Ban, CalendarX, ShieldCheck, Target} from "lucide-react";
import {errorText} from "../api/react";
import {useDashboard, type DashTask, type Dashboard} from "../api/dashboard";
import {usePeople, usePortfolio, useSolo} from "../api/queries";
import {locales, useI18n} from "../i18n";
import {splitProjects} from "../projectOrder";
import {paths} from "../routes";
import {useFavorites} from "../shell/Favorite";
import {useShell} from "../shell/Layout";
import {EmptyState, Page} from "../shell/Page";
import {LoadError, Skeleton} from "../ui";
import {ProjectCard, idle, risk} from "./ProjectCard";
import {TaskCard} from "./TaskCard";

// PB-1419: the most urgent reason first; a task listed for several reasons shows only under the first.
export const TODAY_ORDER = ["overdue", "blocked", "review", "focus"] as const;
type Why = (typeof TODAY_ORDER)[number];
export type TodayItem = {task: DashTask; why: Why};

/** One "Vandaag" list from the dashboard's panels: every task once, under its most urgent reason. */
export function todayList(d: Pick<Dashboard, Why>): TodayItem[] {
  const seen = new Set<string>();
  const out: TodayItem[] = [];
  for (const why of TODAY_ORDER)
    for (const task of d[why])
      if (!seen.has(task.id)) {
        seen.add(task.id);
        out.push({task, why});
      }
  return out;
}

const icons = {overdue: CalendarX, blocked: Ban, review: ShieldCheck, focus: Target};
/** Cards per column; the rest is one click away on the board. */
const SHOWN = 4;

/** Today (PB-1701): the cards that need you in four columns, and under them every project. */
export function Overview() {
  const {t, lang} = useI18n();
  const {wid, account, workspace, projects, projectsLoaded, loadFailed, color} = useShell();
  const dash = useDashboard(wid);
  const portfolio = usePortfolio(wid);
  const person = usePeople(wid);
  const solo = useSolo(wid);
  const favorites = new Set(
    useFavorites(wid)
      .filter(x => x.kind === "project")
      .map(x => x.id),
  );
  const d = dash.data;
  const list = d ? todayList(d) : [];
  const board = paths.section(wid, "board");
  const links: Record<Why, string> = {
    overdue: board + "?only=overdue",
    blocked: board + "?only=blocked",
    review: board + "?status=verification",
    focus: board + "?mode=focus",
  };
  const resume = d?.resume?.filter(task => !list.some(x => x.task.id === task.id)) ?? [];
  const metrics = [
    ["open", "Open", board + "?only=open"],
    ["blocked", t("today.blocked"), links.blocked],
    ["overdue", t("today.overdue"), links.overdue],
    ["done", t("status.done"), board + "?status=done"],
  ] as const;
  const columns = TODAY_ORDER.map(why => {
    const items = list.filter(x => x.why === why);
    // A task is shown once, in its most pressing column, but it counts in each: the board behind the link has them all.
    const count = Math.max(items.length, d?.counts[why] ?? 0);
    return {why, items, count};
  });
  const {main, rest} = splitProjects(projects, {stats: portfolio.data, favorites, lang, prioritizeAttention: true});
  const stats = new Map(portfolio.data?.map(row => [row.id, row]));

  const work = paths.section(wid, "work") + "?show=";
  const favoriteKey = "today:favorites:" + wid + ":" + account;
  const [personal, setPersonal] = useState(() => {
    try {
      return localStorage.getItem(favoriteKey) === "1";
    } catch {
      return false;
    }
  });
  const linksToProjects = paths.section(wid, "projects") + "?filter=";
  const attention = projects.filter(p => p.status !== "archived" && risk(stats.get(p.id))).length;
  const quiet = main.filter(p => idle(stats.get(p.id))).length;
  const summary = () => {
    if (!d) return "";
    const parts = [
      d.counts.overdue && t("today.summaryOverdue", {count: d.counts.overdue}),
      d.counts.blocked && t("today.summaryBlocked", {count: d.counts.blocked}),
      d.counts.review && t("today.summaryReview", {count: d.counts.review}),
    ].filter((x): x is string => !!x);
    if (!parts.length) return t("today.calm");
    return new Intl.ListFormat(locales[lang], {type: "conjunction"}).format(parts) + ".";
  };
  const weekday =
    d &&
    new Intl.DateTimeFormat(locales[lang], {weekday: "long", day: "numeric", month: "long", timeZone: "UTC"}).format(
      new Date(d.today + "T12:00:00Z"),
    );
  const blockedRow = (x: DashTask) => d?.blocked.find(b => b.id === x.id);
  const reason = (x: DashTask) => {
    const row = blockedRow(x);
    return (
      row?.reason || (row?.waiting_on?.length ? t("overview.waitingOn", {keys: row.waiting_on.join(", ")}) : undefined)
    );
  };

  return (
    <Page title={t("today.title")} after={weekday && <span className="today-date">{weekday}</span>}>
      {!loadFailed && (
        <LoadError error={errorText(dash.error)} busy={dash.isFetching} onRetry={() => void dash.refetch()} />
      )}
      {projectsLoaded && projects.length === 0 && (
        <EmptyState
          title={t("overview.noProjects")}
          action={
            workspace?.role === "viewer"
              ? undefined
              : {to: paths.section(wid, "projects"), label: t("overview.createProject")}
          }
        />
      )}
      {dash.isPending && <Skeleton lines={2} height={110} />}
      {d && projects.length > 0 && (
        <>
          <p className="today-summary">{summary()}</p>
          <div className="day-counts">
            {metrics.map(([key, label, to]) => (
              <Link key={key} to={to}>
                <strong className="num" key={d.counts[key]}>
                  {d.counts[key]}
                </strong>{" "}
                {label}
              </Link>
            ))}
          </div>
          {!!d.historical_done && (
            <Link className="day-review" to={work + "review"}>
              {d.historical_done} {t("overview.imported")} →
            </Link>
          )}
          <div className="day-work">
            {list.length > 0 && (
              <div className="today">
                {columns
                  .filter(c => c.count)
                  .map(({why, items, count}) => {
                    const Icon = icons[why];
                    return (
                      <section key={why} className={`today-column ${why}${items.length ? "" : " none"}`}>
                        <h2>
                          <Icon size={16} aria-hidden />
                          {count > 0 ? <Link to={links[why]}>{t(`today.${why}`)}</Link> : t(`today.${why}`)}
                          {count > 0 && <span className="num column-count">{count}</span>}
                        </h2>
                        {items.slice(0, SHOWN).map(({task}) => (
                          <TaskCard
                            key={task.id}
                            task={{
                              ...task,
                              blocked: why === "blocked" || !!blockedRow(task) || !!task.also?.includes("blocked"),
                              reason: reason(task),
                            }}
                            named
                            color={color(task.project_id)}
                            href={paths.task(wid, task.project_id, task.id)}
                            person={solo ? undefined : person}
                          />
                        ))}

                        {count > Math.min(items.length, SHOWN) && (
                          <Link className="today-more" to={links[why]}>
                            {t("today.more", {count: count - Math.min(items.length, SHOWN)})}
                          </Link>
                        )}
                      </section>
                    );
                  })}
              </div>
            )}
            <section className="day-side">
              <h2>{t("overview.myWork")}</h2>
              {resume.map(task => (
                <Link
                  state={{inApp: true}}
                  className="day-next"
                  key={task.id}
                  to={paths.task(wid, task.project_id, task.id)}
                >
                  <span className="meta">{task.key}</span> {task.title}
                </Link>
              ))}
              <Link className="today-more" to={paths.section(wid, "work")}>
                {t("overview.myOpenTasks")} →
              </Link>
              <div className="day-actions">
                <Link to={work + "calendar"}>{t("overview.agenda")}</Link>
                <Link to={work + "load"}>
                  {t("overview.assignWork")}
                  {d.unassigned_open ? " · " + d.unassigned_open + " " + t("common.unassigned") : ""}
                </Link>
                {portfolio.data && (
                  <>
                    <Link to={linksToProjects + "risk"}>
                      {t("project.risk")} · {attention}
                    </Link>
                    <Link to={linksToProjects + "idle"}>
                      {t("project.idle")} · {quiet}
                    </Link>
                  </>
                )}
              </div>
              {d.activity?.length > 0 && (
                <details>
                  <summary>{t("overview.activity")}</summary>
                  <ul className="activity-list">
                    {d.activity.slice(0, 3).map(event => (
                      <ActivityEntry key={event.seq} event={event} wid={wid} pid={event.project_id} compact />
                    ))}
                  </ul>
                </details>
              )}
            </section>
          </div>
        </>
      )}
      {main.length + rest.length > 0 && (
        <section className="today-projects" aria-labelledby="today-projects">
          <div className="day-heading">
            <h2 id="today-projects">{t("today.projects")}</h2>
            {favorites.size > 0 && (
              <button
                className="btn btn-ghost"
                aria-pressed={personal}
                onClick={() => {
                  setPersonal(!personal);
                  try {
                    localStorage.setItem(favoriteKey, personal ? "0" : "1");
                  } catch {
                    /* session only */
                  }
                }}
              >
                {t("overview.favoritesOnly")}
              </button>
            )}
          </div>
          {!loadFailed && !dash.error && (
            <LoadError
              error={errorText(portfolio.error)}
              busy={portfolio.isFetching}
              onRetry={() => void portfolio.refetch()}
            />
          )}
          <div className="gallery">
            {main
              .filter(p => !personal || !favorites.size || favorites.has(p.id))
              .map(p => (
                <ProjectCard key={p.id} project={p} stats={stats.get(p.id)} />
              ))}
          </div>
          {rest.length > 0 && (
            <p className="gallery-more">
              <Link to={paths.section(wid, "projects")}>{t("project.all", {count: main.length + rest.length})}</Link>
            </p>
          )}
        </section>
      )}
    </Page>
  );
}
