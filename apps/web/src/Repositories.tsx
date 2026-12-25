import {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {Download, Link2, Lock, RefreshCw, Unlink} from "lucide-react";
import {Link} from "react-router";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useProjectTasks, type Schemas} from "./api/queries";
import {useI18n, type MessageKey} from "./i18n";
import {IssueSync} from "./IssueSync";
import {paths} from "./routes";
import {Badge, Button, EmptyState, Input, Select, Skeleton, useToast, type Tone} from "./ui";

type Repo = Schemas["RepositoryOut"];
type RepoActivity = Schemas["RepositoryActivityOut"];

const stateTone = (state: string): Tone =>
  state === "open"
    ? "info"
    : state === "merged" || state === "success" || state === "published"
      ? "success"
      : state === "failure"
        ? "critical"
        : "neutral";

/** Everyone sees what is linked; importing and linking let agents read the code, so only owners and admins do that. */
export function Repositories({wid, pid, canManage}: {wid: string; pid: string; canManage: boolean}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const toast = useToast();
  const [search, setSearch] = useState(""),
    [provider, setProvider] = useState("gitea");
  // Import runs page by page; show how far it got while it runs.
  const [progress, setProgress] = useState<{page: number; processed: number} | null>(null);
  const base = "/workspaces/" + wid + "/repositories",
    project = "/projects/" + pid + "/repositories";
  const rows = useQuery({
    queryKey: keys.workspace(wid, "repositories"),
    queryFn: ({signal}) => api.pages<Repo>(base, signal),
  });
  const linked = useQuery({
    queryKey: keys.project(pid, "repositories"),
    queryFn: ({signal}) => api.get<Repo[]>(project, signal),
  });
  const activity = useQuery({
    queryKey: keys.project(pid, "repository-activity"),
    queryFn: ({signal}) => api.pages<RepoActivity>("/projects/" + pid + "/repository-activity", signal),
  });
  const tasks = useProjectTasks(pid);
  const taskById = new Map((tasks.data ?? []).map(task => [task.id, task]));
  const linkedIds = new Set((linked.data ?? []).map(x => x.id));
  const repoName = new Map((rows.data ?? []).map(r => [r.id, r.full_name]));
  const busy = action.busy;
  const error = errorText(action.error, rows.error, linked.error, activity.error);
  const q = search.trim().toLowerCase();
  const matches = (r: Repo) => !q || r.full_name.toLowerCase().includes(q);
  const linkedRows = (rows.data ?? []).filter(r => linkedIds.has(r.id)).sort(byName);
  const otherRows = (rows.data ?? []).filter(r => !linkedIds.has(r.id) && matches(r)).sort(byName);
  const label = (group: string, value: string) => {
    const key = `repositories.${group}.${value}` as MessageKey;
    const text = t(key);
    return text === key ? value : text;
  };

  async function importAll() {
    let page: number | null = 1,
      processed = 0;
    setProgress({page: 1, processed: 0});
    try {
      while (page !== null) {
        const result: Schemas["RepositorySync"] = await api.post(base + "/sync?kind=" + provider + "&page=" + page);
        processed += result.processed;
        page = result.next_page;
        if (page !== null) setProgress({page, processed});
      }
    } finally {
      setProgress(null);
    }
  }

  const row = (r: Repo) => {
    const on = linkedIds.has(r.id);
    return (
      <li key={r.id}>
        <span className="grow">
          {r.full_name} <span className="meta">· {r.default_branch}</span>
        </span>
        {r.private && <Badge icon={Lock}>{t("repositories.private")}</Badge>}
        {canManage && (
          <Button
            disabled={busy}
            variant={on ? "ghost" : "secondary"}
            icon={on ? Unlink : Link2}
            onClick={() => {
              const scopes = [
                keys.project(pid, "repositories"),
                keys.project(pid, "repository-activity"),
                keys.project(pid, "issue-sync"),
              ];
              void action
                .run(() => (on ? api.del(project + "/" + r.id) : api.put(project + "/" + r.id)), ...scopes)
                .then(
                  ok =>
                    ok &&
                    on &&
                    // Unlinking keeps the repository and its history; linking it again restores the link.
                    toast(t("repositories.unlinked", {name: r.full_name}), {
                      action: {
                        label: t("common.undo"),
                        run: () =>
                          void action
                            .run(() => api.put(project + "/" + r.id), ...scopes)
                            .then(back => back && toast(t("common.undone"))),
                      },
                    }),
                );
            }}
          >
            {on ? t("repositories.unlink") : t("repositories.link")}
          </Button>
        )}
      </li>
    );
  };

  return (
    <>
      {error && <p role="alert">{error}</p>}
      <section className="section" aria-labelledby="repos-linked">
        <h2 id="repos-linked">
          {t("repositories.linked")} {linked.data && <span className="meta num">({linkedRows.length})</span>}
        </h2>
        {!canManage && <p className="meta">{t("repositories.managersOnly")}</p>}
        {linked.isPending && <Skeleton lines={2} />}
        {linked.isSuccess && linkedRows.length === 0 && <p className="muted">{t("repositories.noneLinked")}</p>}
        {linkedRows.length > 0 && <ul className="list">{linkedRows.map(row)}</ul>}
      </section>
      {linked.data && <IssueSync wid={wid} pid={pid} linked={linked.data} canManage={canManage} />}
      <section className="section" aria-labelledby="repos-available">
        <h2 id="repos-available">{t("repositories.available")}</h2>
        <div className="form-row">
          {canManage && (
            <>
              <Select label={t("repositories.provider")} value={provider} onChange={e => setProvider(e.target.value)}>
                <option value="gitea">Gitea</option>
                <option value="github">GitHub</option>
              </Select>
              <Button
                variant="primary"
                icon={Download}
                busy={busy}
                onClick={() => void action.run(importAll, keys.workspace(wid, "repositories"))}
              >
                {t("repositories.import")}
              </Button>
            </>
          )}
          <Input
            className="grow"
            type="search"
            label={t("repositories.search")}
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>
        {progress && (
          <p role="status" className="meta">
            {t("repositories.importing", {page: progress.page, count: progress.processed})}
          </p>
        )}
        {rows.isPending && <Skeleton lines={3} />}
        {rows.isSuccess && rows.data.length === 0 && <EmptyState title={t("repositories.empty")} />}
        {rows.isSuccess && rows.data.length > 0 && otherRows.length === 0 && (
          <p className="muted">{q ? t("repositories.noMatch") : t("repositories.allLinked")}</p>
        )}
        {otherRows.length > 0 && <ul className="list">{otherRows.map(row)}</ul>}
      </section>
      <section className="section">
        <div className="actions">
          <h2 className="grow">{t("repositories.activity")}</h2>
          <Button variant="ghost" icon={RefreshCw} busy={activity.isFetching} onClick={() => void activity.refetch()}>
            {t("repositories.refreshActivity")}
          </Button>
        </div>
        {activity.isPending && <Skeleton lines={3} />}
        {activity.isSuccess && activity.data.length === 0 && <p className="muted">{t("repositories.noActivity")}</p>}
        {!!activity.data?.length && (
          <ul className="dash-list">
            {activity.data.map(a => (
              <li key={a.repository_id + a.kind + a.external_id}>
                <div className="dash-row">
                  <Badge>{label("kind", a.kind)}</Badge>
                  <span className="grow">{a.title.split("\n", 1)[0]}</span>
                  {a.state && <Badge tone={stateTone(a.state)}>{label("state", a.state)}</Badge>}
                </div>
                <div className="dash-row meta">
                  <span>{repoName.get(a.repository_id) ?? ""}</span>
                  {a.task_ids.map(id => {
                    const task = taskById.get(id);
                    return task ? (
                      <Link key={id} to={paths.task(wid, pid, id)}>
                        <span className="num">{task.key}</span> {task.title}
                      </Link>
                    ) : null;
                  })}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function byName(a: Repo, b: Repo) {
  return a.full_name.localeCompare(b.full_name);
}
