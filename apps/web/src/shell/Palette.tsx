import {useEffect, useId, useMemo, useState, type KeyboardEvent} from "react";
import {useNavigate} from "react-router";
import {useQuery} from "@tanstack/react-query";
import {ArrowRightLeft, FileText, FolderKanban, GitBranch, History, LayoutGrid, Plus, ShieldCheck} from "lucide-react";
import type {LucideIcon} from "lucide-react";
import {errorText, keys, useApi, useDebounced} from "../api/react";
import type {Project, Schemas} from "../api/queries";
import {useI18n, type MessageKey} from "../i18n";
import {navItems, paths, recent, type NavItem, type RecentItem} from "../routes";
import {Dialog} from "../ui";

type Group = "exact" | "actions" | "recent" | "projects" | "tasks" | "evidence" | "repositories" | "pages";
type Entry = {key: string; group: Group; label: string; hint?: string; icon: LucideIcon; run: () => void};

const GROUPS: Group[] = ["exact", "actions", "recent", "projects", "tasks", "evidence", "repositories", "pages"];
// While searching, matches come first and the actions ("New task: …") last, so Enter opens the best match.
// PB-1406: a task whose key was typed ("WEB-0003", or "3" inside a project) comes before everything else.
const SEARCH_GROUPS: Group[] = ["exact", "projects", "tasks", "evidence", "repositories", "pages", "actions"];
/** A task number on its own ("3", "#3", "0003") is looked up in the current project. */
const isNumber = (s: string) => /^#?\d{1,9}$/.test(s);
const PROJECT_LIMIT = 8;

/**
 * Command palette (PB-1303): one combobox input with a grouped listbox. Arrow keys move the active option (wrapping),
 * Home/End jump, Enter runs it, Escape closes. Focus never leaves the input; the active option is announced through
 * aria-activedescendant.
 */
export function Palette({
  canWrite = true,
  wid,
  pid,
  projects,
  onSwitchProject,
  onNewTask,
  onClose,
}: {
  wid: string;
  pid: string | null;
  projects: Project[];
  onSwitchProject: (pid: string) => void;
  /** Opens the new-task dialog with the typed text as its title. */
  onNewTask: (title: string) => void;
  canWrite?: boolean;
  onClose: () => void;
}) {
  const api = useApi();
  const navigate = useNavigate();
  const {t} = useI18n();
  const listId = useId();
  const [search, setSearch] = useState("");
  const [active, setActive] = useState(0);
  const query = search.trim();
  const q = query.toLowerCase();
  const term = useDebounced(query, 200);
  const results = useQuery({
    queryKey: keys.workspace(wid, "search", term, pid),
    queryFn: ({signal}) =>
      api.get<Schemas["SearchHit"][]>(
        "/workspaces/" + wid + "/search?q=" + encodeURIComponent(term) + (pid ? "&project=" + pid : ""),
        signal,
      ),
    enabled: term.length >= 2 || (!!pid && isNumber(term)),
  });
  const recentItems = useMemo(() => recent.list(wid), [wid]);
  const ids = recentItems.filter(r => r.kind === "task").map(r => r.id);
  const taskList = useQuery({
    queryKey: keys.workspace(wid, "recent", ids),
    queryFn: ({signal}) =>
      api.get<Schemas["ShortcutOut"][]>(
        "/workspaces/" + wid + "/shortcuts?" + ids.map(id => "ids=" + encodeURIComponent(id)).join("&"),
        signal,
      ),
    enabled: !query && !!ids.length,
  });
  const project = projects.find(p => p.id === pid);

  const finish = (to: string, item?: RecentItem) => {
    if (item) recent.add(wid, item);
    navigate(to, item?.kind === "task" ? {state: {inApp: true}} : undefined);
    onClose();
  };
  const pageHref = (i: NavItem) => i.to(wid, pid ?? "");
  const matches = (text: string) => !q || text.toLowerCase().includes(q);

  const entries: Entry[] = [];
  // Actions
  if (canWrite && projects.some(p => p.status !== "archived")) {
    const label = query ? t("palette.newTaskNamed", {title: query}) : t("palette.newTask");
    entries.push({
      key: "action:new",
      group: "actions",
      label,
      hint: project?.name,
      icon: Plus,
      run: () => {
        onClose();
        onNewTask(query);
      },
    });
  }
  // Recent (empty query only)
  if (!query) {
    const tasks = new Map((taskList.data ?? []).map(task => [task.id, task]));
    for (const r of recentItems) {
      if (r.kind === "project") {
        const p = projects.find(x => x.id === r.id);
        if (p)
          entries.push({
            key: "recent:p:" + p.id,
            group: "recent",
            label: p.name,
            hint: t("palette.kind.project"),
            icon: FolderKanban,
            run: () => finish(paths.project(wid, p.id), r),
          });
      } else if (r.kind === "task" && r.pid) {
        const task = tasks.get(r.id);
        if (task)
          entries.push({
            key: "recent:t:" + task.id,
            group: "recent",
            label: `${task.key} · ${task.title}`,
            hint: t("palette.kind.task"),
            icon: FileText,
            run: () => finish(paths.task(wid, r.pid!, task.id), r),
          });
      } else if (r.kind === "page") {
        const item = navItems.find(i => i.id === r.id);
        if (item && (item.scope === "workspace" || pid))
          entries.push({
            key: "recent:n:" + item.id,
            group: "recent",
            label: t(item.label),
            hint: t("palette.pages"),
            icon: History,
            run: () => finish(pageHref(item), r),
          });
      }
    }
  }
  // Projects
  projects
    .filter(p => p.id !== pid && (matches(p.name) || matches(p.key)))
    .slice(0, PROJECT_LIMIT)
    .forEach(p =>
      entries.push({
        key: "project:" + p.id,
        group: "projects",
        label: t("palette.switchTo", {name: p.name}),
        hint: p.key,
        icon: ArrowRightLeft,
        run: () => {
          recent.add(wid, {kind: "project", id: p.id});
          onSwitchProject(p.id);
          onClose();
        },
      }),
    );
  // Search results (projects come from the list above).
  if ((query.length >= 2 || (pid && isNumber(query))) && term === query) {
    for (const r of results.data ?? []) {
      if (r.kind === "task" && r.project_id) {
        const p = r.project_id;
        entries.push({
          key: "task:" + r.id,
          group: r.exact ? "exact" : "tasks",
          label: r.title,
          icon: FileText,
          run: () => finish(paths.task(wid, p, r.id), {kind: "task", id: r.id, pid: p}),
        });
      } else if (r.kind === "evidence" && r.project_id && r.task_id) {
        const [p, tid] = [r.project_id, r.task_id];
        entries.push({
          key: "evidence:" + r.id,
          group: "evidence",
          label: r.title,
          icon: ShieldCheck,
          run: () => finish(paths.verifyTask(wid, p, tid)),
        });
      } else if (r.kind === "repository" && pid) {
        entries.push({
          key: "repo:" + r.id,
          group: "repositories",
          label: r.title,
          icon: GitBranch,
          run: () => finish(paths.projectSettings(wid, pid, "connections")),
        });
      }
    }
  }
  // Pages, only while searching.
  if (query) {
    navItems
      .filter(i => (i.scope === "workspace" || pid) && matches(t(i.label)))
      .forEach(i =>
        entries.push({
          key: "page:" + i.id,
          group: "pages",
          label: t(i.label),
          icon: LayoutGrid,
          run: () => finish(pageHref(i), {kind: "page", id: i.id}),
        }),
      );
  }
  const order = query ? SEARCH_GROUPS : GROUPS;
  entries.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group));

  const count = entries.length;
  const current = count ? Math.min(active, count - 1) : -1;
  const optionId = (i: number) => `${listId}-opt-${i}`;
  useEffect(() => {
    if (current >= 0) document.getElementById(optionId(current))?.scrollIntoView?.({block: "nearest"});
  });

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!count) return;
    const move: Record<string, number> = {ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: count - 1};
    if (e.key in move) {
      // Home/End keep their text-editing meaning while typing; they jump only with an empty field.
      if ((e.key === "Home" || e.key === "End") && search) return;
      e.preventDefault();
      setActive((move[e.key] + count) % count);
    } else if (e.key === "Enter") {
      e.preventDefault();
      entries[current]?.run();
    }
  };

  const searching = (query.length >= 2 || (!!pid && isNumber(query))) && (term !== query || results.isFetching);
  const error = errorText(results.error);
  let index = -1;

  return (
    <Dialog title={t("palette.label")} onClose={onClose} className="palette">
      <input
        data-autofocus
        role="combobox"
        aria-expanded={count > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={current >= 0 ? optionId(current) : undefined}
        aria-label={t("palette.input")}
        placeholder={t("palette.input")}
        value={search}
        onChange={e => {
          setSearch(e.target.value);
          setActive(0);
        }}
        onKeyDown={onKeyDown}
        autoComplete="off"
        spellCheck={false}
      />
      <p className="meta palette-hint" id={listId + "-hint"}>
        <span className="key-tip">{t("palette.keys")}</span>
      </p>
      {error && <p role="alert">{error}</p>}
      <ul id={listId} role="listbox" aria-label={t("palette.results")} className="palette-results">
        {order.map(group => {
          const items = entries.filter(e => e.group === group);
          if (!items.length) return null;
          const headId = `${listId}-${group}`;
          return (
            <li key={group} role="presentation">
              <div id={headId} className="palette-group" role="presentation">
                {t(`palette.group.${group}` as MessageKey)}
              </div>
              <ul role="group" aria-labelledby={headId}>
                {items.map(entry => {
                  index += 1;
                  const i = index;
                  const Icon = entry.icon;
                  return (
                    <li
                      key={entry.key}
                      id={optionId(i)}
                      role="option"
                      aria-selected={i === current}
                      className={i === current ? "palette-option active" : "palette-option"}
                      onMouseMove={() => i !== current && setActive(i)}
                      onMouseDown={e => e.preventDefault()}
                      onClick={entry.run}
                    >
                      <Icon size={16} aria-hidden />
                      <span className="grow">{entry.label}</span>
                      {entry.hint && <span className="meta">{entry.hint}</span>}
                    </li>
                  );
                })}
              </ul>
            </li>
          );
        })}
      </ul>
      <p role="status" className="meta palette-status">
        {searching
          ? t("palette.searching")
          : query.length === 1 && !(pid && isNumber(query))
            ? t("palette.typeMore")
            : query &&
                !entries.some(e =>
                  ["exact", "tasks", "evidence", "repositories", "projects", "pages"].includes(e.group),
                )
              ? t("palette.noResults", {query})
              : ""}
      </p>
    </Dialog>
  );
}
