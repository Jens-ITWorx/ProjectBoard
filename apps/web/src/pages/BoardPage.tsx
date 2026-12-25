import {useEffect} from "react";
import {useLocation, useNavigate, useSearchParams} from "react-router";
import {useI18n} from "../i18n";
import {paths} from "../routes";
import {useShell} from "../shell/Layout";
import {EmptyState, Page} from "../shell/Page";
import {Skeleton} from "../ui";
import {Board, closedShown, useCards} from "./Board";
import {focusTask, TaskPane} from "./TaskPane";

/** Every project on one board (PB-1701); ?task= opens a task next to it. */
export function BoardPage() {
  const {t} = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const {wid, workspace, projects, projectsLoaded} = useShell();
  const project = projects.find(p => p.id === params.get("project"))?.id ?? "";
  const tid = params.get("task") ?? "";
  // An open drawer still resolves its task even after it falls out of the selected Focus list.
  const closed = closedShown(params);
  const cards = useCards(project, !tid && params.get("mode") === "focus", {closed});
  const open = cards.data?.find(x => x.id === tid);
  const settled = cards.isSuccess && !cards.isPlaceholderData;
  // A finished task opened by its link: load finished work, which shows it on the board as well.
  const hidden = !!tid && settled && !open && !closed;
  useEffect(() => {
    if (!hidden) return;
    const next = new URLSearchParams(window.location.search);
    next.set("closed", "1");
    setParams(next, {replace: true, state: window.history.state?.usr});
  }, [hidden, setParams]);
  const close = () => {
    if ((location.state as {inApp?: boolean} | null)?.inApp) navigate(-1);
    else {
      const next = new URLSearchParams(params);
      next.delete("task");
      setParams(next, {replace: true});
    }
    focusTask(tid);
  };
  return (
    <Page title={t("shell.board")}>
      {!projectsLoaded ? (
        <Skeleton lines={4} />
      ) : !projects.some(p => p.status !== "archived") ? (
        <EmptyState
          title={t("overview.noProjects")}
          action={
            workspace?.role === "viewer"
              ? undefined
              : {to: paths.section(wid, "projects"), label: t("overview.createProject")}
          }
        />
      ) : (
        <Board pid={null} open={tid} />
      )}
      {tid && settled && closed && !open && (
        <p role="alert" className="move-error">
          {t("tasks.missing")}
        </p>
      )}
      {open && <TaskPane key={tid} pid={open.project_id} tid={tid} showProject onClose={close} />}
    </Page>
  );
}
