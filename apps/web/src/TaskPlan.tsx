import {useId, useState} from "react";
import {taskScopes, useCanEdit} from "./pages/useTask";
import {useQuery} from "@tanstack/react-query";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useMembers, usePeople, type Schemas} from "./api/queries";
import {useI18n} from "./i18n";
import {Button, Checkbox, Input, Select, useToast} from "./ui";

type Plan = Schemas["PlanOut"];

type Routing = Schemas["LabelState"];

export function TaskPlan({wid, pid, tid}: {wid: string; pid: string; tid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  const canEdit = useCanEdit(pid);
  const path = "/projects/" + pid + "/tasks/" + tid + "/plan";
  const saved = useQuery({queryKey: keys.task(pid, tid, "plan"), queryFn: ({signal}) => api.get<Plan>(path, signal)});
  const routingId = useId();
  const routingAction = useAction();
  const routingPath = "/projects/" + pid + "/tasks/" + tid + "/hermes-auto";
  const routing = useQuery({
    queryKey: keys.task(pid, tid, "hermes-auto"),
    queryFn: ({signal}) => api.get<Routing>(routingPath, signal),
  });
  const members = useMembers(wid);
  const person = usePeople(wid);
  const milestones = useQuery({
    queryKey: keys.project(pid, "roadmap"),
    queryFn: ({signal}) => api.get<Schemas["RoadmapMilestone"][]>("/projects/" + pid + "/roadmap", signal),
  });
  // PB-1412: each field saves when it changes, like the rest of the drawer, with Undo in the toast. The date saves
  // when you leave the field, so typing a date does not store every half-typed value.
  const [date, setDate] = useState<string | null>(null);
  const plan = saved.data;
  const rule = routing.data;
  const assignmentChanged = plan && rule && plan.assignee !== rule.assignee;
  const assignedToHermes = rule?.assigned_to_hermes && rule.assignee === plan?.assignee;
  const routingHint = plan?.assignee
    ? assignedToHermes
      ? t("plan.hermesAssigned")
      : t("plan.hermesOther", {name: person(plan.assignee)})
    : rule?.hermes_mode === "all"
      ? t("plan.hermesAll")
      : t(rule?.enabled ? "plan.hermesAvailable" : "plan.hermesOff");
  const changeRouting = async (enabled: boolean) => {
    if (assignmentChanged || !canEdit || !rule?.can_edit || action.busy || routingAction.busy) return;
    // The label is independent of the assignment. Never send a plan or claim here.
    const ok = await routingAction.run(() => api.put(routingPath, {enabled}), ...taskScopes(wid, pid));
    if (ok) toast(t(enabled ? "plan.hermesEnabled" : "plan.hermesDisabled"));
    else await routing.refetch();
  };
  const error = errorText(action.error, saved.error, members.error, milestones.error);
  const save = (change: Partial<Plan>, message: string) => {
    if (!plan) return;
    const previous = plan;
    void action
      .run(() => api.put(path, {...plan, ...change, expected: previous}), ...taskScopes(wid, pid))
      .then(ok => {
        if (!ok) {
          void saved.refetch();
          return;
        }
        if ("due_date" in change) setDate(null);
        if (ok)
          toast(message, {
            action: {
              label: t("common.undo"),
              run: () =>
                void action
                  .run(() => api.put(path, {...previous, expected: {...previous, ...change}}), ...taskScopes(wid, pid))
                  .then(back => (back ? toast(t("common.undone")) : void saved.refetch())),
            },
          });
      });
  };
  const saveDate = () => {
    if (date === null || !plan) return;
    const next = date || null;
    if (next !== plan.due_date) save({due_date: next}, t("plan.deadlineSaved"));
    else setDate(null);
  };

  return (
    <section className="section">
      <h3>{t("plan.title")}</h3>
      {error && <p role="alert">{error}</p>}
      {plan && (
        <div className="form-row">
          <Select
            label={t("plan.assignee")}
            value={plan.assignee || ""}
            disabled={!canEdit || action.busy || routingAction.busy}
            onChange={e => {
              const assignee = e.target.value || null;
              save({assignee}, assignee ? t("plan.assignedTo", {name: person(assignee)}) : t("plan.unassigned"));
            }}
          >
            <option value="">{t("common.unassigned")}</option>
            {plan.assignee && !members.data?.some(m => m.subject === plan.assignee) && (
              <option value={plan.assignee} disabled>
                {assignedToHermes ? "Hermes" : person(plan.assignee)}
              </option>
            )}
            {(members.data ?? []).map(m => (
              <option key={m.subject} value={m.subject}>
                {person(m.subject)}
              </option>
            ))}
          </Select>
          <Input
            label={t("plan.deadline")}
            type="date"
            disabled={!canEdit || action.busy}
            value={date ?? plan.due_date ?? ""}
            onChange={e => setDate(e.target.value)}
            onBlur={saveDate}
            onKeyDown={e => e.key === "Enter" && e.currentTarget.blur()}
          />
          <Select
            label={t("plan.milestone")}
            value={plan.milestone_id || ""}
            disabled={!canEdit || action.busy}
            onChange={e => save({milestone_id: e.target.value || null}, t("plan.saved"))}
          >
            <option value="">{t("common.none")}</option>
            {(milestones.data ?? []).map(m => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </Select>
        </div>
      )}
      {/* No Hermes worker may claim in this project: nothing to route. */}
      {plan && rule?.hermes_mode !== null && (
        <div className="task-routing" aria-busy={routingAction.busy || routing.isFetching}>
          {routing.isError || assignmentChanged ? (
            <>
              <span role="alert">{t(assignmentChanged ? "plan.assignmentChanged" : "plan.hermesUnavailable")}</span>
              <Button
                busy={routing.isFetching || saved.isFetching}
                onClick={() => void Promise.all([saved.refetch(), routing.refetch()])}
              >
                {t("common.retry")}
              </Button>
            </>
          ) : !rule ? (
            <span className="muted">{t("common.loading")}</span>
          ) : (
            <>
              {/* In "all tasks" mode the label changes nothing, so only the outcome is shown. */}
              {rule.hermes_mode !== "all" && (
                <Checkbox
                  label="hermes-auto"
                  role="switch"
                  aria-describedby={routingId}
                  checked={rule.enabled}
                  disabled={!canEdit || !rule.can_edit || action.busy || routingAction.busy}
                  onChange={event => void changeRouting(event.target.checked)}
                />
              )}
              <span id={routingId} className="muted" role="status">
                {routingHint}
              </span>
            </>
          )}
          {routingAction.error && <span role="alert">{errorText(routingAction.error)}</span>}
        </div>
      )}
    </section>
  );
}
