import type {MessageKey} from "./i18n/core";

// URL structure and navigation model (PB-1701). Every screen has a URL, so refresh, back and deep links work.
//   /                                   pick (or reopen the last) workspace
//   /w/:wid                             Today: what needs attention, and every project
//   /w/:wid/board                       all projects on one board (?project= ?q= ?who= ?only= ?status=, ?task= opens a task)
//   /w/:wid/projects                    every project
//   /w/:wid/settings/:tab               appearance, members, templates, account
//   /w/:wid/p/:pid                      the project's board; ?view=plan is its timeline, ?view=table its table
//   /w/:wid/p/:pid/t/:tid               the same view with a task open
//   /w/:wid/p/:pid/settings/:tab        general, connections (repositories, integrations, agents), quality, repeat, transfer
// Pages that used to stand on their own still have their old address: see `legacyPath`.

export type Mode = "all" | "inbox" | "mine" | "focus";
export const workspaceTabs = ["appearance", "members", "templates", "account"] as const;
export type WorkspaceTab = (typeof workspaceTabs)[number];
export const projectTabs = ["general", "connections", "quality", "repeat", "transfer"] as const;
export type ProjectTab = (typeof projectTabs)[number];
export const projectViews = ["board", "plan", "table"] as const;
export type ProjectView = (typeof projectViews)[number];

export const paths = {
  workspace: (wid: string) => `/w/${wid}`,
  section: (wid: string, section: string) => `/w/${wid}/${section}`,
  settings: (wid: string, tab: WorkspaceTab = "appearance") => `/w/${wid}/settings/${tab}`,
  project: (wid: string, pid: string, view: ProjectView = "board") =>
    `/w/${wid}/p/${pid}${view === "board" ? "" : "?view=" + view}`,
  activity: (wid: string, pid: string) => `/w/${wid}/p/${pid}?panel=activity`,
  projectSettings: (wid: string, pid: string, tab: ProjectTab = "general") => `/w/${wid}/p/${pid}/settings/${tab}`,
  task: (wid: string, pid: string, tid: string) => `/w/${wid}/p/${pid}/t/${tid}`,
  verifyTask: (wid: string, pid: string, tid: string) => `/w/${wid}/p/${pid}/settings/quality/t/${tid}`,
};

/** Return only to this app's local routes after an OIDC redirect.
 * Keep deep-link state intact but do not let an invalid stored target break
 * sign-in when replacing the history entry. Membership is still API-checked.
 */
export function signInReturn(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/")) return "/";
  const here = new URL("https://projectboard.invalid/");
  try {
    const target = new URL(value, here);
    if (target.origin !== here.origin) return "/";
    const rawPath = value.split(/[?#]/u, 1)[0];
    if (rawPath !== target.pathname || !/^\/(?:invite\/?|w\/[^/]+(?:\/[^/]+)*\/?)?$/u.test(target.pathname)) return "/";
    if (target.searchParams.has("code") || target.searchParams.has("error")) return "/";
    return target.pathname + target.search + target.hash;
  } catch {
    return "/";
  }
}

/** Owners and admins may change settings that affect the whole project or workspace; the server checks it again. */
export const isManager = (role?: string | null) => role === "owner" || role === "admin";

/** Where a page from before PB-1701 went, so bookmarks, notifications and links in chats keep working. */
export function legacyPath(wid: string, section: string, pid?: string, tid?: string): string {
  if (!pid) {
    const moved: Record<string, string> = {
      inbox: paths.section(wid, "board"),
      focus: paths.workspace(wid),
      mine: paths.section(wid, "board") + "?who=me",
      portfolio: paths.section(wid, "projects"),
      templates: paths.settings(wid, "templates"),
    };
    return moved[section] ?? paths.workspace(wid);
  }
  if (section === "verification" && tid) return paths.verifyTask(wid, pid, tid);
  const moved: Record<string, string> = {
    roadmap: paths.project(wid, pid, "plan"),
    activity: paths.activity(wid, pid),
    verification: paths.projectSettings(wid, pid, "quality"),
    repositories: paths.projectSettings(wid, pid, "connections"),
    integrations: paths.projectSettings(wid, pid, "connections"),
    agents: paths.projectSettings(wid, pid, "connections"),
  };
  return moved[section] ?? paths.project(wid, pid);
}

// Labels are message keys; the shell and the command palette translate them.
export type NavItem = {
  id: string;
  label: MessageKey;
  scope: "workspace" | "project";
  to: (wid: string, pid: string) => string;
};

const item = (scope: NavItem["scope"], id: string, label: MessageKey, to: NavItem["to"]): NavItem => ({
  id,
  label,
  scope,
  to,
});

/** The three places people work in. Everything else belongs to a project or to settings. */
export const mainNav: NavItem[] = [
  item("workspace", "today", "shell.today", wid => paths.workspace(wid)),
  item("workspace", "board", "shell.board", wid => paths.section(wid, "board")),
  item("workspace", "projects", "shell.projects", wid => paths.section(wid, "projects")),
];

/** Every page the command palette can open. */
export const navItems: NavItem[] = [
  ...mainNav,
  item("workspace", "work", "planning.mine", wid => paths.section(wid, "work")),
  item("workspace", "settings", "shell.workspaceSettings", wid => paths.settings(wid)),
  item("workspace", "members", "settings.members", wid => paths.settings(wid, "members")),
  item("workspace", "templates", "nav.templates", wid => paths.settings(wid, "templates")),
  item("project", "plan", "project.plan", (wid, pid) => paths.project(wid, pid, "plan")),
  item("project", "table", "project.table", (wid, pid) => paths.project(wid, pid, "table")),
  item("project", "activity", "project.activity", (wid, pid) => paths.activity(wid, pid)),
  item("project", "project-settings", "project.settings", (wid, pid) => paths.projectSettings(wid, pid)),
  item("project", "connections", "project.tabConnections", (wid, pid) =>
    paths.projectSettings(wid, pid, "connections"),
  ),
  item("project", "quality", "nav.verification", (wid, pid) => paths.projectSettings(wid, pid, "quality")),
];

/** Project colours (the pc-N classes in tokens.css): chosen by key, so a project keeps its colour everywhere. */
const COLORS = 8;
export function projectColors(projects: {id: string; key: string}[]): Map<string, string> {
  const out = new Map<string, string>();
  let used = new Set<number>();
  for (const p of [...projects].sort((a, b) => a.key.localeCompare(b.key))) {
    if (used.size === COLORS) used = new Set();
    let n = [...p.key].reduce((sum, c) => (sum * 31 + c.charCodeAt(0)) >>> 0, 7) % COLORS;
    while (used.has(n)) n = (n + 1) % COLORS;
    used.add(n);
    out.set(p.id, "pc-" + n);
  }
  return out;
}

// "Remember last used": ids only, never tokens or content.
type KeyValueStore = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;
const PREFIX = "pb:";
const store = (s?: KeyValueStore): KeyValueStore | null =>
  s ?? (typeof localStorage === "undefined" ? null : localStorage);

export const lastUsed = {
  workspace: (s?: KeyValueStore) => store(s)?.getItem(PREFIX + "workspace") ?? null,
  setWorkspace: (wid: string, s?: KeyValueStore) => store(s)?.setItem(PREFIX + "workspace", wid),
  project: (wid: string, s?: KeyValueStore) => store(s)?.getItem(PREFIX + "project:" + wid) ?? null,
  setProject: (wid: string, pid: string, s?: KeyValueStore) => store(s)?.setItem(PREFIX + "project:" + wid, pid),
  clear: (s?: KeyValueStore) => {
    const target = store(s);
    if (!target) return;
    const remove: string[] = [];
    for (let i = 0; i < target.length; i++) {
      const key = target.key(i);
      if (key?.startsWith(PREFIX)) remove.push(key);
    }
    remove.forEach(k => target.removeItem(k));
  },
};

/** PB-1303: recently opened items per workspace for the command palette. Ids only; titles are looked up live. */
export type RecentItem = {kind: "project" | "task" | "page"; id: string; pid?: string};
const RECENT_MAX = 6;
export const recent = {
  list: (wid: string, s?: KeyValueStore): RecentItem[] => {
    try {
      const raw = JSON.parse(store(s)?.getItem(PREFIX + "recent:" + wid) ?? "[]");
      return Array.isArray(raw)
        ? raw.filter(
            (x): x is RecentItem => !!x && ["project", "task", "page"].includes(x.kind) && typeof x.id === "string",
          )
        : [];
    } catch {
      return [];
    }
  },
  add: (wid: string, item: RecentItem, s?: KeyValueStore) => {
    const next = [item, ...recent.list(wid, s).filter(x => !(x.kind === item.kind && x.id === item.id))];
    store(s)?.setItem(PREFIX + "recent:" + wid, JSON.stringify(next.slice(0, RECENT_MAX)));
  },
};
