import {Plus} from "lucide-react";
import {errorText, useAction, useApi} from "../api/react";
import {useMembers, usePeople, type Task} from "../api/queries";
import {formatDate, useI18n, type MessageKey} from "../i18n";
import {useShell} from "../shell/Layout";
import {Button, Input, PriorityBadge, useToast} from "../ui";
import {parseQuickAdd, type QuickAdd as Parsed} from "./quickAdd";
import {taskScopes, useDraft} from "./useTask";

const FIELD = "quick-add-task";

/** One line above the table: type a title, Enter adds it to the inbox. */
export function QuickAdd({pid}: {pid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const {wid} = useShell();
  const toast = useToast();
  const action = useAction();
  const draft = useDraft(`quick/${pid}`);
  const title = draft.draft?.value ?? "";
  const members = useMembers(wid);
  const person = usePeople(wid);
  const parsed = parseQuickAdd(title, members.data ?? []);
  const blocked = parsed.problems.length > 0;
  return (
    <>
      <form
        className="form-row quick-add"
        onSubmit={e => {
          e.preventDefault();
          // The field stays enabled so the next task can be typed right away; a second Enter waits.
          if (!parsed.title || blocked || action.busy) return;
          void action
            .run(
              async () => {
                // PB-1404: one request creates the task with its plan, so a failure leaves nothing half-made and the
                // text stays in the field. PB-1411: without @name the server picks the default owner.
                const created = await api.post<Task>("/projects/" + pid + "/tasks", {
                  title: parsed.title,
                  status: "inbox",
                  priority: parsed.priority ?? "normal",
                  ...(parsed.assignee ? {assignee: parsed.assignee} : {}),
                  due_date: parsed.due ?? null,
                });
                draft.clear();
                toast(t("table.added", {key: created.key}));
              },
              ...taskScopes(wid, pid),
            )
            .then(() => {
              if (document.activeElement === document.body || document.activeElement?.closest(".quick-add"))
                document.getElementById(FIELD)?.focus();
            });
        }}
      >
        <Input
          id={FIELD}
          className="grow"
          label={t("tasks.newTask")}
          hideLabel
          placeholder={t("tasks.newTaskPlaceholder")}
          hint={t("table.quickHint")}
          value={title}
          onChange={e => draft.set(e.target.value)}
        />
        <Button
          type="submit"
          variant="primary"
          className="icon-on-mobile"
          icon={Plus}
          aria-label={t("tasks.add")}
          busy={action.busy}
          disabled={!parsed.title || blocked}
        >
          <span className="btn-label">{t("tasks.add")}</span>
        </Button>
      </form>
      <Preview parsed={parsed} person={person} />
      {action.error && <p role="alert">{errorText(action.error)}</p>}
    </>
  );
}

/** PB-1404: what quick add will set, and which tokens it did not understand (those block saving). */
function Preview({parsed, person}: {parsed: Parsed; person: (subject: string) => string}) {
  const {t, lang} = useI18n();
  const set = parsed.priority || parsed.assignee || parsed.due;
  if (!parsed.problems.length && !set) return null;
  return (
    <div className="quick-preview" aria-live="polite">
      {parsed.problems.length > 0 ? (
        <div className="field-error">
          <strong>{t("quick.problems")}</strong>
          <ul>
            {parsed.problems.map(p => (
              <li key={p.token}>{t(`quick.${p.reason}` as MessageKey, {token: p.token})}</li>
            ))}
          </ul>
          <span className="meta">{t("quick.escape")}</span>
        </div>
      ) : (
        <p className="meta actions">
          <span>{t("quick.preview")}</span>
          {parsed.title && <strong>{parsed.title}</strong>}
          {parsed.priority && <PriorityBadge priority={parsed.priority} />}
          {parsed.assignee && <span>{t("quick.assignee", {name: person(parsed.assignee)})}</span>}
          {parsed.due && <span>{t("quick.due", {date: formatDate(parsed.due, lang)})}</span>}
        </p>
      )}
    </div>
  );
}
