import {useQuery} from "@tanstack/react-query";
import {Plus, Trash2} from "lucide-react";
import {errorText, keys, useAction, useApi} from "../api/react";
import {useI18n} from "../i18n";
import {useShell} from "../shell/Layout";
import {Button, ConfirmButton, EmptyState, Input, LoadError, Select, Skeleton, Textarea, useToast} from "../ui";
import {taskScopes} from "./useTask";
import type {Schemas} from "../api/queries";

export type Template = Schemas["TemplateOut"];

export function useTemplates(wid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.workspace(wid, "templates"),
    queryFn: ({signal}) => api.get<Template[]>(`/workspaces/${wid}/templates`, signal),
  });
}

/** Sets of tasks you put on a project's board in one go. */
export function Templates() {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  const {wid, projects, workspace} = useShell();
  const writable = !!workspace && workspace.role !== "viewer";
  const open = projects.filter(p => p.status !== "archived");
  const templates = useTemplates(wid);
  const scope = keys.workspace(wid, "templates");
  return (
    <>
      {errorText(action.error) && <p role="alert">{errorText(action.error)}</p>}
      <LoadError
        error={errorText(templates.error)}
        busy={templates.isFetching}
        onRetry={() => void templates.refetch()}
      />
      {templates.isPending && <Skeleton lines={2} height={120} />}
      {templates.data?.length === 0 && <EmptyState title={t("planning.noTemplates")} />}
      <div className="gallery">
        {templates.data?.map(x => (
          <article key={x.id} className="template-card">
            <h2>{x.name}</h2>
            <p className="meta">{t("planning.templateCount", {count: x.tasks.length})}</p>
            <ul>
              {x.tasks.slice(0, 5).map((task, i) => (
                <li key={i}>{task.title}</li>
              ))}
            </ul>
            {writable && (
              <div className="actions">
                {open.length > 0 && (
                  <Select
                    label={t("planning.applyTemplate")}
                    hideLabel
                    className="grow"
                    value=""
                    disabled={action.busy}
                    onChange={e => {
                      const project = open.find(p => p.id === e.target.value)!;
                      void action
                        .run(
                          () => api.post(`/projects/${project.id}/templates/${x.id}/apply`),
                          ...taskScopes(wid, project.id),
                        )
                        .then(ok => ok && toast(t("planning.applied", {count: x.tasks.length, project: project.name})));
                    }}
                  >
                    <option value="" disabled>
                      {t("planning.applyPick")}
                    </option>
                    {open.map(p => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </Select>
                )}
                <ConfirmButton
                  variant="ghost"
                  icon={Trash2}
                  aria-label={t("planning.deleteTemplate")}
                  title={t("planning.deleteTemplateTitle")}
                  message={t("planning.deleteTemplateText", {name: x.name})}
                  confirmLabel={t("common.delete")}
                  busy={action.busy}
                  error={errorText(action.error)}
                  onConfirm={() => action.run(() => api.del(`/workspaces/${wid}/templates/${x.id}`), scope)}
                />
              </div>
            )}
          </article>
        ))}
      </div>
      {writable && (
        <section className="section">
          <h2>{t("planning.newTemplate")}</h2>
          <form
            className="stack template-form"
            onSubmit={e => {
              e.preventDefault();
              const form = e.currentTarget;
              const f = new FormData(form);
              const tasks = String(f.get("tasks"))
                .split("\n")
                .map(x => x.trim())
                .filter(Boolean)
                .map(title => ({title}));
              void action
                .run(() => api.post(`/workspaces/${wid}/templates`, {name: f.get("name"), tasks}), scope)
                .then(ok => ok && form.reset());
            }}
          >
            <Input name="name" label={t("planning.templateName")} required />
            <Textarea className="grow" name="tasks" label={t("planning.templateTasks")} required />
            <p className="actions">
              <Button type="submit" icon={Plus} busy={action.busy}>
                {t("planning.createTemplate")}
              </Button>
            </p>
          </form>
        </section>
      )}
    </>
  );
}
