import {Link, Navigate} from "react-router";
import {useQuery} from "@tanstack/react-query";
import {errorText, useApi} from "../api/react";
import {useWorkspaces, type Schemas} from "../api/queries";
import {useI18n} from "../i18n";
import {lastUsed, paths} from "../routes";
import {Page} from "../shell/Page";
import {RoleLabel} from "./RoleLabel";
import {EmptyState, Skeleton} from "../ui";

/** "/": reopen the last used workspace, or the only one, or let the user choose. */
export function Home() {
  const {t} = useI18n();
  const workspaces = useWorkspaces();
  const api = useApi();
  // PB-1402: without a membership, show the account ID an owner needs to add this person.
  const me = useQuery({
    queryKey: ["me"],
    queryFn: ({signal}) => api.get<Schemas["Me"]>("/me", signal),
    enabled: workspaces.data?.length === 0,
    staleTime: Infinity,
  });
  const rows = workspaces.data;
  const last = lastUsed.workspace();
  if (rows?.length === 1) return <Navigate to={paths.workspace(rows[0].id)} replace />;
  if (rows && last && rows.some(w => w.id === last)) return <Navigate to={paths.workspace(last)} replace />;
  const error = errorText(workspaces.error);
  // PB-1416: while loading, nothing says "choose": most people have one workspace and go straight to it.
  if (workspaces.isPending)
    return (
      <div className="app" aria-busy>
        <p className="sr-only" role="status">
          {t("common.loading")}
        </p>
        <Skeleton lines={2} />
      </div>
    );
  return (
    <div className="app">
      <Page title={t("app.chooseWorkspace")}>
        {error && <p role="alert">{error}</p>}
        {rows?.length === 0 && (
          <EmptyState title={t("app.chooseWorkspace")}>
            {t("app.noMemberships", {subject: me.data?.subject ?? "…"})}
          </EmptyState>
        )}
        {!!rows?.length && (
          <ul className="list">
            {rows.map(w => (
              <li key={w.id}>
                <Link className="row-link grow" to={paths.workspace(w.id)}>
                  {w.name}
                </Link>
                <RoleLabel role={w.role} />
              </li>
            ))}
          </ul>
        )}
      </Page>
    </div>
  );
}
