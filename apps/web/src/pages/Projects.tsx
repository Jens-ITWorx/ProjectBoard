import {useState} from "react";
import {Link, useNavigate, useSearchParams} from "react-router";
import {Archive, Plus} from "lucide-react";
import {ApiError} from "../api/client";
import {errorText, keys, useAction, useApi} from "../api/react";
import {KEY_PATTERN, suggestKey} from "../projectKey";
import {usePortfolio, type Project, type Stats} from "../api/queries";
import {useI18n} from "../i18n";
import {projectMark, splitProjects} from "../projectOrder";
import {paths} from "../routes";
import {useFavorites} from "../shell/Favorite";
import {useShell} from "../shell/Layout";
import {Page} from "../shell/Page";
import {Button, Dialog, EmptyState, Input, LoadError, Select, Skeleton} from "../ui";
import {ProjectCard, idle, risk} from "./ProjectCard";

/** Searching and sorting only help once there are more projects than you can see at a glance. */
const MANY = 8;
const GROUPS = ["all", "favorites", "risk", "idle", "open", "empty", "active", "paused"] as const;

/** Every project as a card with its board in miniature (PB-1701), and the only place to create one. */
export function Projects() {
  const {t, lang} = useI18n();
  const {wid, projects, projectsLoaded, workspace, color} = useShell();
  const [creating, setCreating] = useState(false);
  const [query, setQuery] = useState("");
  const [compact, setCompact] = useState(false);
  const [sort, setSort] = useState("favorites");
  const [archive, setArchive] = useState(false);
  const portfolio = usePortfolio(wid);
  const favorites = new Set(
    useFavorites(wid)
      .filter(x => x.kind === "project")
      .map(x => x.id),
  );
  const writable = !!workspace && workspace.role !== "viewer";
  const stats = new Map(portfolio.data?.map(row => [row.id, row]));
  const archived = projects.filter(p => p.status === "archived").length;
  const progress = (r?: Stats) => (r?.total ? r.done / r.total : -1);
  const [params, setParams] = useSearchParams();
  const group = GROUPS.find(x => x === params.get("filter")) ?? "all";
  const term = query.trim().toLocaleLowerCase(lang);
  const rows = projects
    .filter(p => archive || p.status !== "archived")
    .filter(p => {
      const r = stats.get(p.id);
      switch (group) {
        case "all":
          return true;
        case "favorites":
          return favorites.has(p.id);
        case "risk":
          return p.status !== "archived" && risk(r) > 0;
        case "idle":
          return p.status !== "archived" && idle(r);
        case "open":
          return r && r.total > r.done;
        case "empty":
          return r?.total === 0;
        default:
          return p.status === group;
      }
    })
    .filter(p => [p.name, p.key].some(v => v.toLocaleLowerCase(lang).includes(term)))
    .sort((a, b) => {
      const [x, y] = [stats.get(a.id), stats.get(b.id)];
      return (
        Number(a.status === "archived") - Number(b.status === "archived") ||
        (sort === "favorites"
          ? Number(favorites.has(b.id)) - Number(favorites.has(a.id))
          : sort === "activity"
            ? (y?.last_activity ?? "").localeCompare(x?.last_activity ?? "")
            : sort === "attention"
              ? risk(y) - risk(x)
              : sort === "progress"
                ? progress(y) - progress(x)
                : sort === "status"
                  ? a.status.localeCompare(b.status)
                  : 0) ||
        a.name.localeCompare(b.name, lang)
      );
    });
  // Many projects without tasks (imported from a Git server, say) are names, not boards: they get a small tile.
  const empty = new Set(
    portfolio.data && splitProjects(projects, {stats: portfolio.data, favorites, lang}).rest.map(p => p.id),
  );
  const tiles = rows.filter(p => empty.has(p.id));
  const search = t("projects.search");
  const first = projectsLoaded && !projects.length;

  return (
    <Page
      title={t("projects.title")}
      actions={
        writable &&
        projects.length > 0 && (
          <Button icon={Plus} onClick={() => setCreating(true)}>
            {t("projects.newProject")}
          </Button>
        )
      }
    >
      {!projectsLoaded && <Skeleton lines={3} height={150} />}
      {first && !writable && <EmptyState title={t("overview.noProjects")} />}
      {first && writable && (
        <section className="first-project">
          <h2>{t("projects.newProject")}</h2>
          <p className="muted">{t("project.newHint")}</p>
          <NewProject />
        </section>
      )}
      {projects.length > 0 && (
        <div className="form-row gallery-tools">
          {projects.length > MANY && (
            <Input
              type="search"
              label={search}
              hideLabel
              placeholder={search}
              value={query}
              onChange={e => setQuery(e.target.value)}
            />
          )}
          <Select
            label={t("projects.filter")}
            hideLabel
            value={group}
            onChange={e => setParams(e.target.value === "all" ? {} : {filter: e.target.value}, {replace: true})}
          >
            {GROUPS.map(v => (
              <option key={v} value={v}>
                {t(`projects.groups.${v}`)}
              </option>
            ))}
          </Select>
          <Select label={t("table.sort")} hideLabel value={sort} onChange={e => setSort(e.target.value)}>
            <option value="favorites">{t("projects.sortFavorites")}</option>
            <option value="name">{t("projects.sortName")}</option>
            <option value="activity">{t("projects.sortActivity")}</option>
            <option value="attention">{t("projects.sortAttention")}</option>
            <option value="progress">{t("projects.sortProgress")}</option>
            <option value="status">{t("table.status")}</option>
          </Select>
          <Button aria-pressed={compact} onClick={() => setCompact(!compact)}>
            {t("projects.compactList")}
          </Button>
        </div>
      )}
      <LoadError
        error={errorText(portfolio.error)}
        busy={portfolio.isFetching}
        onRetry={() => void portfolio.refetch()}
      />
      {(term || group !== "all") && portfolio.isSuccess && !rows.length && <p role="status">{t("projects.noMatch")}</p>}
      <div className={compact ? "gallery dense-projects" : "gallery"}>
        {rows
          .filter(p => !empty.has(p.id))
          .map(p => (
            <ProjectCard key={p.id} project={p} stats={stats.get(p.id)} />
          ))}
      </div>
      {tiles.length > 0 && (
        <details className="tiles" key={term || group} open={!!term || group !== "all" || tiles.length === rows.length}>
          <summary>
            {t("project.empty")} <span className="num muted">{tiles.length}</span>
          </summary>
          <div>
            {tiles.map(p => (
              <Link key={p.id} className="tile" to={paths.project(wid, p.id)} title={p.name}>
                <span className={"project-chip " + color(p.id)} aria-hidden>
                  {projectMark(p)}
                </span>
                <span className="side-label">{p.name}</span>
              </Link>
            ))}
          </div>
        </details>
      )}
      {archived > 0 && (
        <p className="gallery-more">
          <Button variant="ghost" icon={Archive} aria-expanded={archive} onClick={() => setArchive(!archive)}>
            {archive ? t("project.archivedHide") : t("project.archivedShow", {count: archived})}
          </Button>
        </p>
      )}
      {creating && (
        <Dialog title={t("projects.newProject")} onClose={() => setCreating(false)}>
          <p className="muted">{t("project.newHint")}</p>
          <NewProject />
        </Dialog>
      )}
    </Page>
  );
}

function NewProject() {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const navigate = useNavigate();
  const {wid, projects} = useShell();
  const [name, setName] = useState("");
  const [typedKey, setTypedKey] = useState<string | null>(null);
  // PB-1414: the key follows the name until you type your own; leaving it empty lets the server choose.
  const taken = projects.map(p => p.key);
  const key = typedKey ?? (name.trim() ? suggestKey(name, taken) : "");
  const conflict = action.error instanceof ApiError && action.error.status === 409;
  const keyError = !key
    ? undefined
    : !KEY_PATTERN.test(key)
      ? t("projects.keyInvalid")
      : taken.includes(key) || conflict
        ? t("projects.keyTaken", {key})
        : undefined;
  return (
    <form
      className="stack project-form"
      noValidate
      onSubmit={e => {
        e.preventDefault();
        if (keyError || !name.trim()) return;
        void action.run(async () => {
          const created = await api.post<Project>("/workspaces/" + wid + "/projects", {
            name: name.trim(),
            ...(key ? {key} : {}),
          });
          navigate(created?.id ? paths.project(wid, created.id) : paths.section(wid, "projects"));
        }, keys.workspace(wid));
      }}
    >
      {action.error && !conflict && <p role="alert">{errorText(action.error)}</p>}
      <div className="project-fields">
        <Input
          data-autofocus
          label={t("projects.name")}
          required
          maxLength={200}
          value={name}
          onChange={e => setName(e.target.value)}
        />
        <Input
          label={t("projects.key")}
          hint={t("projects.keyHint", {example: `${key || "WEB"}-0001`})}
          error={keyError}
          maxLength={12}
          autoCapitalize="characters"
          spellCheck={false}
          value={key}
          onChange={e => {
            action.reset();
            setTypedKey(e.target.value.toUpperCase().replace(/\s/g, ""));
          }}
        />
      </div>
      <p className="actions">
        <Button type="submit" variant="primary" icon={Plus} busy={action.busy} disabled={!name.trim() || !!keyError}>
          {t("projects.create")}
        </Button>
      </p>
    </form>
  );
}
