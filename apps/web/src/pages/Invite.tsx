import {useState} from "react";
import {Link, useNavigate} from "react-router";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {Check} from "lucide-react";
import {ApiError} from "../api/client";
import {errorText, keys, useApi} from "../api/react";
import type {Schemas} from "../api/queries";
import {useI18n, type MessageKey} from "../i18n";
import {paths} from "../routes";
import {Page} from "../shell/Page";
import {Button, EmptyState, Skeleton, useToast} from "../ui";

type Preview = Schemas["InvitationPreview"];
type Accepted = Schemas["Accepted"];

/**
 * PB-1402: /invite#<token>. The token stays in the fragment, so neither the web server nor the API logs it; it is
 * sent only in request bodies. Sign-in keeps the fragment (deep links return to the full URL).
 */
export function Invite() {
  const {t} = useI18n();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [token] = useState(() => decodeURIComponent(location.hash.slice(1)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const preview = useQuery({
    queryKey: ["invitation", token],
    queryFn: () => api.post<Preview>("/invitations/preview", {token}),
    enabled: token.length >= 20,
    retry: false,
  });
  const invalid = preview.error instanceof ApiError && preview.error.status === 404;
  const p = preview.data;
  const accept = async () => {
    setBusy(true);
    setError("");
    try {
      const done = await api.post<Accepted>("/invitations/accept", {token});
      await qc.invalidateQueries({queryKey: keys.workspaces});
      toast(t("invite.accepted", {workspace: p?.workspace ?? ""}), "success");
      navigate(paths.workspace(done.workspace_id), {replace: true});
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <div className="app">
      <Page title={t("invite.title")}>
        {token.length < 20 && <EmptyState title={t("invite.title")}>{t("invite.missing")}</EmptyState>}
        {preview.isLoading && (
          <>
            <p className="meta" role="status">
              {t("invite.checking")}
            </p>
            <Skeleton lines={2} />
          </>
        )}
        {invalid && <EmptyState title={t("invite.title")}>{t("invite.invalid")}</EmptyState>}
        {preview.error && !invalid && <p role="alert">{errorText(preview.error)}</p>}
        {p && p.member && (
          <EmptyState title={p.workspace}>
            <p>{t("invite.already", {workspace: p.workspace})}</p>
            <Link className="btn btn-primary" to="/">
              {t("invite.open", {workspace: p.workspace})}
            </Link>
          </EmptyState>
        )}
        {p && !p.member && (
          <section className="section invite-card">
            <p className="lead">
              {t("invite.intro", {workspace: p.workspace, role: t(`role.${p.role}` as MessageKey)})}
            </p>
            {p.label && <p className="meta">{t("invite.forLabel", {label: p.label})}</p>}
            <p className="meta">{t(`members.roleHelp.${p.role}` as MessageKey)}</p>
            {error && <p role="alert">{error}</p>}
            <Button variant="primary" icon={Check} busy={busy} onClick={accept}>
              {t("invite.accept")}
            </Button>
          </section>
        )}
      </Page>
    </div>
  );
}
