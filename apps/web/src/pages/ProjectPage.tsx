import {lazy, Suspense, useEffect} from "react";
import {Link, Outlet, useLocation, useNavigate, useParams, useSearchParams} from "react-router";
import {CalendarRange, Columns3, History, Settings2, Table2, type LucideIcon} from "lucide-react";
import {ActivityPanel} from "../ActivityPanel";
import {useMembers, usePortfolio} from "../api/queries";
import {useI18n} from "../i18n";
import {paths, projectViews, type ProjectView} from "../routes";
import {Favorite} from "../shell/Favorite";
import {useShell, type Shell} from "../shell/Layout";
import {EmptyState, Page} from "../shell/Page";
import {Button, Drawer, LinkButton, Skeleton} from "../ui";
import {Board} from "./Board";
import {ProjectStatus} from "./ProjectCard";
import {QuickAdd} from "./QuickAddForm";
import {focusTask, TaskPane} from "./TaskPane";
import {TaskTable} from "./TaskTable";

const Timeline = lazy(async () => ({default: (await import("./Timeline")).Timeline}));

/** Wraps /w/:wid/p/:pid/*: shows a clear message for an unknown project and passes the shell on. */
export function ProjectGuard() {
  const shell = useShell();
  const {t} = useI18n();
  const {pid = ""} = useParams();
  const project = shell.projects.find(p => p.id === pid);
  if (!shell.projectsLoaded) return <Skeleton lines={4} />;
  if (!project) {
    return (
      <EmptyState
        title={t("projects.notFound")}
        action={{to: paths.section(shell.wid, "projects"), label: t("projects.goToProjects")}}
      >
        {t("projects.notFoundHint")}
      </EmptyState>
    );
  }
  return <Outlet context={{...shell, pid} satisfies Shell} />;
}

const icons: Record<ProjectView, LucideIcon> = {board: Columns3, plan: CalendarRange, table: Table2};

/** One project (PB-1701): its board, the same tasks in time, or as a table. A task opens next to all three. */
export function ProjectPage() {
  const {t, number, date} = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(() => {
    const y = location.state?.restoreY;
    if (!Number.isFinite(y)) return;
    const restore = () => window.scrollTo({top: y, behavior: "instant"});
    restore();
    if (!y || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      restore();
      if (window.scrollY >= y) observer.disconnect();
    });
    observer.observe(document.body);
    const stop = () => observer.disconnect();
    const timer = setTimeout(stop, 1500);
    window.addEventListener("pointerdown", stop, {once: true});
    window.addEventListener("wheel", stop, {once: true});
    return () => {
      stop();
      clearTimeout(timer);
      window.removeEventListener("pointerdown", stop);
      window.removeEventListener("wheel", stop);
    };
  }, [location.key, location.state?.restoreY]);
  const [params] = useSearchParams();
  const {wid, projects, workspace, color} = useShell();
  const {pid = "", tid = ""} = useParams();
  const members = useMembers(wid);
  const portfolio = usePortfolio(wid);
  const project = projects.find(p => p.id === pid);
  if (!project) return null;

  const view = projectViews.find(v => v === params.get("view")) ?? "board";
  const panel = params.get("panel") === "activity";
  const writable = !!workspace && workspace.role !== "viewer" && project.status !== "archived";
  const stats = portfolio.data?.find(p => p.id === pid);
  const state = location.state as {fromTable?: boolean; inApp?: boolean} | null;

  /** The same page with one search parameter changed. */
  const withParam = (name: string, value: string) => {
    const next = new URLSearchParams(location.search);
    if (value) next.set(name, value);
    else next.delete(name);
    const query = next.toString();
    return query ? "?" + query : "";
  };
  const closeTask = () => {
    if (state?.fromTable || state?.inApp) navigate(-1);
    else navigate(paths.project(wid, pid) + location.search, {replace: true});
    focusTask(tid);
  };
  const closePanel = () => {
    if (state?.inApp) navigate(-1);
    else navigate(location.pathname + withParam("panel", ""), {replace: true});
  };

  return (
    <Page
      title={project.name}
      before={
        <span className={"project-chip large " + color(pid)} aria-hidden>
          {project.key}
        </span>
      }
      after={
        <>
          <Favorite kind="project" wid={wid} id={pid} />
          {/* "Actief" is the normal state; only another one is worth a label. */}
          {project.status !== "active" && <ProjectStatus status={project.status} />}
        </>
      }
      actions={
        <>
          <nav className="segments" aria-label={t("project.view")}>
            {projectViews.map(v => {
              const Icon = icons[v];
              // Filters belong to one view; switching starts clean.
              return (
                <Link key={v} to={paths.project(wid, pid, v)} aria-current={v === view ? "page" : undefined}>
                  <Icon size={15} aria-hidden /> {t(`project.${v}`)}
                </Link>
              );
            })}
          </nav>
          <Button
            variant="ghost"
            icon={History}
            aria-label={t("project.activity")}
            title={t("project.activity")}
            onClick={() => navigate(location.pathname + withParam("panel", "activity"), {state: {inApp: true}})}
          />
          <LinkButton
            variant="ghost"
            className="btn-icon"
            to={paths.projectSettings(wid, pid)}
            onClick={e => {
              if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
              e.preventDefault();
              navigate(paths.projectSettings(wid, pid), {
                state: {returnSearch: location.search, scroll: window.scrollY},
              });
            }}
            aria-label={t("project.settings")}
            title={t("project.settings")}
          >
            <Settings2 size={16} aria-hidden />
          </LinkButton>
        </>
      }
    >
      {(!!stats?.total || project.description) && (
        <div className="project-line">
          {!!stats?.total && (
            <span className="project-progress">
              <progress value={stats.done} max={stats.total} aria-hidden />
              <span className="num">
                {t("project.progress", {done: number(stats.done), total: number(stats.total)})}
              </span>
            </span>
          )}
          {stats?.milestone && (
            <Link to={paths.project(wid, pid, "plan")}>
              {stats.milestone.name}
              {stats.milestone.due_date && ", " + date(stats.milestone.due_date)}
            </Link>
          )}
          {project.description && (
            <span className="project-description" title={project.description}>
              {project.description}
            </span>
          )}
        </div>
      )}
      {view === "board" && <Board key={pid} pid={pid} open={tid} />}
      {view === "plan" && (
        <Suspense fallback={<Skeleton lines={1} height={260} />}>
          <Timeline key={pid} pid={pid} />
        </Suspense>
      )}
      {view === "table" && (
        <>
          {writable && <QuickAdd pid={pid} />}
          <TaskTable key={pid} writable={writable} wid={wid} pid={pid} tid={tid} members={members.data ?? []} />
        </>
      )}
      {tid && <TaskPane key={tid} pid={pid} tid={tid} onClose={closeTask} />}
      {panel && !tid && (
        <Drawer title={t("project.activity")} dock onClose={closePanel}>
          <ActivityPanel wid={wid} pid={pid} />
        </Drawer>
      )}
    </Page>
  );
}
