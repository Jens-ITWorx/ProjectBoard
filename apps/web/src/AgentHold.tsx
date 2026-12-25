import {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {Bot} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import type {Schemas, Task} from "./api/queries";
import {useI18n} from "./i18n";
import {taskScopes} from "./pages/useTask";
import {isManager} from "./routes";
import {useShell} from "./shell/Layout";
import {ConfirmButton, RelativeTime, useToast} from "./ui";

export type AgentEvent = Schemas["AgentEventOut"];

/** What agents did in a project, newest first. */
export function useAgentEvents(pid: string, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: keys.project(pid, "agent-events"),
    enabled,
    queryFn: ({signal}) => api.get<AgentEvent[]>("/projects/" + pid + "/agent-events", signal),
  });
}

/** The longest an agent can hold a task without another sign of life (the server's limit for one claim). */
const LONGEST_CLAIM = 30 * 60_000;

/**
 * While an agent holds a task nobody else can change it, so an owner or admin can take it back. The API does not say
 * who holds a task; the agent's last action on it does: a claim or heartbeat that has not been handed off since.
 * Releasing a task that is free already changes nothing.
 */
export function AgentHold({wid, pid, task}: {wid: string; pid: string; task: Task}) {
  const api = useApi();
  const {t} = useI18n();
  const {workspace} = useShell();
  const toast = useToast();
  const action = useAction();
  const [released, setReleased] = useState("");
  const events = useAgentEvents(pid, isManager(workspace?.role) && !["done", "cancelled"].includes(task.status));
  const last = events.data?.find(e => e.task?.id === task.id);
  const held =
    !!last &&
    last.id !== released &&
    (last.action === "claim" || last.action === "heartbeat") &&
    Date.parse(last.created_at) > events.dataUpdatedAt - LONGEST_CLAIM;
  if (!held) return null;
  const name = last.agent.name;
  return (
    <div className="banner tone-info" role="note">
      <Bot size={20} aria-hidden />
      <p className="grow">
        {t("tasks.heldBy", {name})} <RelativeTime value={last.created_at} />
      </p>
      <ConfirmButton
        title={t("tasks.releaseTitle")}
        message={t("tasks.releaseMessage", {name})}
        confirmLabel={t("tasks.release")}
        busy={action.busy}
        error={errorText(action.error)}
        onConfirm={async () => {
          const ok = await action.run(
            () => api.del(`/projects/${pid}/tasks/${task.id}/lease`),
            ...taskScopes(wid, pid),
          );
          if (ok) {
            setReleased(last.id);
            toast(t("tasks.released", {key: task.key}));
          }
          return ok;
        }}
      >
        {t("tasks.release")}
      </ConfirmButton>
    </div>
  );
}
