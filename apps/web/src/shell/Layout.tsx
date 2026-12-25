import {lazy, Suspense, useEffect, useMemo, useReducer, useRef, useState} from "react";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {Link, Outlet, matchPath, useLocation, useNavigate, useOutletContext, useParams} from "react-router";
import {
  Bell,
  Columns3,
  LayoutGrid,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings as SettingsIcon,
  Star,
  Sun,
  type LucideIcon,
} from "lucide-react";
import {FavoritesProvider, useFavorites} from "./Favorite";
import {Button, Drawer, EmptyState, LoadError, OfflineBanner} from "../ui";
import {Mark} from "../ui/Logo";
import {Popover} from "../ui/Popover";
import {ThemeButton} from "../SignIn";
import {useI18n} from "../i18n";
import {InstallApp} from "../InstallApp";
import {ApiError} from "../api/client";
import {errorText, keys, useApi} from "../api/react";
import {
  usePortfolio,
  useProfileSync,
  useProjects,
  useWorkspaces,
  type Project,
  type Schemas,
  type Workspace,
} from "../api/queries";
import {recent, lastUsed, mainNav, paths, projectColors} from "../routes";
import {initials} from "../pages/boardModel";
import {projectMark, splitProjects} from "../projectOrder";
import {Palette} from "./Palette";

// Only needed once someone clicks them, so they do not hold up the start; they load as soon as the page is quiet.
// Not the palette: people type right after Ctrl+K, and what they type before it is there would be lost.
const loadTools = () => import("./Tools");
const Capture = lazy(async () => ({default: (await loadTools()).Capture}));
const Stars = lazy(async () => ({default: (await loadTools()).Stars}));
const NewsFeed = lazy(async () => ({default: (await loadTools()).NewsFeed}));

export type Shell = {
  account: string;
  wid: string;
  pid: string | null;
  workspace: Workspace | undefined;
  projects: Project[];
  projectsLoaded: boolean;
  /** The workspace or project list failed: the shell shows that error (with a retry) once, pages need not repeat it. */
  loadFailed: boolean;
  /** The project's colour as a class name (PB-1701). */
  color: (pid: string) => string;
};
export const useShell = () => useOutletContext<Shell>();

const navIcons: Record<string, LucideIcon> = {today: Sun, board: Columns3, projects: LayoutGrid};

function stored(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/** Most projects the menu lists; the rest is one click away. */
const MENU = 14;

/** Favourite projects first, then by name; with many projects only those you work in. */
function ProjectLinks({shell, onNavigate}: {shell: Shell; onNavigate?: () => void}) {
  const {t, lang} = useI18n();
  const {wid, pid, projects, color} = shell;
  const {pathname} = useLocation();
  const favorites = new Set(
    useFavorites(wid)
      .filter(x => x.kind === "project")
      .map(x => x.id),
  );
  const portfolio = usePortfolio(wid);
  const {main, rest} = splitProjects(projects, {stats: portfolio.data, favorites, lang, keep: pid});
  // The project you are in is always there, even when the menu would run out of room.
  const rows = main.filter((p, i) => i < (onNavigate ? 5 : MENU) || p.id === pid);
  const hidden = rest.length + main.length - rows.length;
  if (!rows.length) return null;
  return (
    <nav className="side-projects" aria-label={t("shell.projectList")}>
      {rows.map(p => {
        const here = pathname.startsWith(paths.project(wid, p.id));
        return (
          <Link
            key={p.id}
            to={paths.project(wid, p.id)}
            className="side-link"
            aria-current={here ? "page" : undefined}
            title={p.name}
            onClick={onNavigate}
          >
            <span className={"project-chip " + color(p.id)} aria-hidden>
              {projectMark(p)}
            </span>
            <span className="side-label">{p.name}</span>
          </Link>
        );
      })}
      {hidden > 0 && (
        <Link className="side-link side-all" to={paths.section(wid, "projects")} onClick={onNavigate}>
          <span className="side-label">{t("project.all", {count: main.length + rest.length})}</span>
        </Link>
      )}
    </nav>
  );
}

export function WorkspaceLayout({user, account, onSignOut}: {user: string; account: string; onSignOut: () => void}) {
  const {wid = ""} = useParams();
  const navigate = useNavigate();
  const {pathname} = useLocation();
  const routePid = matchPath("/w/:wid/p/:pid/*", pathname)?.params.pid ?? null;
  const api = useApi();
  const previousProject = useRef<string | null>(null);
  useEffect(() => {
    const current = routePid && `${wid}/${routePid}`;
    const entered = previousProject.current !== current;
    previousProject.current = current;
    if (!routePid) return;
    const tid = matchPath("/w/:wid/p/:pid/t/:tid", pathname)?.params.tid;
    try {
      if (entered) recent.add(wid, {kind: "project", id: routePid});
      if (tid) recent.add(wid, {kind: "task", id: tid, pid: routePid});
    } catch {
      /* Storage is optional. */
    }
  }, [routePid, pathname, wid]);
  const workspaces = useWorkspaces();
  const projects = useProjects(wid);
  useProfileSync();
  // Read on every render so a workspace switch picks up that workspace's last project; bump re-renders after a change.
  const [, bump] = useReducer((n: number) => n + 1, 0);
  const remembered = lastUsed.project(wid);
  const [palette, setPalette] = useState(false);
  const [more, setMore] = useState(false);
  const [tool, setTool] = useState<"stars" | "news" | "capture" | null>(null);
  const [captured, setCaptured] = useState("");
  const [folded, fold] = useState(() => stored("pref:folded") === "yes");
  const {t, lang} = useI18n();
  const queryClient = useQueryClient();
  const news = useQuery({
    queryKey: keys.workspace(wid, "notifications", "any"),
    queryFn: async ({signal}) =>
      (await api.get<Schemas["WorkspaceNotifications"]>("/workspaces/" + wid + "/notifications", signal)).events
        .length > 0,
    refetchInterval: 120_000,
  });

  const figures = usePortfolio(wid).data;
  // Projects with work in them first, so pickers and the palette do not open on an arbitrary empty one.
  const projectList = useMemo(() => {
    const all = projects.data ?? [];
    const {main, rest} = splitProjects(all, {stats: figures, favorites: new Set(), lang});
    return [...main, ...rest, ...all.filter(p => p.status === "archived")];
  }, [projects.data, figures, lang]);
  const colors = useMemo(() => projectColors(projectList), [projectList]);
  const exists = (id: string | null) => !!id && projectList.some(p => p.id === id);
  // Current project: the one in the URL (unless it turns out not to exist), else the last used one if it still exists.
  const routeKnown = !!routePid && (!projects.isSuccess || exists(routePid));
  const pid = routeKnown ? routePid : exists(remembered) ? remembered : null;
  const workspace = workspaces.data?.find(w => w.id === wid);
  const canWrite = !!workspace && workspace.role !== "viewer";

  useEffect(() => {
    lastUsed.setWorkspace(wid);
  }, [wid]);
  const rememberRoute = routePid && exists(routePid) ? routePid : null;
  useEffect(() => {
    if (!rememberRoute) return;
    lastUsed.setProject(wid, rememberRoute);
    bump();
  }, [wid, rememberRoute]);
  useEffect(() => {
    const listener = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette(v => !v);
      }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => void loadTools().catch(() => {}), 1500);
    return () => clearTimeout(timer);
  }, []);

  if (workspaces.data && !workspace) {
    return (
      <div className="plain-page">
        <EmptyState title={t("app.workspaceNotFound")} action={{to: "/", label: t("app.chooseWorkspaceAction")}}>
          {t("app.workspaceNotFoundHint")}
        </EmptyState>
      </div>
    );
  }

  const error = errorText(workspaces.error, projects.error);
  // A transient refresh of a known project must not unmount the active task pane.
  // Never reuse this fallback for an unresolved route or an access refusal.
  const keepProjectOpen =
    workspaces.isSuccess &&
    !!workspace &&
    exists(routePid) &&
    projects.error instanceof ApiError &&
    (projects.error.status === 0 || projects.error.status >= 500);
  const shell: Shell = {
    account,
    wid,
    pid,
    workspace,
    projects: projectList,
    projectsLoaded: projects.isSuccess || keepProjectOpen,
    loadFailed: !!error,
    color: id => colors.get(id) ?? "pc-0",
  };

  // A choice only exists with more than one workspace; with one, its name is just a name.
  const workspaceName =
    (workspaces.data?.length ?? 0) > 1 ? (
      <select
        className="workspace-select"
        aria-label={t("app.workspace")}
        value={wid}
        onChange={e => navigate(paths.workspace(e.target.value))}
      >
        {workspaces.data!.map(w => (
          <option key={w.id} value={w.id}>
            {w.name}
          </option>
        ))}
      </select>
    ) : (
      <span className="workspace-name">{workspace?.name === "ProjectBoard" ? null : workspace?.name}</span>
    );
  const active = (id: string) => {
    if (id === "today") return pathname === paths.workspace(wid);
    if (id === "projects") return pathname === paths.section(wid, "projects");
    return pathname === paths.section(wid, id);
  };
  const open = (next: "stars" | "news" | "capture") => () => {
    setMore(false);
    setTool(next);
  };
  const workLink = (
    <Link
      className="side-link"
      to={paths.section(wid, "work")}
      title={t("planning.mine")}
      aria-current={active("work") ? "page" : undefined}
      onClick={() => setMore(false)}
    >
      <Star size={18} aria-hidden />
      <span className="side-label">{t("planning.mine")}</span>
    </Link>
  );
  const newsLabel = t(news.data ? "shell.unreadNotifications" : "shell.notifications");
  const newsIcon = (
    <span className="with-dot">
      <Bell size={16} aria-hidden />
      {news.data && <span className="dot" />}
    </span>
  );
  const account_ = (close?: () => void) => (
    <div className="account-panel">
      <div className="account-who">
        <span className="avatar">{initials(user)}</span>
        <div>
          <strong>{user}</strong>
          <span className="meta">{workspace && t(`role.${workspace.role}` as never)}</span>
        </div>
      </div>
      <Link className="side-link" to={paths.settings(wid)} onClick={() => (close?.(), setMore(false))}>
        <SettingsIcon size={16} aria-hidden /> {t("shell.settings")}
      </Link>
      <InstallApp />
      <button type="button" className="side-link" onClick={onSignOut}>
        <LogOut size={16} aria-hidden /> {t("app.signOut")}
      </button>
    </div>
  );
  const tools = {wid, pid, projects: projectList, close: () => (setTool(null), setCaptured(""))};
  const foldLabel = t(folded ? "shell.unfold" : "shell.fold");

  return (
    <FavoritesProvider key={JSON.stringify([account, wid])} account={account} wid={wid}>
      <div className={folded ? "app folded" : "app"}>
        {/* PB-1416: one Tab and Enter skip the menu. */}
        <a
          className="skip-link"
          href="#content"
          onClick={e => {
            e.preventDefault();
            document.getElementById("content")?.focus();
          }}
        >
          {t("app.skipToContent")}
        </a>
        <header className="side on-rail">
          <div className="side-brand">
            <Link to={paths.workspace(wid)} className="wordmark" aria-label="ProjectBoard">
              <Mark size={26} tile={false} />
              <strong className="side-label">ProjectBoard</strong>
            </Link>
            {workspaceName}
          </div>
          <div className="side-actions">
            {canWrite && (
              <Button
                className="capture-button"
                variant="primary"
                icon={Plus}
                disabled={!projects.isSuccess}
                title={t("palette.newTask")}
                aria-label={t("palette.newTask")}
                onClick={open("capture")}
              >
                <span className="side-label">{t("palette.newTask")}</span>
              </Button>
            )}
            <Button
              className="search-button"
              icon={Search}
              title={t("app.search") + " (Ctrl K)"}
              onClick={() => setPalette(true)}
            >
              <span className="side-label">{t("app.search")}</span>
              <kbd className="side-label">Ctrl K</kbd>
            </Button>
          </div>
          <nav className="side-nav" aria-label={t("app.mainNav")}>
            {mainNav.map(item => {
              const Icon = navIcons[item.id];
              return (
                <Link
                  key={item.id}
                  to={item.to(wid, "")}
                  className="side-link"
                  title={t(item.label)}
                  aria-current={active(item.id) ? "page" : undefined}
                >
                  <Icon size={18} aria-hidden />
                  <span className="side-label">{t(item.label)}</span>
                </Link>
              );
            })}
          </nav>
          <div className="side-nav">{workLink}</div>
          <ProjectLinks shell={shell} />
          <div className="side-foot">
            <Popover
              // Voice control says what it sees: the initials are part of the name.
              label={`${t("shell.account", {name: user})}, ${initials(user)}`}
              title={user}
              className="account-button"
              content={close => account_(close)}
            >
              <span className="avatar">{initials(user)}</span>
            </Popover>
            <Button
              variant="ghost"
              aria-label={newsLabel}
              title={newsLabel}
              className="btn-icon"
              onClick={open("news")}
            >
              {newsIcon}
            </Button>
            <Button
              variant="ghost"
              icon={Star}
              aria-label={t("shell.favorites")}
              title={t("shell.favorites")}
              onClick={open("stars")}
            />
            <ThemeButton />
            <Button
              variant="ghost"
              className="fold-button"
              icon={folded ? PanelLeftOpen : PanelLeftClose}
              aria-label={foldLabel}
              title={foldLabel}
              aria-expanded={!folded}
              onClick={() => {
                fold(!folded);
                try {
                  localStorage.setItem("pref:folded", folded ? "no" : "yes");
                } catch {
                  /* session only */
                }
              }}
            />
          </div>
        </header>
        <div className="sheet">
          <main className="content" id="content" tabIndex={-1}>
            <OfflineBanner />
            {/* One error for the shell's data, with a retry that reloads everything on screen. */}
            <LoadError
              error={error}
              busy={workspaces.isFetching || projects.isFetching}
              onRetry={() => void queryClient.refetchQueries({type: "active"})}
            />
            <Outlet key={routePid ?? wid} context={shell} />
          </main>
        </div>
        <nav aria-label={t("app.bottomNav")} className="bottom-nav on-rail">
          {mainNav.map(item => {
            const Icon = navIcons[item.id];
            return (
              <Link
                key={item.id}
                to={item.to(wid, "")}
                className="bottom-link"
                aria-current={active(item.id) ? "page" : undefined}
              >
                <Icon size={20} aria-hidden />
                <span>{t(item.label)}</span>
              </Link>
            );
          })}
          <button type="button" className="bottom-link" aria-haspopup="dialog" onClick={() => setMore(true)}>
            <span className="with-dot">
              <Menu size={20} aria-hidden />
              {news.data && <span className="dot" />}
            </span>
            <span>{t("app.more")}</span>
          </button>
        </nav>
        {more && (
          <Drawer title={t("app.more")} onClose={() => setMore(false)}>
            <div className="more-sheet">
              {workLink}

              <div className="more-tools">
                <Button variant="ghost" aria-label={newsLabel} onClick={open("news")}>
                  {newsIcon} {t("shell.notifications")}
                </Button>
                <Button variant="ghost" icon={Star} onClick={open("stars")}>
                  {t("shell.favorites")}
                </Button>
                <ThemeButton label />
              </div>
              {account_()}
              <ProjectLinks shell={shell} onNavigate={() => setMore(false)} />
            </div>
          </Drawer>
        )}
        <Suspense>
          {tool === "capture" && canWrite && <Capture {...tools} account={account} initial={captured} />}
          {tool === "stars" && <Stars {...tools} />}
          {tool === "news" && <NewsFeed {...tools} />}
        </Suspense>
        {palette && (
          <Palette
            canWrite={canWrite}
            wid={wid}
            pid={pid}
            projects={projectList}
            onSwitchProject={next => navigate(paths.project(wid, next))}
            onNewTask={title => {
              setCaptured(title);
              setTool("capture");
            }}
            onClose={() => setPalette(false)}
          />
        )}
      </div>
    </FavoritesProvider>
  );
}
