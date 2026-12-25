import {useEffect, useRef, useState} from "react";
import {Link} from "react-router";
import {useInfiniteQuery, useQuery} from "@tanstack/react-query";
import {Plus, CheckCheck} from "lucide-react";
import {taskStatuses, type Project, type Schemas, type Task, type TaskStatus, useMembers} from "../api/queries";
import {useAction, useApi, errorText, keys} from "../api/react";
import {paths} from "../routes";
import {ActivityEntry} from "../ActivityEntry";
import {parseQuickAdd} from "../pages/quickAdd";
import {useAccountDraft, taskScopes} from "../pages/useTask";
import {useI18n} from "../i18n";
import {Button, Dialog, Drawer, Input, LoadError, Select, Skeleton, useToast} from "../ui";
import {Favorite, useFavorites} from "./Favorite";

type Props = {wid: string; pid: string | null; projects: Project[]; close: () => void};
/** A new task from anywhere: what, in which project, in which column. `initial` is text typed in the search box. */
export function Capture({
  wid,
  pid,
  projects,
  close,
  account,
  initial = "",
}: Props & {account: string; initial?: string}) {
  const active = projects.filter(p => p.status !== "archived");
  const [selection, setProject] = useState<string | null>(null);
  const project = selection ?? active.find(p => p.id === pid)?.id ?? active[0]?.id ?? "";
  const draft = useAccountDraft(account, wid, "capture/" + project);
  const text = draft.draft?.value ?? "";
  const [status, setStatus] = useState<TaskStatus>("inbox");
  const prefilled = useRef(false);
  useEffect(() => {
    if (prefilled.current || !initial) return;
    prefilled.current = true;
    draft.set(initial);
  }, [draft, initial]);
  const {t} = useI18n();
  const api = useApi(),
    toast = useToast(),
    action = useAction();
  const members = useMembers(wid);
  const parsed = parseQuickAdd(text, members.data ?? []);
  const valid = !!parsed.title && parsed.title.length <= 300 && !parsed.problems.length;
  return (
    <Dialog title={t("palette.newTask")} onClose={close}>
      {active.length ? (
        <form
          className="stack"
          onSubmit={e => {
            e.preventDefault();
            if (action.busy || !project || !valid) return;
            void action.run(
              async () => {
                const task = await api.post<Task>("/projects/" + project + "/tasks", {
                  title: parsed.title,
                  status,
                  priority: parsed.priority ?? "normal",
                  due_date: parsed.due ?? null,
                  ...(parsed.assignee ? {assignee: parsed.assignee} : {}),
                });
                toast(t("table.added", {key: task.key}));
                draft.clear();
                close();
              },
              ...taskScopes(wid, project),
            );
          }}
        >
          <Input
            data-autofocus
            label={t("tasks.newTask")}
            placeholder={t("tasks.newTaskPlaceholder")}
            value={text}
            onChange={e => draft.set(e.target.value)}
            hint={t("table.quickHint")}
            disabled={action.busy}
            maxLength={300}
          />
          <div className="capture-where">
            <Select
              label={t("app.project")}
              value={project}
              onChange={e => setProject(e.target.value)}
              disabled={action.busy}
            >
              {active.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
            <Select
              label={t("board.moveTo")}
              value={status}
              onChange={e => setStatus(e.target.value as TaskStatus)}
              disabled={action.busy}
            >
              {taskStatuses
                .filter(s => s !== "done" && s !== "cancelled")
                .map(s => (
                  <option key={s} value={s}>
                    {t(`status.${s}`)}
                  </option>
                ))}
            </Select>
          </div>
          {parsed.problems.map(({token, reason}, i) => (
            <span key={i} role="alert">
              {t(`quick.${reason}`, {token})}
            </span>
          ))}
          {action.error && <p role="alert">{errorText(action.error)}</p>}
          <Button variant="primary" icon={Plus} type="submit" disabled={!valid} busy={action.busy}>
            {t("tasks.add")}
          </Button>
        </form>
      ) : (
        <Link to={paths.section(wid, "projects")} onClick={close}>
          {t("overview.createProject")}
        </Link>
      )}
    </Dialog>
  );
}

export function Stars({wid, projects, close}: Props) {
  const {t} = useI18n();
  const api = useApi();
  const items = useFavorites(wid);
  const ids = items.filter(v => v.kind === "task").map(v => v.id);
  const tasks = useQuery({
    queryKey: keys.workspace(wid, "stars", ids),
    enabled: !!ids.length,
    queryFn: ({signal}) =>
      api.get<Schemas["ShortcutOut"][]>(
        "/workspaces/" + wid + "/shortcuts?" + ids.map(id => "ids=" + id).join("&"),
        signal,
      ),
  });
  return (
    <Drawer title={t("shell.favorites")} onClose={close}>
      {!items.length && <p>{t("shell.favoritesEmpty")}</p>}
      <LoadError error={errorText(tasks.error)} busy={tasks.isFetching} onRetry={() => void tasks.refetch()} />
      <ul className="list">
        {items.map(v => {
          const task = tasks.data?.find(row => row.id === v.id);
          const project = projects.find(row => row.id === (v.kind === "project" ? v.id : task?.project_id));
          return (
            <li key={v.kind + v.id}>
              <Favorite wid={wid} {...v} />
              {v.kind === "task" && tasks.isPending ? (
                <Skeleton lines={1} />
              ) : project ? (
                <Link
                  state={task ? {inApp: true} : undefined}
                  onClick={close}
                  to={task ? paths.task(wid, project.id, task.id) : paths.project(wid, project.id)}
                >
                  {task ? task.key + " · " + task.title : project.name}
                </Link>
              ) : (
                <span className="meta">{t("shell.favoriteGone")}</span>
              )}
            </li>
          );
        })}
      </ul>
    </Drawer>
  );
}

export function NewsFeed({wid, close}: Props) {
  const {t} = useI18n();
  const api = useApi(),
    action = useAction();
  const key = keys.workspace(wid, "notifications");
  const news = useInfiniteQuery({
    queryKey: key,
    initialPageParam: null as number | null,
    queryFn: ({signal, pageParam}) =>
      api.get<Schemas["WorkspaceNotifications"]>(
        "/workspaces/" + wid + "/notifications" + (pageParam ? "?before=" + pageParam : ""),
        signal,
      ),
    getNextPageParam: page => page.next ?? undefined,
    staleTime: 0,
  });
  const items = news.data?.pages.flatMap(page => page.events) ?? [];
  return (
    <Drawer title={t("shell.unreadTitle")} onClose={close}>
      <LoadError error={errorText(news.error)} busy={news.isFetching} onRetry={() => void news.refetch()} />
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {news.isPending ? (
        <Skeleton lines={4} />
      ) : (
        news.isSuccess && !items.length && !news.hasNextPage && <p>{t("shell.allRead")}</p>
      )}
      <ul
        className="activity-list"
        onClick={e => {
          if ((e.target as Element).closest("a")) close();
        }}
      >
        {items.map(e => (
          <ActivityEntry key={e.seq} event={e} wid={wid} pid={e.project_id}>
            <Link className="meta" to={paths.activity(wid, e.project_id)}>
              {e.project}
            </Link>
            <Button
              icon={CheckCheck}
              disabled={action.busy}
              onClick={() =>
                void action.run(
                  () => api.post("/projects/" + e.project_id + "/notifications/read-items", {seqs: e.seqs ?? [e.seq]}),
                  key,
                  keys.project(e.project_id, "notifications"),
                  keys.project(e.project_id, "activity"),
                )
              }
            >
              {t("activity.markRead")}
            </Button>
          </ActivityEntry>
        ))}
      </ul>
      {news.hasNextPage && (
        <Button busy={news.isFetchingNextPage} onClick={() => void news.fetchNextPage()}>
          {t("activity.older")}
        </Button>
      )}
    </Drawer>
  );
}
