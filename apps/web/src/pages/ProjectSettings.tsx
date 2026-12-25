import {useState, type ReactNode} from "react";
import {Link, useLocation, useNavigate, useParams} from "react-router";
import {useQueryClient} from "@tanstack/react-query";
import {ArrowLeft, Bot, ChevronRight, GitBranch, Plug, type LucideIcon} from "lucide-react";
import {Agents} from "../Agents";
import {errorText, keys, useAction, useApi} from "../api/react";
import type {Project} from "../api/queries";
import {useI18n} from "../i18n";
import {Integrations} from "../Integrations";
import {ProjectTransfer} from "../ProjectTransfer";
import {Readiness, useReadiness} from "../Readiness";
import {Recurring} from "../Recurring";
import {Repositories} from "../Repositories";
import {isManager, paths, projectTabs} from "../routes";
import {useShell} from "../shell/Layout";
import {EmptyState, Page} from "../shell/Page";
import {Button, Input, LoadError, Select, Skeleton, Tabs, Textarea, useToast} from "../ui";
import {ReviewQueue, Verification} from "../Verification";
import {useTemplates} from "./Templates";

/**
 * Everything about a project that is not daily work (PB-1701). Repositories, integrations and AI agents do their work
 * in the background; here you only decide what has access.
 */
export function ProjectSettings() {
  const {t} = useI18n();
  const navigate = useNavigate();
  const {state} = useLocation();
  const query = typeof state?.returnSearch === "string" && state.returnSearch.startsWith("?") ? state.returnSearch : "";
  const {account, wid, projects, workspace, color} = useShell();
  const {pid = "", tab, tid = ""} = useParams();
  const project = projects.find(p => p.id === pid);
  const active = projectTabs.find(x => x === tab) ?? "general";
  if (!project) return null;
  const editor = !!workspace && workspace.role !== "viewer";
  const writable = editor && project.status !== "archived";
  const manager = isManager(workspace?.role);
  const labels = {
    general: t("project.tabGeneral"),
    connections: t("project.tabConnections"),
    quality: t("project.tabQuality"),
    repeat: t("project.tabRepeat"),
    transfer: t("project.tabTransfer"),
  };
  return (
    <Page
      title={t("project.settings")}
      before={
        <span className={"project-chip large " + color(pid)} aria-hidden>
          {project.key}
        </span>
      }
      actions={
        <Link className="btn btn-secondary" to={paths.project(wid, pid) + query} state={{restoreY: state?.scroll}}>
          <ArrowLeft size={16} aria-hidden /> {t("project.back", {name: project.name})}
        </Link>
      }
    >
      <div className="settings">
        <Tabs
          label={t("project.settings")}
          tabs={projectTabs.map(id => ({id, label: labels[id]}))}
          active={active}
          onChange={id => navigate(paths.projectSettings(wid, pid, id), {replace: true, state})}
        >
          {active === "general" &&
            (editor ? <General key={project.id} project={project} /> : <p>{t("project.readOnly")}</p>)}
          {active === "connections" && (
            <>
              <p className="muted lead-in">{t("project.connectionsHint")}</p>
              <Area icon={GitBranch} title={t("nav.repositories")} initial>
                <Repositories wid={wid} pid={pid} canManage={manager} />
              </Area>
              <Area icon={Plug} title={t("nav.integrations")}>
                <Integrations pid={pid} />
              </Area>
              <Area icon={Bot} title={t("nav.agents")}>
                <Agents wid={wid} pid={pid} projects={projects} />
              </Area>
            </>
          )}
          {active === "quality" && <Quality pid={pid} tid={tid} />}
          {active === "repeat" && <Repeat project={project} canWrite={writable} />}
          {active === "transfer" && (
            <ProjectTransfer account={account} wid={wid} project={project} canImport={writable} canExport={manager} />
          )}
        </Tabs>
      </div>
    </Page>
  );
}

/** A fold-out part of the page; what is in it loads only when it is opened. */
function Area({
  icon: Icon,
  title,
  initial = false,
  children,
}: {
  icon: LucideIcon;
  title: string;
  initial?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(initial);
  return (
    <section className="area">
      <h2>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon size={18} aria-hidden />
          <span className="grow">{title}</span>
          <ChevronRight size={18} aria-hidden className="area-arrow" />
        </button>
      </h2>
      {open && <div className="area-body">{children}</div>}
    </section>
  );
}

const lifecycle = ["idea", "planned", "active", "paused", "maintenance", "archived"] as const;

function General({project}: {project: Project}) {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  const qc = useQueryClient();
  const {wid} = useShell();
  const [draft, setDraft] = useState({name: project.name, description: project.description, status: project.status});
  const changed =
    draft.name !== project.name || draft.description !== project.description || draft.status !== project.status;
  return (
    <form
      className="stack settings-form"
      onSubmit={e => {
        e.preventDefault();
        const previous = project.status;
        void action
          .run(() => api.put("/projects/" + project.id, draft), keys.workspace(wid), keys.project(project.id))
          .then(ok => {
            if (!ok) return;
            if (draft.status !== "archived" || previous === "archived") return toast(t("projectSettings.saved"));
            toast(t("projectSettings.archived", {name: draft.name}), {
              action: {
                label: t("common.undo"),
                run: () =>
                  void api
                    .put("/projects/" + project.id, {...draft, status: previous})
                    .then(() =>
                      Promise.all([
                        qc.invalidateQueries({queryKey: keys.workspace(wid)}),
                        qc.invalidateQueries({queryKey: keys.project(project.id)}),
                      ]),
                    )
                    .then(
                      () => {
                        setDraft(d => ({...d, status: previous}));
                        toast(t("common.undone"));
                      },
                      e => toast(errorText(e) ?? "", "critical"),
                    ),
              },
            });
          });
      }}
    >
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      <Input
        label={t("projectSettings.name")}
        required
        maxLength={200}
        value={draft.name}
        onChange={e => setDraft({...draft, name: e.target.value})}
      />
      <Textarea
        label={t("projectSettings.description")}
        maxLength={20000}
        rows={4}
        value={draft.description}
        onChange={e => setDraft({...draft, description: e.target.value})}
      />
      <Select
        label={t("projectSettings.status")}
        value={draft.status}
        onChange={e => setDraft({...draft, status: e.target.value as Project["status"]})}
      >
        {lifecycle.map(s => (
          <option key={s} value={s}>
            {t(`projectStatus.${s}`)}
          </option>
        ))}
      </Select>
      {draft.status === "archived" && project.status !== "archived" && (
        <p className="field-hint">{t("projectSettings.archiveHint")}</p>
      )}
      <p className="actions">
        <Button type="submit" variant="primary" busy={action.busy} disabled={!changed}>
          {t("projectSettings.save")}
        </Button>
      </p>
    </form>
  );
}

function Quality({pid, tid}: {pid: string; tid: string}) {
  const {t} = useI18n();
  const navigate = useNavigate();
  const {wid} = useShell();
  const {data} = useReadiness(pid);
  return (
    <>
      <Readiness wid={wid} pid={pid} />
      <ReviewQueue pid={pid} />
      {/* Criteria belong to tasks: without any, there is nothing to choose. */}
      {(!!data?.tasks.length || !!tid) && (
        <section className="section">
          <h2>{t("verification.taskCriteria")}</h2>
          <div className="form-row">
            <Select
              className="grow"
              label={t("verification.task")}
              value={tid}
              onChange={e =>
                navigate(
                  e.target.value
                    ? paths.verifyTask(wid, pid, e.target.value)
                    : paths.projectSettings(wid, pid, "quality"),
                )
              }
            >
              <option value="">{t("verification.chooseTask")}</option>
              {(data?.tasks ?? []).map(task => (
                <option key={task.id} value={task.id}>
                  {task.key} · {task.title}
                </option>
              ))}
            </Select>
          </div>
          {tid && <Verification key={tid} pid={pid} tid={tid} />}
        </section>
      )}
    </>
  );
}

function Repeat({project, canWrite}: {project: Project; canWrite: boolean}) {
  const {t} = useI18n();
  const {wid} = useShell();
  const templates = useTemplates(wid);
  return (
    <>
      <p className="muted lead-in">{t("project.repeatHint")}</p>
      <LoadError
        error={errorText(templates.error)}
        busy={templates.isFetching}
        onRetry={() => void templates.refetch()}
      />
      {templates.isPending && <Skeleton lines={2} />}
      {templates.data?.length === 0 && (
        <EmptyState
          title={t("project.repeatEmpty")}
          action={{to: paths.settings(wid, "templates"), label: t("project.toTemplates")}}
        />
      )}
      {templates.data && (
        <Recurring pid={project.id} project={project.name} templates={templates.data} canWrite={canWrite} />
      )}
    </>
  );
}
