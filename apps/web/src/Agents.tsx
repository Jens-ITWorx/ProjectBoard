import {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {Bot, Plus, RefreshCw, Trash2} from "lucide-react";
import {Link} from "react-router";
import {useAgentEvents} from "./AgentHold";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useI18n} from "./i18n";
import {paths} from "./routes";
import {Badge, Button, Checkbox, ConfirmButton, Input, RelativeTime, Select, Skeleton, useToast} from "./ui";
import type {Schemas} from "./api/queries";

type TaskMode = Agent["task_mode"];
type Agent = Schemas["AgentOut"];
type GrantProject = {id: string; key: string; name: string};
const permissions = ["read", "claim", "disabled"] as const;
type Permission = (typeof permissions)[number];
const isPermission = (p: string): p is Permission => (permissions as readonly string[]).includes(p);

/**
 * Where an agent may work: the whole workspace, or only the ticked projects. Submits with the surrounding form.
 * `explicit` workers (Hermes and executors) only work in projects someone ticked; the server refuses anything else.
 */
function ProjectAccess({
  initial,
  projects,
  explicit,
}: {
  initial: string[] | null;
  projects: GrantProject[];
  explicit: boolean;
}) {
  const {t} = useI18n();
  const [everything, setEverything] = useState(initial === null);
  const all = everything && !explicit;
  return (
    <fieldset className="agent-access">
      <legend>{t("agents.access")}</legend>
      {explicit ? (
        <p className="meta">{t("agents.explicitHint")}</p>
      ) : (
        <Checkbox
          name="all-projects"
          label={t("agents.allProjects")}
          checked={all}
          onChange={e => setEverything(e.target.checked)}
        />
      )}
      {!all &&
        projects.map(p => (
          <Checkbox
            key={p.id}
            name="project"
            value={p.id}
            defaultChecked={initial?.includes(p.id)}
            label={`${p.key} · ${p.name}`}
          />
        ))}
    </fieldset>
  );
}

const grants = (f: FormData) => (f.get("all-projects") ? null : f.getAll("project").map(String));
const isHermes = (subject: string) => subject.startsWith("hermes:");
/** Workers that need their projects named one by one (the same rule as the server's agent registration). */
const needsProjects = (subject: string) => isHermes(subject) || subject.startsWith("executor:");
const modes: TaskMode[] = ["all", "labeled"];
const modeOf = (f: FormData) => (f.get("task_mode") === "labeled" ? "labeled" : "all") as TaskMode;

/** PB-2002: which unassigned cards a Hermes worker takes from the board. */
function TaskModeField({initial}: {initial: TaskMode}) {
  const {t} = useI18n();
  return (
    <Select name="task_mode" label={t("agents.taskMode")} hint={t("agents.modeHint")} defaultValue={initial}>
      {modes.map(m => (
        <option key={m} value={m}>
          {t(`agents.mode.${m}`)}
        </option>
      ))}
    </Select>
  );
}

/** Undoes a registration. The server keeps an agent that has worked on tasks; that one can only be disabled. */
function RemoveAgent({wid, pid, agent}: {wid: string; pid: string; agent: Agent}) {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  const name = agent.name || agent.subject;
  return (
    <ConfirmButton
      variant="ghost"
      icon={Trash2}
      aria-label={t("agents.remove", {name})}
      title={t("agents.removeTitle", {name})}
      message={t("agents.removeMessage", {name})}
      confirmLabel={t("common.remove")}
      busy={action.busy}
      error={errorText(action.error)}
      onConfirm={async () => {
        const ok = await action.run(
          () => api.del(`/workspaces/${wid}/agents/${agent.id}`),
          keys.workspace(wid, "agents"),
          keys.project(pid, "agent-events"),
        );
        if (ok) toast(t("agents.removed", {name}));
        return ok;
      }}
    />
  );
}

export function Agents({wid, pid, projects}: {wid: string; pid: string; projects: GrantProject[]}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const base = "/workspaces/" + wid + "/agents";
  const agents = useQuery({
    queryKey: keys.workspace(wid, "agents"),
    queryFn: ({signal}) => api.get<Agent[]>(base, signal),
  });
  const events = useAgentEvents(pid);
  const error = errorText(action.error, agents.error, events.error);
  const permLabel = (p: string) => (isPermission(p) ? t(`agents.perm.${p}`) : p);
  const actionLabel = (a: string) => {
    const key = `agents.action.${a}` as const;
    const label = t(key as never);
    return label === key ? a : label;
  };
  const [newSubject, setNewSubject] = useState("");
  const save = (body: {
    subject: string;
    permission: string;
    name?: string;
    project_ids: string[] | null;
    task_mode?: TaskMode;
  }) => action.run(() => api.put(base, body), keys.workspace(wid, "agents"), keys.project(pid, "agent-events"));

  return (
    <>
      {error && <p role="alert">{error}</p>}
      <section className="section" aria-labelledby="agents-list">
        <h2 id="agents-list">{t("agents.registered")}</h2>
        {agents.isPending && <Skeleton lines={2} />}
        {agents.isSuccess && agents.data.length === 0 && <p className="muted">{t("agents.empty")}</p>}
        {!!agents.data?.length && (
          <ul className="dash-list">
            {agents.data.map(a => (
              <li key={a.id} className="agent-row">
                <div className="dash-row">
                  <Bot size={16} aria-hidden className="meta" />
                  <strong className="grow">{a.name || a.subject}</strong>
                  {isHermes(a.subject) && <span className="meta">{t(`agents.mode.${a.task_mode ?? "all"}`)}</span>}
                  <span className="meta">
                    {a.project_ids === null
                      ? t("agents.allProjects")
                      : t("agents.projectCount", {count: a.project_ids.length})}
                  </span>
                  <Badge tone={a.permission === "disabled" ? "neutral" : a.permission === "claim" ? "info" : "success"}>
                    {permLabel(a.permission)}
                  </Badge>
                  <RemoveAgent wid={wid} pid={pid} agent={a} />
                </div>
                {a.name && <span className="meta">{t("agents.subjectIs", {subject: a.subject})}</span>}
                <form
                  className="form-row"
                  onSubmit={e => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    void save({
                      subject: a.subject,
                      permission: String(f.get("permission")),
                      name: String(f.get("name")),
                      project_ids: grants(f),
                      ...(isHermes(a.subject) ? {task_mode: modeOf(f)} : {}),
                    });
                  }}
                >
                  <Input name="name" label={t("agents.name")} defaultValue={a.name ?? ""} maxLength={100} />
                  <Select name="permission" label={t("agents.permission")} defaultValue={a.permission}>
                    {permissions.map(p => (
                      <option key={p} value={p}>
                        {permLabel(p)}
                      </option>
                    ))}
                  </Select>
                  {isHermes(a.subject) && <TaskModeField key={a.task_mode} initial={a.task_mode ?? "all"} />}
                  <ProjectAccess
                    key={JSON.stringify(a.project_ids)}
                    initial={a.project_ids}
                    projects={projects}
                    explicit={needsProjects(a.subject)}
                  />
                  <Button type="submit" busy={action.busy}>
                    {t("common.save")}
                  </Button>
                </form>
              </li>
            ))}
          </ul>
        )}
        <details className="add-agent">
          <summary>{t("agents.add")}</summary>
          <form
            className="form-row"
            onSubmit={e => {
              e.preventDefault();
              const form = e.currentTarget;
              const f = new FormData(form);
              const subject = String(f.get("subject")).trim();
              void save({
                subject,
                permission: String(f.get("permission")),
                project_ids: grants(f),
                name: String(f.get("name")),
                ...(isHermes(subject) ? {task_mode: modeOf(f)} : {}),
              }).then(ok => {
                if (!ok) return;
                form.reset();
                setNewSubject("");
              });
            }}
          >
            <Input name="name" label={t("agents.name")} maxLength={100} />
            <Input
              className="grow"
              name="subject"
              label={t("agents.subject")}
              hint={t("agents.subjectHint")}
              required
              maxLength={255}
              onChange={e => setNewSubject(e.target.value.trim())}
            />
            <Select name="permission" label={t("agents.permission")} defaultValue="read">
              {permissions.map(p => (
                <option key={p} value={p}>
                  {permLabel(p)}
                </option>
              ))}
            </Select>
            {isHermes(newSubject) && <TaskModeField initial="all" />}
            {/* Least privilege: a new agent starts with only the project you are in. */}
            <ProjectAccess initial={[pid]} projects={projects} explicit={needsProjects(newSubject)} />
            <Button type="submit" variant="primary" icon={Plus} busy={action.busy}>
              {t("agents.save")}
            </Button>
          </form>
        </details>
      </section>
      <section className="section">
        <div className="actions">
          <h2 className="grow">{t("agents.audit")}</h2>
          <Button variant="ghost" icon={RefreshCw} busy={events.isFetching} onClick={() => void events.refetch()}>
            {t("agents.refreshAudit")}
          </Button>
        </div>
        {events.isPending && <Skeleton lines={3} />}
        {events.isSuccess && events.data.length === 0 && <p className="muted">{t("agents.noEvents")}</p>}
        {!!events.data?.length && (
          <ul className="dash-list">
            {events.data.map(e => (
              <li key={e.id}>
                <p className="activity-line">
                  <Bot size={14} aria-hidden className="meta" />
                  <strong>{e.agent.name}</strong> <span>{actionLabel(e.action)}</span>
                  {e.task && (
                    <>
                      {" · "}
                      <Link to={paths.task(wid, pid, e.task.id)}>
                        <span className="num">{e.task.key}</span> {e.task.title}
                      </Link>
                    </>
                  )}
                </p>
                {e.note && <p className="meta activity-note">{e.note}</p>}
                <span className="meta">
                  <RelativeTime value={e.created_at} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
