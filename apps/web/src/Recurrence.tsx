import {useQuery} from "@tanstack/react-query";
import {Link} from "react-router";
import {keys, useApi, useAction, errorText} from "./api/react";
import type {Schemas, Task} from "./api/queries";
import {useI18n} from "./i18n";
import {useShell} from "./shell/Layout";
import {paths} from "./routes";
import {Select, LoadError, useToast} from "./ui";

type Rule = Schemas["State"];
export function Recurrence({wid, pid, task}: {wid: string; pid: string; task: Task}) {
  const {t} = useI18n();
  const {workspace, projects} = useShell();
  const api = useApi(),
    action = useAction(),
    toast = useToast();
  const url = "/projects/" + pid + "/tasks/" + task.id + "/repeat";
  const key = keys.task(pid, task.id, "repeat");
  const rule = useQuery({queryKey: key, queryFn: ({signal}) => api.get<Rule>(url, signal)});
  if (rule.isError)
    return <LoadError error={errorText(rule.error)} busy={rule.isFetching} onRetry={() => void rule.refetch()} />;
  if (!rule.data) return null;
  if (rule.data.successor) return <Link to={paths.task(wid, pid, rule.data.successor)}>{t("recurring.openNext")}</Link>;
  const readOnly =
    !workspace ||
    workspace.role === "viewer" ||
    projects.find(p => p.id === pid)?.status === "archived" ||
    ["done", "cancelled"].includes(task.status);
  if (readOnly && !rule.data.frequency) return null;
  return (
    <div>
      <Select
        label={t("recurring.onCompletion")}
        value={rule.data.frequency ?? ""}
        disabled={readOnly || action.busy}
        onChange={e => {
          const frequency = e.target.value || null;
          void action
            .run(() => api.put(url, {frequency}), key)
            .then(ok => {
              if (ok) toast(t("recurring.ruleSaved"));
            });
        }}
      >
        <option value="">{t("recurring.never")}</option>
        <option value="daily">{t("recurring.daily")}</option>
        <option value="weekly">{t("recurring.weekly")}</option>
        <option value="monthly">{t("recurring.monthly")}</option>
      </Select>
      {rule.data.frequency && <p className="meta">{t("recurring.ruleHint")}</p>}
      {action.error && <p role="alert">{errorText(action.error)}</p>}
    </div>
  );
}
