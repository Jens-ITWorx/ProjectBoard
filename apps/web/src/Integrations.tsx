import {useQuery, type QueryKey} from "@tanstack/react-query";
import {useState} from "react";
import {CircleAlert, CircleCheck, CircleSlash, Plus, RefreshCw, RotateCcw} from "lucide-react";
import {Link} from "react-router";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useI18n, type MessageKey} from "./i18n";
import {paths} from "./routes";
import {useShell} from "./shell/Layout";
import {Badge, Button, RelativeTime, Skeleton, type Tone} from "./ui";
import type {Schemas} from "./api/queries";

type Integration = Schemas["IntegrationOut"];
type Health = Schemas["IntegrationHealth"];

const sources = ["repopulse", "projectbrain", "servicemap", "modelforge"];
const sourceNames: Record<string, string> = {
  repopulse: "RepoPulse",
  projectbrain: "ProjectBrain",
  servicemap: "ServiceMap",
  modelforge: "ModelForge",
};
const sourceName = (s: string) => sourceNames[s] ?? s;
const stateTone = (state: string): Tone =>
  state === "processed" || state === "succeeded" || state === "success"
    ? "success"
    : state === "failed"
      ? "critical"
      : "neutral";

export function Integrations({pid}: {pid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const {wid} = useShell();
  const action = useAction();
  const base = "/projects/" + pid;
  const scope = keys.project(pid, "integrations");
  const health = useQuery({
    queryKey: [...scope, "health"],
    queryFn: ({signal}) => api.get<Health[]>(base + "/integration-health", signal),
  });
  // Known values from the API get a translated label; anything else is shown as sent.
  const label = (group: string, value: string) => {
    const key = `integrations.${group}.${value}` as MessageKey;
    const text = t(key);
    return text === key ? value : text;
  };
  const items = useQuery({
    queryKey: [...scope, "list"],
    queryFn: ({signal}) => api.get<Integration[]>(base + "/integrations", signal),
  });
  const events = useQuery({
    queryKey: [...scope, "events"],
    queryFn: ({signal}) => api.get<Schemas["IntegrationEventPage"]>(base + "/integration-events", signal),
  });
  const runs = useQuery({
    queryKey: [...scope, "runs"],
    queryFn: ({signal}) => api.get<Schemas["SyncHistory"]>(base + "/integration-sync-history", signal),
  });
  const error = errorText(action.error, items.error, events.error, runs.error, health.error);
  // Only the button that was pressed shows it is busy; the rest of the page stays usable.
  const [running, setRunning] = useState<string | null>(null);
  const run = (id: string, fn: () => Promise<unknown>, ...invalidate: QueryKey[]) => {
    setRunning(id);
    void action.run(fn, ...(invalidate.length ? invalidate : [scope])).finally(() => setRunning(null));
  };
  const runRows = runs.data?.runs ?? [],
    eventRows = events.data?.events ?? [];

  return (
    <>
      {error && <p role="alert">{error}</p>}
      <div>
        {(items.isPending || health.isPending) && <Skeleton lines={4} />}
        {items.isSuccess && (
          <ul className="list">
            {sources.map(source => {
              const i = items.data?.find(v => v.source === source);
              const h = health.data?.find(v => v.source === source);
              const lastRun = runRows.find(r => r.source === source);
              const failed = h?.counts.failed ?? 0,
                pending = h?.counts.pending ?? 0;
              return (
                <li key={source} className="integration-row">
                  <div className="actions">
                    <strong className="grow">{sourceName(source)}</strong>
                    {i?.enabled ? (
                      <Badge tone="success" icon={CircleCheck}>
                        {t("integrations.enabled")}
                      </Badge>
                    ) : (
                      <Badge icon={CircleSlash}>{t("integrations.disabled")}</Badge>
                    )}
                    {h?.state === "needs_configuration" && (
                      <Badge tone="warning" icon={CircleAlert}>
                        {t("integrations.needsConfiguration")}
                      </Badge>
                    )}
                    {failed > 0 && (
                      <Badge tone="critical" icon={CircleAlert}>
                        {t("integrations.failedCount", {count: failed})}
                      </Badge>
                    )}
                  </div>
                  {i?.enabled && (
                    <p className="meta">
                      {lastRun ? (
                        <>
                          {t("integrations.lastSync")} <RelativeTime value={lastRun.started_at} /> ·{" "}
                          {label("state", lastRun.state)}
                        </>
                      ) : (
                        t(h?.native_configured ? "integrations.neverSynced" : "integrations.waiting")
                      )}
                      {h?.last_received && (
                        <>
                          {" · "}
                          {t("integrations.lastEvent")} <RelativeTime value={h.last_received} />
                        </>
                      )}
                      {pending > 0 && <> · {t("integrations.pendingCount", {count: pending})}</>}
                    </p>
                  )}
                  <div className="actions">
                    {i?.enabled && h?.native_configured && (
                      <Button
                        icon={RefreshCw}
                        busy={running === "sync:" + source}
                        onClick={() => run("sync:" + source, () => api.post(base + "/integrations/" + i.id + "/sync"))}
                      >
                        {t("integrations.sync")}
                      </Button>
                    )}
                    <Button
                      variant={i?.enabled ? "ghost" : "secondary"}
                      busy={running === "toggle:" + source}
                      onClick={() =>
                        run("toggle:" + source, () => api.put(base + "/integrations/" + source, {enabled: !i?.enabled}))
                      }
                    >
                      {i?.enabled ? t("integrations.disable") : t("integrations.enable")}
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        <section className="section">
          <h2>{t("integrations.syncHistory")}</h2>
          {runs.isPending && <Skeleton lines={2} />}
          {runs.isSuccess && runRows.length === 0 && <p className="meta">{t("integrations.noRuns")}</p>}
          {runRows.length > 0 && (
            <ul className="list">
              {runRows.map(r => (
                <li key={r.id}>
                  <span className="grow">{sourceName(r.source)}</span>
                  <Badge tone={stateTone(r.state)}>{label("state", r.state)}</Badge>
                  <span className="meta num">{t("integrations.newEvents", {count: r.accepted})}</span>
                  <span className="meta">
                    <RelativeTime value={r.started_at} />
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="section">
          <div className="actions">
            <h2 className="grow">{t("integrations.events")}</h2>
            <Button
              variant="ghost"
              icon={RefreshCw}
              busy={events.isFetching}
              onClick={() => void Promise.all([items.refetch(), events.refetch(), runs.refetch(), health.refetch()])}
            >
              {t("common.refresh")}
            </Button>
          </div>
          {events.isPending && <Skeleton lines={3} />}
          {events.isSuccess && eventRows.length === 0 && <p className="meta">{t("integrations.noEvents")}</p>}
          {eventRows.map(e => (
            <article key={e.id} className="card">
              <p className="actions">
                <strong className="grow">{e.payload.title}</strong>
                <Badge tone={stateTone(e.state)}>{label("state", e.state)}</Badge>
              </p>
              <p className="meta">
                {sourceName(e.source)} · {label("kind", e.kind)} · {t("integrations.attempts", {count: e.attempts})} ·{" "}
                <RelativeTime value={e.received_at} />
              </p>
              {e.payload.summary && <p>{e.payload.summary}</p>}
              {e.error && (
                <p className="field-error" role="note">
                  {e.error === "Event processing failed" ? t("integrations.processingFailed") : e.error}
                </p>
              )}
              <p className="actions" style={{marginTop: 8}}>
                {e.state === "failed" && (
                  <Button
                    icon={RotateCcw}
                    busy={running === "replay:" + e.id}
                    onClick={() =>
                      run("replay:" + e.id, () => api.post(base + "/integration-events/" + e.id + "/replay"))
                    }
                  >
                    {t("integrations.replay")}
                  </Button>
                )}
                {e.state === "processed" && ["finding", "incident"].includes(e.kind) && !e.payload.accepted_task_id && (
                  // Accepting creates a task: refresh this project and workspace-wide counts too.
                  <Button
                    variant="primary"
                    icon={Plus}
                    busy={running === "accept:" + e.id}
                    onClick={() =>
                      run(
                        "accept:" + e.id,
                        () => api.post(base + "/integration-events/" + e.id + "/accept-proposal"),
                        keys.project(pid),
                        ["workspace"],
                      )
                    }
                  >
                    {t("integrations.accept")}
                  </Button>
                )}
                {e.payload.accepted_task_id && (
                  <span className="actions">
                    <Badge tone="success" icon={CircleCheck}>
                      {t("integrations.taskCreated")}
                    </Badge>
                    {e.accepted_task && (
                      <Link className="task-link" to={paths.task(wid, pid, e.accepted_task.id)}>
                        <span className="num">{e.accepted_task.key}</span> {e.accepted_task.title}
                      </Link>
                    )}
                  </span>
                )}
              </p>
            </article>
          ))}
        </section>
      </div>
    </>
  );
}
