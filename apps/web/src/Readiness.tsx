import {useQuery} from "@tanstack/react-query";
import {useState} from "react";
import {Link} from "react-router";
import {paths} from "./routes";
import {CircleCheck, CircleDashed, CircleDot, RefreshCw} from "lucide-react";
import {errorText, keys, useApi} from "./api/react";
import {useI18n} from "./i18n";
import {Badge, Button, LoadError, Skeleton} from "./ui";
import type {Schemas} from "./api/queries";

type ReleaseTask = Schemas["ReadinessTask"];
/** The tasks are always there, because this page asks for the details. */
type Summary = Schemas["ReleaseReadiness"] & {tasks: ReleaseTask[]};
type Area = "done" | "criteria" | "blocked";

export function useReadiness(pid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.project(pid, "readiness"),
    queryFn: ({signal}) => api.get<Summary>("/projects/" + pid + "/release-readiness?details=true", signal),
  });
}

export function Readiness({wid, pid}: {wid: string; pid: string}) {
  const {t, number} = useI18n();
  const readiness = useReadiness(pid);
  const [area, select] = useState<Area | null>(null);
  // A cached result is not current evidence. While it is being checked again the figures stay in place, so the page
  // does not jump at every return to this window, but without a verdict; after a failed read they go.
  const data = readiness.isSuccess ? readiness.data : undefined;
  const checking = readiness.fetchStatus !== "idle";
  const error = errorText(readiness.error);
  const metric = (key: Area, label: string, value: string) => (
    <button
      className="metric report-metric"
      aria-expanded={area === key}
      type="button"
      onClick={() => select(area === key ? null : key)}
    >
      <span>
        {label} <span aria-hidden>{area === key ? "−" : "+"}</span>
      </span>
      <strong>{value}</strong>
    </button>
  );
  const selected =
    data?.tasks.filter(task =>
      area === "done"
        ? task.status === "done"
        : area === "blocked"
          ? task.blocked
          : data.required
            ? task.required > 0
            : true,
    ) ?? [];
  const next =
    data?.tasks.find(task => task.missing) ??
    data?.tasks.find(task => task.blocked) ??
    data?.tasks.find(task => task.status !== "done");
  function taskLink(task: ReleaseTask, criteria = false) {
    const pending = task.approved < task.required;
    const target = criteria || pending ? paths.verifyTask(wid, pid, task.id) : paths.task(wid, pid, task.id);
    const hint = t(
      task.missing
        ? "verification.hintMissing"
        : pending
          ? "verification.hintCheck"
          : task.dependency
            ? "overview.blocked"
            : criteria && !task.required
              ? "verification.hintSetCriteria"
              : task.status === "done"
                ? "overview.done"
                : "verification.hintFinish",
    );
    return (
      <Link key={task.id} className="report-task row-link" to={target}>
        <span>
          {task.key} · {task.title}
        </span>
        <span className="meta">{hint}</span>
      </Link>
    );
  }

  return (
    <section className="section" aria-busy={checking}>
      <div className="actions">
        <h2>{t("verification.readiness")}</h2>
        {data &&
          data.total > 0 &&
          (checking ? (
            <Badge icon={CircleDashed}>{t("verification.checking")}</Badge>
          ) : data.ready ? (
            <Badge tone="success" icon={CircleCheck}>
              {t("verification.ready")}
            </Badge>
          ) : (
            <Badge tone="warning" icon={CircleDot}>
              {t("verification.notReady")}
            </Badge>
          ))}
        <span className="spacer" />
        <Button variant="ghost" icon={RefreshCw} busy={readiness.isFetching} onClick={() => void readiness.refetch()}>
          {t("common.refresh")}
        </Button>
      </div>
      <LoadError error={error} busy={readiness.isFetching} onRetry={() => void readiness.refetch()} />
      {readiness.isPending && <Skeleton lines={1} height={90} />}
      {/* Without tasks there is nothing to release yet: say that instead of three zeroes and "not ready". */}
      {data && data.total === 0 && <p className="meta">{t("verification.noTasks")}</p>}
      {data && data.total > 0 && (
        <>
          <div className="metrics">
            {metric("done", t("overview.done"), `${number(data.done)}/${number(data.total)}`)}
            {metric(
              "criteria",
              t("verification.requiredMet"),
              data.required ? `${number(data.approved)}/${number(data.required)}` : t("verification.noneSet"),
            )}
            {metric("blocked", t("verification.metricHolding"), number(data.blocked))}
          </div>
          {area ? (
            <div className="report-breakdown">
              {selected.length ? (
                selected.map(task => taskLink(task, area === "criteria"))
              ) : (
                <span className="meta">{t("verification.emptySelection")}</span>
              )}
            </div>
          ) : (
            next && (
              <div className="report-next">
                <strong>{t("verification.nextStep")}</strong>
                {taskLink(next)}
              </div>
            )
          )}
        </>
      )}
    </section>
  );
}
