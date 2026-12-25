import {useRef, useState} from "react";
import {Download, FileSearch, Upload} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useI18n} from "./i18n";
import {useAccountDraft} from "./pages/useTask";
import {Button, Select, Textarea, useToast} from "./ui";
import type {Schemas} from "./api/queries";

const formats = ["markdown", "roadmap", "snapshot"] as const;
type Format = (typeof formats)[number];
type Preview = Schemas["ImportPreview"];
type Result = Schemas["ImportResult"];
type ImportDocument = {format: Format; document: string};
type ReviewedImport = {body: ImportDocument; preview: Preview; revision: number};
type Props = {
  account: string;
  wid: string;
  project: {id: string; key: string};
  canImport: boolean;
  canExport: boolean;
};

function download(value: unknown, filename: string) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, filename.endsWith("-tasks.json") ? 0 : 2)], {type: "application/json"}),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Import tasks from text (always previewed first) and download the project's tasks or everything in it. */
export function ProjectTransfer(props: Props) {
  // A review is valid only for the workspace and project that produced it.
  return <ScopedProjectTransfer key={JSON.stringify([props.wid, props.project.id, props.canImport])} {...props} />;
}

function ScopedProjectTransfer({account, wid, project, canImport, canExport}: Props) {
  const api = useApi();
  const {t} = useI18n();
  const toast = useToast();
  const action = useAction();
  // Kept in this tab until it is imported, like other unsaved text: signing in again may leave this page.
  const content = useAccountDraft(account, wid, `import/${project.id}`);
  const kind = useAccountDraft(account, wid, `import-format/${project.id}`);
  const text = content.draft?.value ?? "";
  const format = formats.find(x => x === kind.draft?.value) ?? "markdown";
  const [review, setReview] = useState<ReviewedImport | null>(null);
  const revision = useRef(0);
  const applying = useRef(false);
  const preview = review?.preview;
  const invalidateReview = () => {
    revision.current++;
    setReview(null);
    if (!action.busy) action.reset();
  };
  const base = `/projects/${project.id}`;
  const error = errorText(action.error);
  const save = (path: string, filename: string) =>
    void action.run(async () => download(await api.get(base + path), filename));
  return (
    <div className="stack">
      {error && <p role="alert">{error}</p>}
      {canImport && (
        <form
          className="stack"
          onSubmit={e => {
            e.preventDefault();
            if (action.busy || !text.trim()) return;
            const requested = ++revision.current;
            const body = {format, document: text};
            setReview(null);
            void action.run(async () => {
              try {
                const preview = await api.post<Preview>(base + "/imports/preview", body);
                if (requested === revision.current) setReview({body, preview, revision: requested});
              } catch (error) {
                if (requested === revision.current) throw error;
              }
            });
          }}
        >
          <Select
            label={t("transfer.format")}
            value={format}
            onChange={e => {
              kind.set(e.target.value, "markdown");
              invalidateReview();
            }}
          >
            {formats.map(x => (
              <option key={x} value={x}>
                {t(`transfer.${x}`)}
              </option>
            ))}
          </Select>
          <Textarea
            label={t("transfer.content")}
            rows={5}
            required
            maxLength={1000000}
            value={text}
            onChange={e => {
              content.set(e.target.value);
              invalidateReview();
            }}
          />
          <p className="actions">
            <Button type="submit" icon={FileSearch} busy={action.busy} disabled={!text.trim()}>
              {t("transfer.preview")}
            </Button>
          </p>
        </form>
      )}
      {canImport && review && preview && (
        <section aria-label={t("transfer.previewTitle")} className="stack">
          <p role="status">{t("transfer.previewCount", {new: preview.new, duplicates: preview.duplicates})}</p>
          {preview.tasks.length > 0 && (
            <ul className="list transfer-preview">
              {preview.tasks.map(x => (
                <li key={x.source_id}>{x.title}</li>
              ))}
            </ul>
          )}
          <p className="actions">
            <Button
              icon={Upload}
              busy={action.busy}
              disabled={preview.new === 0}
              onClick={() => {
                if (applying.current || review.revision !== revision.current) return;
                applying.current = true;
                void action
                  .run(
                    async () => {
                      const result = await api.post<Result>(base + "/imports", review.body);
                      if (review.revision === revision.current) {
                        setReview(null);
                        content.clear();
                        kind.clear();
                      }
                      toast(t("transfer.imported", {count: result.created}));
                    },
                    keys.project(project.id),
                    keys.workspace(wid),
                  )
                  .finally(() => {
                    applying.current = false;
                  });
              }}
            >
              {t("transfer.import")}
            </Button>
          </p>
        </section>
      )}
      <p className="actions">
        <Button
          icon={Download}
          busy={action.busy}
          onClick={() => save("/snapshot", `projectboard-${project.key}-tasks.json`)}
        >
          {t("transfer.downloadTasks")}
        </Button>
        {canExport && (
          <Button
            icon={Download}
            busy={action.busy}
            onClick={() => save("/export", `projectboard-${project.key}.json`)}
          >
            {t("transfer.downloadProject")}
          </Button>
        )}
      </p>
    </div>
  );
}
