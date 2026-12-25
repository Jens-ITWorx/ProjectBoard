import {useCanEdit, useDraft} from "./pages/useTask";
import {useQuery} from "@tanstack/react-query";
import {GitBranch, Send, Trash2} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import type {Schemas} from "./api/queries";
import {useI18n} from "./i18n";
import {Badge, Button, ConfirmButton, Markdown, RelativeTime, Skeleton, Textarea} from "./ui";

export type Comment = Schemas["CommentOut"];

export function useComments(pid: string, tid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.task(pid, tid, "comments"),
    queryFn: ({signal}) => api.get<Comment[]>(`/projects/${pid}/tasks/${tid}/comments`, signal),
  });
}

/** PB-1415: the discussion on a task, oldest first, with the author's name and Markdown. */
export function Comments({wid, pid, tid}: {wid: string; pid: string; tid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const comments = useComments(pid, tid);
  const draft = useDraft(`comment/${tid}`);
  const body = draft.draft?.value ?? "";
  const canEdit = useCanEdit(pid);
  const url = `/projects/${pid}/tasks/${tid}/comments`;
  const scopes = [
    keys.task(pid, tid, "comments"),
    keys.project(pid, "activity"),
    keys.task(pid, tid, "activity"),
    keys.workspace(wid, "dashboard"),
  ];
  const post = () => {
    if (!body.trim() || !canEdit || action.busy) return;
    void action.run(
      async () => {
        await api.post(url, {body});
        draft.clear();
      },
      ...scopes,
    );
  };
  const error = errorText(action.error, comments.error);
  return (
    <section className="stack">
      {error && <p role="alert">{error}</p>}
      {comments.isPending && <Skeleton lines={2} />}
      {comments.data?.length === 0 && <p className="muted">{t("comments.empty")}</p>}
      {!!comments.data?.length && (
        <ol className="comments">
          {comments.data.map(c => (
            <li key={c.id} className="comment">
              <div className="actions comment-head">
                <strong>{c.author.name}</strong>
                <span className="meta grow">
                  <RelativeTime value={c.created_at} />
                </span>
                {c.author_kind === "agent" && <Badge>{t("comments.agent")}</Badge>}
                {c.author_kind === "gitea" && <Badge icon={GitBranch}>{t("comments.fromGitea")}</Badge>}
                {c.issue_state === "pending" && <span className="meta">{t("comments.toGitea")}</span>}
                {canEdit && c.own && (
                  <ConfirmButton
                    variant="ghost"
                    icon={Trash2}
                    aria-label={t("comments.delete")}
                    title={t("comments.deleteTitle")}
                    message={t("comments.deleteText")}
                    confirmLabel={t("common.delete")}
                    busy={action.busy}
                    error={errorText(action.error)}
                    onConfirm={() => action.run(() => api.del(`${url}/${c.id}`), ...scopes)}
                  />
                )}
              </div>
              <Markdown text={c.body} />
            </li>
          ))}
        </ol>
      )}
      {canEdit && (
        <form
          className="stack"
          onSubmit={e => {
            e.preventDefault();
            post();
          }}
        >
          <Textarea
            label={t("comments.label")}
            hint={t("comments.hint")}
            rows={3}
            maxLength={10000}
            value={body}
            onChange={e => draft.set(e.target.value)}
            onKeyDown={e => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                post();
              }
            }}
          />
          <p className="actions">
            <Button type="submit" variant="primary" icon={Send} busy={action.busy} disabled={!body.trim()}>
              {t("comments.post")}
            </Button>
          </p>
        </form>
      )}
    </section>
  );
}
