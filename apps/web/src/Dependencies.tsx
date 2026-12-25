import {useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {Ban, CornerLeftUp, GitBranch} from "lucide-react";
import {Link} from "react-router";
import {errorText, keys, useApi} from "./api/react";
import {useI18n} from "./i18n";
import {paths} from "./routes";
import {Button, LoadError, Skeleton} from "./ui";
import type {Schemas} from "./api/queries";

const PAGE = 100;

/** Every task of the project that waits on something: a parent, prerequisites or a blocker. */
export function Dependencies({wid, pid}: {wid: string; pid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const [offset, setOffset] = useState(0);
  const page = useQuery({
    queryKey: keys.project(pid, "dependencies", offset),
    queryFn: ({signal}) => api.get<Schemas["DependencyPage"]>(`/projects/${pid}/dependencies?offset=${offset}`, signal),
  });
  const link = (x: Schemas["TaskLink"]) => (
    <Link to={paths.task(wid, pid, x.id)}>
      <span className="num">{x.key}</span> {x.title}
    </Link>
  );
  return (
    <section className="section" aria-labelledby="dependencies">
      <h2 id="dependencies">{t("dependencies.title")}</h2>
      <LoadError error={errorText(page.error)} busy={page.isFetching} onRetry={() => void page.refetch()} />
      {page.isPending && <Skeleton lines={2} />}
      {page.data?.tasks.length === 0 && <p className="muted">{t("dependencies.empty")}</p>}
      {!!page.data?.tasks.length && (
        <ul className="dash-list">
          {page.data.tasks.map(row => (
            <li key={row.task.id}>
              <strong>{link(row.task)}</strong>
              {row.parent && (
                <div className="dash-row meta">
                  <CornerLeftUp size={14} aria-hidden />
                  <span>{t("dependencies.parent")}</span> {link(row.parent)}
                </div>
              )}
              {row.prerequisites.length > 0 && (
                <div className="dash-row meta">
                  <GitBranch size={14} aria-hidden />
                  <span>{t("dependencies.waitsFor")}</span>
                  {row.prerequisites.map(x => (
                    <span key={x.id}>{link(x)}</span>
                  ))}
                </div>
              )}
              {row.blocker && (
                <div className="dash-row meta">
                  <Ban size={14} aria-hidden />
                  <span>{t("dependencies.blocker", {reason: row.blocker})}</span>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {(offset > 0 || page.data?.has_more) && (
        <p className="actions">
          <Button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("dependencies.previous")}
          </Button>
          <Button disabled={!page.data?.has_more} onClick={() => setOffset(offset + PAGE)}>
            {t("dependencies.next")}
          </Button>
        </p>
      )}
    </section>
  );
}
