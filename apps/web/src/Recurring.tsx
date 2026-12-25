import {useQuery} from "@tanstack/react-query";
import {CalendarClock, Trash2} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import {formatDate, useI18n} from "./i18n";
import {Button, ConfirmButton, Input, LoadError, Select, Skeleton} from "./ui";
import type {Schemas} from "./api/queries";

type Schedule = Schemas["ScheduleOut"];
type Template = Pick<Schemas["TemplateOut"], "id" | "name">;
type Props = {pid: string; project: string; templates: Template[]; canWrite: boolean};

/** Templates that the worker applies to this project on a fixed interval. */
export function Recurring({pid, project, templates, canWrite}: Props) {
  const api = useApi();
  const {t, lang} = useI18n();
  const action = useAction();
  const url = `/projects/${pid}/recurring`;
  const scope = keys.project(pid, "recurring");
  const schedules = useQuery({
    queryKey: scope,
    // At most one schedule per template; the server pages by 100.
    queryFn: async ({signal}) => {
      const rows: Schedule[] = [];
      for (;;) {
        const page = await api.get<Schedule[]>(`${url}?offset=${rows.length}`, signal);
        rows.push(...page);
        if (page.length < 100) return rows;
      }
    },
  });
  const used = new Set((schedules.data ?? []).map(s => s.template_id));
  const free = templates.filter(x => !used.has(x.id));
  const canSchedule = schedules.isSuccess && !schedules.isFetching;
  const name = (id: string) => templates.find(x => x.id === id)?.name ?? "";
  if (!templates.length && canSchedule && schedules.data.length === 0) return null;
  return (
    <section className="section" aria-labelledby="recurring">
      <h2 id="recurring">{t("recurring.title", {project})}</h2>
      {errorText(action.error) && <p role="alert">{errorText(action.error)}</p>}
      <LoadError
        error={errorText(schedules.error)}
        busy={schedules.isFetching}
        onRetry={() => void schedules.refetch()}
      />
      {schedules.isPending && <Skeleton lines={1} />}
      {canSchedule && schedules.data.length === 0 && <p className="muted">{t("recurring.empty")}</p>}
      {!!schedules.data?.length && (
        <ul className="list">
          {schedules.data.map(s => (
            <li key={s.id}>
              <span className="grow">{name(s.template_id)}</span>
              <span className="meta">
                {t("recurring.every", {count: s.interval_days})} ·{" "}
                {t("recurring.next", {date: formatDate(s.next_due, lang)})}
              </span>
              {canWrite && (
                <ConfirmButton
                  variant="ghost"
                  icon={Trash2}
                  aria-label={t("recurring.remove", {name: name(s.template_id)})}
                  title={t("recurring.removeTitle")}
                  message={t("recurring.removeText", {name: name(s.template_id)})}
                  confirmLabel={t("common.delete")}
                  busy={action.busy}
                  error={errorText(action.error)}
                  onConfirm={() => action.run(() => api.del(`${url}/${s.id}`), scope)}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && schedules.data !== undefined && free.length > 0 && (
        <details className="add-agent">
          <summary>{t("recurring.add")}</summary>
          <form
            className="form-row"
            aria-busy={schedules.isFetching || undefined}
            onSubmit={e => {
              e.preventDefault();
              if (!canSchedule || action.busy) return;
              const f = new FormData(e.currentTarget);
              const body = {
                template_id: f.get("template"),
                interval_days: Number(f.get("interval")),
                next_due: f.get("next"),
              };
              void action.run(() => api.post(url, body), scope);
            }}
          >
            <Select className="grow" name="template" label={t("recurring.template")} disabled={!canSchedule} required>
              {free.map(x => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </Select>
            <Input
              name="interval"
              type="number"
              min={1}
              max={365}
              defaultValue={7}
              label={t("recurring.interval")}
              disabled={!canSchedule}
              required
            />
            <Input
              name="next"
              type="date"
              max="9998-12-31"
              label={t("recurring.first")}
              disabled={!canSchedule}
              required
            />
            <Button type="submit" icon={CalendarClock} busy={action.busy} disabled={!canSchedule}>
              {t("recurring.schedule")}
            </Button>
          </form>
        </details>
      )}
    </section>
  );
}
