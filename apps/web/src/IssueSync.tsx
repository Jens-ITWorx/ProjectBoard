import {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {RefreshCw, Unplug} from "lucide-react";
import {Link} from "react-router";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useProjectTasks, type Schemas} from "./api/queries";
import {useI18n, type MessageKey} from "./i18n";
import {paths} from "./routes";
import {Badge, Button, ConfirmButton, LoadError, RelativeTime, Select, Skeleton} from "./ui";

type Repo = Pick<Schemas["RepositoryOut"], "id" | "full_name" | "provider">;
type Status = Schemas["IssueSyncOff"] | Schemas["IssueSyncOn"];
type Props = {wid: string; pid: string; linked: Repo[]; canManage: boolean};

/** Two-way sync between this project's tasks and the issues of one linked Gitea repository. */
export function IssueSync({wid, pid, linked, canManage}: Props) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const [choice, setChoice] = useState("");
  const url = `/projects/${pid}/issue-sync`;
  const scope = keys.project(pid, "issue-sync");
  const status = useQuery({queryKey: scope, queryFn: ({signal}) => api.get<Status>(url, signal)});
  const tasks = useProjectTasks(pid);
  const gitea = linked.filter(r => r.provider === "gitea");
  const selected = gitea.some(r => r.id === choice) ? choice : (gitea[0]?.id ?? "");
  const data = status.data;
  const linkLabel = (state: string, count: number) => {
    const key = `issueSync.link.${state}` as MessageKey;
    const text = t(key, {count});
    return text === key ? `${count} ${state}` : text;
  };
  return (
    <section className="section" aria-labelledby="issue-sync">
      <div className="actions">
        <h2 id="issue-sync" className="grow">
          {t("issueSync.title")}
        </h2>
        {data?.enabled && (
          <Button variant="ghost" icon={RefreshCw} busy={status.isFetching} onClick={() => void status.refetch()}>
            {t("common.refresh")}
          </Button>
        )}
      </div>
      <LoadError error={errorText(status.error)} busy={status.isFetching} onRetry={() => void status.refetch()} />
      {errorText(action.error) && <p role="alert">{errorText(action.error)}</p>}
      {status.isPending && <Skeleton lines={1} />}
      {data?.enabled && (
        <>
          <div className="actions">
            <span className="grow">
              {t("issueSync.active", {repository: data.repository ?? ""})}{" "}
              <span className="meta">
                ·{" "}
                {data.synced_at ? (
                  <>
                    {t("issueSync.last")} <RelativeTime value={data.synced_at} />
                  </>
                ) : (
                  t("issueSync.firstPass")
                )}
              </span>
            </span>
            {Object.entries(data.links ?? {}).map(([state, count]) => (
              <Badge key={state} tone={state === "error" ? "critical" : "neutral"}>
                {linkLabel(state, count)}
              </Badge>
            ))}
            {canManage && (
              <ConfirmButton
                variant="ghost"
                icon={Unplug}
                title={t("issueSync.stopTitle")}
                message={t("issueSync.stopText")}
                confirmLabel={t("issueSync.stop")}
                busy={action.busy}
                error={errorText(action.error)}
                onConfirm={() => action.run(() => api.del(url), scope)}
              >
                {t("issueSync.stop")}
              </ConfirmButton>
            )}
          </div>
          {data.last_error && <p className="field-error">{data.last_error}</p>}
          {!!data.errors?.length && (
            <ul className="list">
              {data.errors.map(e => {
                const task = tasks.data?.find(x => x.key === e.key);
                return (
                  <li key={e.key}>
                    {task ? (
                      <Link to={paths.task(wid, pid, task.id)}>
                        <span className="num">{e.key}</span> {task.title}
                      </Link>
                    ) : (
                      <span className="num">{e.key}</span>
                    )}
                    <span className="grow field-error">{e.error}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
      {data && !data.enabled && gitea.length === 0 && <p className="muted">{t("issueSync.needsRepository")}</p>}
      {data && !data.enabled && gitea.length > 0 && !canManage && <p className="muted">{t("issueSync.off")}</p>}
      {data && !data.enabled && gitea.length > 0 && canManage && (
        <form
          className="form-row"
          onSubmit={e => {
            e.preventDefault();
            void action.run(() => api.put(url, {repository_id: selected}), scope);
          }}
        >
          <Select
            className="grow"
            label={t("issueSync.repository")}
            hint={t("issueSync.hint")}
            value={selected}
            onChange={e => setChoice(e.target.value)}
          >
            {gitea.map(r => (
              <option key={r.id} value={r.id}>
                {r.full_name}
              </option>
            ))}
          </Select>
          <Button type="submit" icon={RefreshCw} busy={action.busy}>
            {t("issueSync.start")}
          </Button>
        </form>
      )}
    </section>
  );
}
