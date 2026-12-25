import {useState} from "react";
import {Link} from "react-router";
import {ApiError} from "../api/client";
import {useQuery} from "@tanstack/react-query";
import type {Schemas} from "../api/queries";
import {errorText, keys, useApi} from "../api/react";
import {useI18n} from "../i18n";
import {projectMark} from "../projectOrder";
import {paths} from "../routes";
import {useShell} from "../shell/Layout";
import {Button, Drawer, LoadError, Skeleton} from "../ui";
import {TaskDrawer} from "./TaskDrawer";
import {cardElement} from "./boardModel";
import {useTask} from "./useTask";
import "./taskEditing.css";

/** An open task next to the board, timeline or table it came from. */
export function TaskPane({
  pid,
  tid,
  showProject = false,
  onClose,
}: {
  pid: string;
  tid: string;
  showProject?: boolean;
  onClose: () => void;
}) {
  const {t} = useI18n();
  const [focus, setFocus] = useState(false);
  const {wid, projects, color} = useShell();
  const record = useTask(pid, tid);
  // Load both in parallel. Never insert prerequisites above an editor the user is already typing in.
  const api = useApi();
  const details = useQuery({
    queryKey: keys.task(pid, tid, "details"),
    queryFn: ({signal}) => api.get<Schemas["TaskDetails"]>(`/projects/${pid}/tasks/${tid}/details`, signal),
  });
  const loadingDetails = details.isLoading && !details.errorUpdatedAt;
  // A background refetch can fail while TanStack Query retains the old record.
  // Keep the task usable for temporary outages, but never render its cached
  // title, content or mutation controls after the server denies access.
  const unavailable = record.error instanceof ApiError && [401, 403, 404].includes(record.error.status);
  const task = unavailable ? undefined : record.data;
  const project = projects.find(p => p.id === pid);
  return (
    <Drawer
      title={
        task ? (
          <>
            <span className="meta num">{task.key}</span> {task.title}
          </>
        ) : (
          t("tasks.tabDetails")
        )
      }
      closeLabel={t("tasks.close")}
      dock={!focus}
      onClose={onClose}
    >
      <button type="button" className="task-focus link-button" aria-pressed={focus} onClick={() => setFocus(!focus)}>
        {t("tasks.focusMode")}
      </button>
      {showProject && project && (
        <Link className="pane-project" to={paths.project(wid, pid)}>
          <span className={"project-chip " + color(pid)} aria-hidden>
            {projectMark(project)}
          </span>
          {project.name}
        </Link>
      )}
      {(record.isPending || (task && loadingDetails)) && <Skeleton lines={4} />}
      {record.error instanceof ApiError && record.error.status === 404 ? (
        <p role="alert">
          {t("tasks.missing")} <Button onClick={onClose}>{t("tasks.backToList")}</Button>
        </p>
      ) : (
        <LoadError error={errorText(record.error)} busy={record.isFetching} onRetry={() => void record.refetch()} />
      )}
      {task && !loadingDetails && (
        <>
          <LoadError
            error={errorText(details.error)}
            busy={details.isFetching}
            onRetry={() => void details.refetch()}
          />
          <TaskDrawer key={tid} wid={wid} pid={pid} task={task} details={details.data} />
        </>
      )}
    </Drawer>
  );
}

/** After closing, the focus goes back to the card or row of that task. */
export function focusTask(tid: string) {
  requestAnimationFrame(() => {
    if (document.activeElement !== document.body) return;
    const link =
      cardElement(tid)?.querySelector<HTMLElement>("a") ??
      Array.from(document.querySelectorAll<HTMLElement>("a.row-link")).find(a =>
        a.getAttribute("href")?.includes("/t/" + tid),
      );
    link?.focus();
  });
}
