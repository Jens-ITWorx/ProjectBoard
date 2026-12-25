import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import {useLocation, useSearchParams} from "react-router";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {
  Ban,
  CalendarX,
  ChevronRight,
  ChevronsLeftRight,
  ChevronsRightLeft,
  CircleHelp,
  Plus,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import type {ApiClient} from "../api/client";
import {errorText, keys, useApi} from "../api/react";
import {taskStatuses, useMembers, usePeople, useSolo, type Schemas, type TaskStatus} from "../api/queries";
import {useI18n} from "../i18n";
import {paths} from "../routes";
import {useShell} from "../shell/Layout";
import {todayISO} from "../time";
import {Button, LoadError, StatusLabel, useToast} from "../ui";
import {Popover} from "../ui/Popover";
import {
  applyMove,
  byPosition,
  byUrgency,
  cardElement,
  columnsOf,
  initials,
  matchesOnly,
  restoreCard,
  type BoardTask,
} from "./boardModel";
import {CardMenu, Composer, useCardMotion, usePhone, Views} from "./BoardTools";
import {isOpen, TaskCard} from "./TaskCard";
import {reducedMotion, useCardDrag} from "./useCardDrag";
import {taskScopes} from "./useTask";
import "./board.css";

async function planningTasks(api: ApiClient, wid: string, filters: string, signal: AbortSignal) {
  const rows: BoardTask[] = [];
  for (let offset = 0; ; offset += 500) {
    const page = await api.get<Schemas["PlannedCardPage"]>(
      `/workspaces/${wid}/planning?${filters}&compact=true&limit=500&offset=${offset}`,
      signal,
    );
    rows.push(...page.tasks);
    if (!page.has_more) return rows;
  }
}

const filtersFor = (project: string, focus: boolean, closed: boolean) =>
  `mode=${focus ? "focus" : "all"}` + (closed ? "" : "&only=open") + (project ? "&project=" + project : "");

/**
 * M15: the board loads finished work (done and cancelled) only when asked. In the address that is ?closed=1 (also the
 * task list's toggle, and set when a finished task is opened by its link) or a done/cancelled status filter; the board
 * itself also reveals it for "Show done and cancelled tasks", opening such a column (a tab on a phone), moving a card
 * there, or when it has no open cards at all.
 */
export const closedShown = (params: URLSearchParams) =>
  params.get("closed") === "1" || params.get("status") === "done" || params.get("status") === "cancelled";

/**
 * The cards of one project, or of every live project: shared by the board and the timeline. `closed: false` leaves
 * done and cancelled tasks out; `enabled: false` only reads what is already loaded.
 */
export function useCards(project: string, focus = false, {closed = true, enabled = true} = {}) {
  const api = useApi();
  const qc = useQueryClient();
  const {wid, projectsLoaded} = useShell();
  const filters = filtersFor(project, focus, closed);
  return useQuery<BoardTask[]>({
    queryKey: keys.workspace(wid, "planning", filters),
    queryFn: ({signal}) => planningTasks(api, wid, filters, signal),
    enabled: projectsLoaded && enabled,
    // While finished work loads, the open cards that are already here stay on screen.
    placeholderData: closed
      ? () => qc.getQueryData<BoardTask[]>(keys.workspace(wid, "planning", filtersFor(project, focus, false)))
      : undefined,
  });
}

// PB-1701: you decide which columns are folded, per device. Until then an empty inbox and Cancelled are.
const FOLDED_KEY = "pref:board-columns";
type Folded = Partial<Record<TaskStatus | "compact", boolean>>;
function readFolded(): Folded {
  try {
    const value = JSON.parse(localStorage.getItem(FOLDED_KEY) ?? "{}");
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

/** Cards shown per column before "Toon nog …": large boards stay quick, and finished work does not pile up. */
export const CARD_LIMIT = 50;
const DONE_LIMIT = 12;

const isStatus = (s: string): s is TaskStatus => (taskStatuses as string[]).includes(s);

/**
 * The board (PB-1701). With `pid` it is one project and cards keep the order you give them; without, every project
 * together, the most urgent card first. Moves are optimistic: the card moves at once, only that card waits for the
 * server, and a refused move goes back with the reason.
 */
export function Board({pid, open = ""}: {pid: string | null; open?: string}) {
  const api = useApi();
  const qc = useQueryClient();
  const {t} = useI18n();
  const toast = useToast();
  const {wid, account, projects, workspace, color} = useShell();
  const location = useLocation();
  const phone = usePhone();
  const person = usePeople(wid);
  const members = useMembers(wid);
  const solo = useSolo(wid);
  const [params, setParams] = useSearchParams();
  const [filtersOpen, setFiltersOpen] = useState(false);

  // Filters live in the URL, so a filtered board can be shared, refreshed and reached with back.
  const project = pid ?? projects.find(p => p.id === params.get("project"))?.id ?? "";
  const q = params.get("q") ?? "";
  const focus = params.get("mode") === "focus";
  const who = focus ? "" : (params.get("who") ?? "");
  const rawStatus = params.get("status") ?? "";
  const status = isStatus(rawStatus) ? rawStatus : "";
  const only = (["open", "blocked", "overdue"] as const).find(x => x === params.get("only")) ?? "";
  const set = (changes: Record<string, string>) => {
    // Start from the live URL: two quick changes in a row must not overwrite each other.
    const next = new URLSearchParams(window.location.search);
    for (const [name, value] of Object.entries(changes))
      if (value) next.set(name, value);
      else next.delete(name);
    next.delete("task");
    setParams(next, {replace: true});
  };
  const filtered = !!(q || focus || who || only || status || (!pid && project));
  const clear = () => set({q: "", mode: "", who: "", only: "", status: "", project: ""});

  // Finished work this board has revealed itself (a move there, a column opened, an empty board). It stays out of
  // the address, which keeps ?closed=1 for links and for the task list's own toggle; it holds for one project/mode.
  const scope = filtersFor(project, focus, false);
  const [revealed, setRevealed] = useState<string | null>(null);
  const closed = closedShown(params) || revealed === scope;
  const queryKey = keys.workspace(wid, "planning", filtersFor(project, focus, closed));
  const tasks = useCards(project, focus, {closed});
  /** Whether a column's cards are all here: done and cancelled ones load on request. */
  const known = (s: TaskStatus) => closed || isOpen(s);
  const showClosed = () => setRevealed(scope);
  const today = todayISO(); // PB-1405: the workspace date, as the server computes "overdue"
  const subject = who === "me" ? account : who;
  const order = pid ? byPosition : byUrgency;
  const rows = useMemo(() => {
    const term = q.trim().toLocaleLowerCase();
    return (tasks.data ?? []).filter(
      x =>
        matchesOnly(x, only, today) &&
        (!subject || (subject === "none" ? !x.assignee : x.assignee === subject)) &&
        (!term || (x.key + " " + x.title).toLocaleLowerCase().includes(term)),
    );
  }, [tasks.data, only, today, subject, q]);
  const columns = useMemo(() => columnsOf(rows, order), [rows, order]);
  const cardsIn = (s: TaskStatus) => columns.get(s) ?? [];

  const writableProject = (id: string) =>
    !!workspace && workspace.role !== "viewer" && projects.some(p => p.id === id && p.status !== "archived");
  const canAdd = project
    ? writableProject(project)
    : !!workspace && workspace.role !== "viewer" && projects.some(p => p.status !== "archived");

  const [composing, setComposing] = useState<TaskStatus | null>();
  // A board without open work shows its finished work instead: there is nothing else to look at, and on a phone the
  // first column shown is the one with cards.
  const settled = tasks.isSuccess && !tasks.isPlaceholderData;
  const onlyFinished = settled && !closed && !focus && !tasks.data.length;
  // Truly empty: no open and no finished work (the composer then opens by itself on a project board).
  const empty = settled && (closed || focus) && !tasks.data.length;
  if (onlyFinished && revealed !== scope) setRevealed(scope);
  const composerAt = canAdd ? (composing === undefined && pid && empty ? "backlog" : composing) : null;
  const [folds, setFolds] = useState<Folded>(readFolded);
  const compactLabel = t("board.collapseEmpty");
  const isFolded = (s: TaskStatus) =>
    !phone &&
    !status &&
    composerAt !== s &&
    (folds[s] ?? (s === "cancelled" || ((s === "inbox" || folds.compact) && tasks.isSuccess && !cardsIn(s).length)));
  const toggleFold = (s: TaskStatus | "compact") => {
    if (s === composerAt) setComposing(null);
    if (s !== "compact" && isFolded(s) && !known(s)) showClosed();
    const next = {...folds, [s]: s === "compact" ? !folds.compact : !isFolded(s)};
    setFolds(next);
    try {
      localStorage.setItem(FOLDED_KEY, JSON.stringify(next));
    } catch {
      /* this visit only */
    }
  };
  const shown = taskStatuses.filter(
    s => (!status || s === status) && !(phone && !status && s === "cancelled" && !cardsIn(s).length),
  );
  const [all, setAll] = useState<Set<TaskStatus>>(new Set());
  const noMatches = filtered && tasks.isSuccess && !shown.some(s => cardsIn(s).length);

  const [pending, setPending] = useState<Set<string>>(new Set());
  // M11: cards with a move on its way, updated synchronously. A double click or two quick Alt+arrows arrive before
  // React shows the first move, so the rendered `pending` cannot stop the second one.
  const moving = useRef(new Set<string>());
  const inFlight = useRef(0);
  const touched = useRef(new Set<string>());
  const [moveError, setMoveError] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");
  const beforeMove = useCardMotion();
  // A card moved with the keyboard keeps focus. The query tells React about the move a little later, so the card is
  // focused once it has rendered in its new column (and again where it lands if the server refuses the move).
  const refocus = useRef<{id: string; status: TaskStatus} | null>(null);
  // M15: cards only re-render when their own props change, so the handlers they get must keep their identity. They
  // reach the current render through this, as does an Undo that is clicked after the board has changed.
  const latest = useRef<{
    move: (card: BoardTask, to: TaskStatus, before: string | null, options?: {undo: boolean}) => Promise<void>;
    onCardKey: (e: KeyboardEvent, x: BoardTask) => void;
  } | null>(null);
  useLayoutEffect(() => {
    const target = refocus.current;
    if (!target) return;
    const link = cardElement(target.id, `.board [data-status="${target.status}"]`)?.querySelector<HTMLElement>("a");
    if (!link) return;
    refocus.current = null;
    if (document.activeElement !== link) focusCard(target.id);
  });

  async function move(
    card: BoardTask,
    to: TaskStatus,
    before: string | null,
    {keepFocus = false, undo = false}: {keepFocus?: boolean; undo?: boolean} = {},
  ) {
    const current = qc.getQueryData<BoardTask[]>(queryKey) ?? [];
    // The card as the board has it now: a handler from an earlier render can hold an outdated copy. An undo goes
    // through without it, because the board may show other cards by now; the server checks the status it expects.
    const x = current.find(r => r.id === card.id) ?? (undo ? card : undefined);
    if (!x || !writableProject(x.project_id) || moving.current.has(x.id) || before === x.id) return;
    // Where the card was, for Undo and for a refused move: its old column and the card that followed it there.
    const home = current.filter(r => r.project_id === x.project_id && r.status === x.status).sort(byPosition);
    const homeBefore = home[home.findIndex(r => r.id === x.id) + 1]?.id ?? null;
    // Dropping a card where it already is changes nothing.
    if (to === x.status && (!pid || before === homeBefore)) return;
    moving.current.add(x.id);
    inFlight.current++;
    setPending(p => new Set(p).add(x.id));
    setMoveError(null);
    let shown = false;
    const url = `/projects/${x.project_id}/tasks/${x.id}`;
    try {
      await qc.cancelQueries({queryKey});
      beforeMove();
      qc.setQueryData<BoardTask[]>(queryKey, prev => prev && applyMove(prev, x.id, to, before));
      shown = true;
      if (keepFocus) refocus.current = {id: x.id, status: to};
      await api.put(url + "/board-position", {before, status: to, expected_status: x.status});
      const text =
        to !== x.status
          ? t("planning.movedTo", {key: x.key, status: t(`status.${to}`)})
          : t("planning.reordered", {key: x.key});
      setAnnounce(text);
      // A finished card stays in sight: the refresh below then brings its column's other cards too.
      if (!known(to)) showClosed();
      // Undo runs on the board as it is then: finishing a card makes the board load finished work under another query.
      if (to !== x.status && !undo)
        toast(text, {
          action: {
            label: t("common.undo"),
            run: () => void latest.current?.move({...x, status: to}, x.status, pid ? homeBefore : null, {undo: true}),
          },
        });
    } catch (e) {
      if (shown) {
        beforeMove();
        // Only this card goes back, to where it was; other cards keep their own moves.
        qc.setQueryData<BoardTask[]>(queryKey, rows => rows && restoreCard(rows, x, homeBefore));
        if (keepFocus) refocus.current = {id: x.id, status: x.status};
      }
      // An expired session has no text of its own here: the sign-in banner explains it.
      const message = errorText(e);
      setMoveError(message && t("errors.forTask", {message, task: x.key}));
    } finally {
      moving.current.delete(x.id);
      setPending(p => {
        const next = new Set(p);
        next.delete(x.id);
        return next;
      });
      // Refresh from the server once nothing is moving, so a slow answer never undoes a newer move.
      touched.current.add(x.project_id);
      if (--inFlight.current === 0) {
        for (const id of touched.current) void qc.invalidateQueries({queryKey: keys.project(id)});
        touched.current.clear();
        for (const key of taskScopes(wid, x.project_id).slice(1)) void qc.invalidateQueries({queryKey: key});
      }
    }
  }

  const {drag, onPointerDown} = useCardDrag((id, target) => {
    const x = tasks.data?.find(row => row.id === id);
    if (x && isStatus(target.zone)) void move(x, target.zone, pid ? target.before : null);
  });
  const dragged = drag && tasks.data?.find(x => x.id === drag.id);
  /** The card the gap sits in front of. Over several projects the gap shows where the order will put the card. */
  const gapBefore = (s: TaskStatus): string | null | undefined => {
    if (!drag || !dragged) return undefined;
    if (drag.target?.zone !== s) return undefined;
    if (pid) return drag.target.before;
    return cardsIn(s).find(x => x.id !== dragged.id && byUrgency(dragged, x) < 0)?.id ?? null;
  };

  // Arrows walk over the cards; with Alt they take the card along.
  function onCardKey(e: KeyboardEvent, x: BoardTask) {
    const s = shown.indexOf(x.status);
    const column = cardsIn(x.status);
    const i = column.findIndex(r => r.id === x.id);
    if (e.altKey) {
      const index = taskStatuses.indexOf(x.status);
      const moves: Record<string, () => void> = {
        ArrowUp: () => pid && i > 0 && void move(x, x.status, column[i - 1].id, {keepFocus: true}),
        ArrowDown: () =>
          pid && i < column.length - 1 && void move(x, x.status, column[i + 2]?.id ?? null, {keepFocus: true}),
        ArrowLeft: () => index > 0 && void move(x, taskStatuses[index - 1], null, {keepFocus: true}),
        ArrowRight: () =>
          index < taskStatuses.length - 1 && void move(x, taskStatuses[index + 1], null, {keepFocus: true}),
      };
      if (!moves[e.key]) return;
      e.preventDefault();
      moves[e.key]();
      return;
    }
    const beside = (step: number) => {
      for (let n = s + step; n >= 0 && n < shown.length; n += step) {
        const cards = cardsIn(shown[n]);
        if (cards.length && !isFolded(shown[n])) return cards[Math.min(i, cards.length - 1)];
      }
    };
    const steps: Record<string, () => BoardTask | undefined> = {
      ArrowUp: () => column[i - 1],
      ArrowDown: () => column[i + 1],
      ArrowLeft: () => beside(-1),
      ArrowRight: () => beside(1),
    };
    const next = steps[e.key]?.();
    if (next) {
      e.preventDefault();
      focusCard(next.id);
    }
  }

  // The open task stays in sight on the part of the board that is left next to its panel.
  useEffect(() => {
    if (!open || !tasks.isSuccess || phone) return;
    const timer = setTimeout(
      () => cardElement(open, ".board")?.scrollIntoView({block: "nearest", inline: "nearest"}),
      60,
    );
    return () => clearTimeout(timer);
  }, [open, tasks.isSuccess, phone]);

  const href = (x: BoardTask) => {
    if (pid) return paths.task(wid, pid, x.id) + location.search;
    const next = new URLSearchParams(params);
    next.set("task", x.id);
    return "?" + next;
  };
  useLayoutEffect(() => {
    latest.current = {move, onCardKey};
  });
  const onKey = useCallback((e: KeyboardEvent, x: BoardTask) => latest.current?.onCardKey(e, x), []);
  const onMove = useCallback((x: BoardTask, to: TaskStatus) => void latest.current?.move(x, to, null), []);
  const card = (x: BoardTask) => (
    <BoardCard
      task={x}
      color={color(x.project_id)}
      href={href(x)}
      named={!pid && !project}
      person={solo ? undefined : person}
      solo={solo}
      busy={pending.has(x.id)}
      writable={writableProject(x.project_id)}
      lifted={drag?.id === x.id}
      opened={open === x.id}
      onKey={onKey}
      onMove={onMove}
      onPointerDown={onPointerDown}
    />
  );

  // People with work on this board, yourself first. One person alone has nothing to choose.
  const people = (members.data ?? [])
    .filter(m => m.subject === account || m.subject === subject || tasks.data?.some(x => x.assignee === m.subject))
    .sort((a, b) => Number(b.subject === account) - Number(a.subject === account));
  const toggle = (name: string, value: string, on: boolean) => set({[name]: on ? "" : value});
  const activeFilters = [focus || who, only, status, !pid && project].filter(Boolean).length;

  return (
    <section className="board-view" aria-label={t("shell.board")}>
      <div className={"board-bar" + (filtersOpen ? " open" : "")}>
        <label className="board-search">
          <Search size={16} aria-hidden />
          <input
            type="search"
            aria-label={t("board.search")}
            placeholder={t("board.search")}
            value={q}
            onChange={e => set({q: e.target.value})}
          />
        </label>
        <Button
          className="filters-toggle"
          icon={SlidersHorizontal}
          aria-expanded={filtersOpen}
          aria-label={activeFilters ? t("table.filtersActive", {count: activeFilters}) : t("table.filters")}
          onClick={() => setFiltersOpen(v => !v)}
        >
          {activeFilters || undefined}
        </Button>
        <div className="board-filters">
          {!pid && projects.length > 1 && (
            <select
              className="chip-select"
              aria-label={t("app.project")}
              value={project}
              onChange={e => set({project: e.target.value})}
            >
              <option value="">{t("planning.allProjects")}</option>
              {[...projects]
                .filter(p => p.status !== "archived" || p.id === project)
                .sort((a, b) => a.name.localeCompare(b.name))
                .map(p => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          )}
          {!focus && !solo && people.length > 1 && (
            <div className="people" role="group" aria-label={t("board.people")}>
              {people.map(m => {
                const value = m.subject === account ? "me" : m.subject;
                const on = subject === m.subject;
                const name = person(m.subject);
                return (
                  <button
                    key={m.subject}
                    type="button"
                    className="avatar"
                    aria-pressed={on}
                    title={t("board.person", {name})}
                    aria-label={`${t("board.person", {name})}, ${initials(name)}`}
                    onClick={() => toggle("who", value, on)}
                  >
                    {initials(name)}
                  </button>
                );
              })}
            </div>
          )}
          <button
            type="button"
            className="filter-chip"
            aria-pressed={only === "overdue"}
            onClick={() => toggle("only", "overdue", only === "overdue")}
          >
            <CalendarX size={14} aria-hidden /> {t("board.late")}
          </button>
          <button
            type="button"
            className="filter-chip"
            aria-pressed={only === "blocked"}
            onClick={() => toggle("only", "blocked", only === "blocked")}
          >
            <Ban size={14} aria-hidden /> {t("board.blocked")}
          </button>
          {focus && (
            <button type="button" className="filter-chip" aria-pressed onClick={() => set({mode: "", who: ""})}>
              {t("today.focus")}
            </button>
          )}
          {only === "open" && (
            <button type="button" className="filter-chip" aria-pressed onClick={() => set({only: ""})}>
              {t("planning.onlyOpen")}
            </button>
          )}
          {status && (
            <button type="button" className="filter-chip" aria-pressed onClick={() => set({status: ""})}>
              {t("board.onlyStatus", {status: t(`status.${status}`)})}
            </button>
          )}
          {filtered && !noMatches && (
            <Button variant="ghost" icon={X} onClick={clear}>
              {t("board.clear")}
            </Button>
          )}
          <div className="board-tools">
            {!phone && !status && (
              <Button
                variant="ghost"
                icon={ChevronsRightLeft}
                title={compactLabel}
                aria-label={compactLabel}
                aria-pressed={!!folds.compact}
                onClick={() => toggleFold("compact")}
              />
            )}
            {!pid && (
              <Views
                project={project}
                status={status}
                only={only}
                mode={focus ? "focus" : who === "me" ? "mine" : "all"}
              />
            )}
            {canAdd && (
              <Popover
                label={t("board.helpTitle")}
                icon={CircleHelp}
                title={t("board.helpTitle")}
                content={() => <p className="help-text">{t("board.help")}</p>}
              />
            )}
          </div>
        </div>
      </div>
      <LoadError error={errorText(tasks.error)} busy={tasks.isFetching} onRetry={() => void tasks.refetch()} />
      {moveError && (
        <p role="alert" className="move-error">
          {moveError}
        </p>
      )}
      <p className="sr-only" role="status">
        {announce}
      </p>
      {noMatches ? (
        <div className="board-empty">
          <p role="status">{t("board.emptyFiltered")}</p>
          <Button icon={X} onClick={clear}>
            {t("board.clear")}
          </Button>
        </div>
      ) : (
        <Columns
          shown={shown}
          phone={phone && shown.length > 1}
          cardsIn={cardsIn}
          known={known}
          onShow={s => !known(s) && showClosed()}
          ready={settled && !onlyFinished}
          scope={JSON.stringify([project, q, only, who])}
        >
          {shown.map(s => {
            const cards = cardsIn(s);
            const limit = all.has(s) ? Infinity : isOpen(s) ? CARD_LIMIT : DONE_LIMIT;
            const gap = gapBefore(s);
            const label = t(`status.${s}`);
            const slot = gap !== undefined && <div className="card-slot" data-slot style={{height: drag!.height}} />;
            if (isFolded(s))
              return (
                <button
                  key={s}
                  type="button"
                  className={"column folded" + (gap !== undefined ? " over" : "")}
                  data-zone={s}
                  data-status={s}
                  aria-expanded={false}
                  aria-label={t("planning.expandColumn", {status: label}) + (known(s) ? ` (${cards.length})` : "")}
                  title={t("planning.expandColumn", {status: label})}
                  onClick={() => toggleFold(s)}
                >
                  <ChevronsLeftRight size={15} aria-hidden />
                  <span className="num folded-count" data-count={known(s) ? cards.length : ""} />
                  <span className="folded-name" aria-hidden>
                    {label}
                  </span>
                </button>
              );
            return (
              <section
                key={s}
                className={"column" + (gap !== undefined ? " over" : "")}
                data-zone={s}
                data-status={s}
                aria-label={known(s) ? t("planning.column", {status: label, count: cards.length}) : label}
              >
                <header className="column-head">
                  <h2>
                    <StatusLabel status={s} />
                  </h2>
                  <span key={cards.length} className="num column-count" aria-hidden>
                    {known(s) ? cards.length : null}
                  </span>
                  <span className="spacer" />
                  {!phone && !status && (
                    <Button
                      variant="ghost"
                      className="card-button fold-column"
                      icon={ChevronsRightLeft}
                      aria-expanded
                      aria-label={t("planning.collapseColumn", {status: label})}
                      title={t("planning.collapseColumn", {status: label})}
                      onClick={() => toggleFold(s)}
                    />
                  )}
                  {canAdd && isOpen(s) && (
                    <Button
                      variant="ghost"
                      className="card-button"
                      icon={Plus}
                      aria-label={t("board.addTo", {status: label})}
                      title={t("board.addTo", {status: label})}
                      onClick={() => setComposing(s)}
                    />
                  )}
                </header>
                <div className="column-body" data-scroll-y>
                  {tasks.isPending && !tasks.error && <Placeholders seed={shown.indexOf(s)} />}
                  {cards.length > 0 && (
                    <ul className="cards">
                      {cards.slice(0, limit).map(x => (
                        <li key={x.id}>
                          {gap === x.id && slot}
                          {card(x)}
                        </li>
                      ))}
                    </ul>
                  )}
                  {gap === null && slot}
                  {cards.length > limit && (
                    <Button variant="ghost" onClick={() => setAll(prev => new Set(prev).add(s))}>
                      {t("board.more", {count: cards.length - limit})}
                    </Button>
                  )}
                  {tasks.isSuccess && !known(s) && (
                    <Button variant="ghost" className="load-closed" onClick={showClosed}>
                      {t("board.loadClosed")}
                    </Button>
                  )}
                  {tasks.isSuccess && known(s) && !cards.length && !slot && composerAt !== s && (
                    <p className="column-empty">{t("board.emptyColumn")}</p>
                  )}
                  {composerAt === s && (
                    <Composer key={s} pid={pid ?? (project || null)} status={s} compose={setComposing} />
                  )}
                </div>
              </section>
            );
          })}
        </Columns>
      )}
    </section>
  );
}

const LINK_STATE = {inApp: true};

/** One card on the board with its buttons. Memoized: a drag over the board re-renders only the cards it changes. */
const BoardCard = memo(function BoardCard({
  task: x,
  color,
  href,
  named,
  person,
  solo,
  busy,
  writable,
  lifted,
  opened,
  onKey,
  onMove,
  onPointerDown,
}: {
  task: BoardTask;
  color: string;
  href: string;
  named: boolean;
  person?: (subject: string) => string;
  solo: boolean;
  busy: boolean;
  writable: boolean;
  lifted: boolean;
  opened: boolean;
  onKey: (e: KeyboardEvent, x: BoardTask) => void;
  onMove: (x: BoardTask, to: TaskStatus) => void;
  onPointerDown: (e: PointerEvent<HTMLElement>) => void;
}) {
  const {t} = useI18n();
  const next = isOpen(x.status) && !x.blocked ? taskStatuses[taskStatuses.indexOf(x.status) + 1] : null;
  return (
    <TaskCard
      task={x}
      color={color}
      href={href}
      linkState={LINK_STATE}
      named={named}
      person={person}
      busy={busy}
      className={(writable ? "movable" : "") + (lifted ? " lifted" : "") + (opened ? " open" : "")}
      onKeyDown={e => onKey(e, x)}
      onPointerDown={writable && !busy ? onPointerDown : undefined}
      actions={
        writable && (
          <span className="card-buttons">
            {next && (
              <Button
                variant="ghost"
                className="card-button"
                icon={ChevronRight}
                disabled={busy}
                title={t("board.next", {key: x.key, status: t(`status.${next}`)})}
                aria-label={t("board.next", {key: x.key, status: t(`status.${next}`)})}
                onClick={() => onMove(x, next)}
              />
            )}
            <CardMenu task={x} solo={solo} onMove={to => onMove(x, to)} />
          </span>
        )
      }
    />
  );
});

function focusCard(id: string) {
  const link = cardElement(id, ".board")?.querySelector<HTMLElement>("a");
  link?.focus({preventScroll: true});
  link?.closest("[data-card-id]")?.scrollIntoView({block: "nearest", inline: "nearest"});
}

/**
 * The columns side by side. On a phone one column fills the screen: swipe to the next, or tap its name above; the
 * first one shown is where the work is.
 */
function Columns({
  shown,
  phone,
  cardsIn,
  known,
  onShow,
  ready,
  scope,
  children,
}: {
  shown: TaskStatus[];
  phone: boolean;
  cardsIn: (s: TaskStatus) => BoardTask[];
  /** Whether a column's cards are loaded; done and cancelled load on request. */
  known: (s: TaskStatus) => boolean;
  /** Called with the column a phone shows, after a swipe or a tap on its tab. */
  onShow: (s: TaskStatus) => void;
  ready: boolean;
  scope: string;
  children: ReactNode;
}) {
  const {t} = useI18n();
  const scroller = useRef<HTMLDivElement>(null);
  const tabs = useRef<HTMLDivElement>(null);
  const [current, setCurrent] = useState<TaskStatus | null>(null);
  // Reaching Done or Cancelled on a phone loads their cards.
  useEffect(() => {
    if (phone && current) onShow(current);
  }, [phone, current, onShow]);
  const started = useRef<string | null>(null);
  const show = (s: TaskStatus, smooth = true) => {
    const column = scroller.current?.querySelector<HTMLElement>(`[data-status="${s}"]`);
    if (column && scroller.current)
      scroller.current.scrollTo({
        left: column.offsetLeft - (scroller.current.clientWidth - column.offsetWidth) / 2,
        behavior: smooth && !reducedMotion() ? "smooth" : "instant",
      });
  };
  // A new mobile layout or filter needs a physical scroll even when Backlog is empty.
  const first =
    (["in_progress", "ready", "backlog", "inbox", "verification", "done", "cancelled"] as TaskStatus[]).find(
      s => cardsIn(s).length,
    ) ?? "backlog";
  useEffect(() => {
    if (!phone || !ready) {
      started.current = null;
      return;
    }
    if (started.current === scope) return;
    const frame = requestAnimationFrame(() => {
      started.current = scope;
      show(first, false);
      setCurrent(first);
    });
    return () => cancelAnimationFrame(frame);
  }, [phone, ready, scope, first]);
  useEffect(() => {
    if (!current) return;
    const tab = tabs.current?.querySelector<HTMLElement>(`[data-tab="${current}"]`);
    if (tab && tabs.current)
      tabs.current.scrollTo({left: tab.offsetLeft - 40, behavior: reducedMotion() ? "instant" : "smooth"});
  }, [current, phone]);
  const follow = () => {
    const el = scroller.current;
    if (!phone || !el) return;
    const middle = el.scrollLeft + el.clientWidth / 2;
    const column = Array.from(el.querySelectorAll<HTMLElement>("[data-status]")).find(
      c => c.offsetLeft <= middle && c.offsetLeft + c.offsetWidth >= middle,
    );
    const s = column?.dataset.status as TaskStatus | undefined;
    if (s && s !== current) setCurrent(s);
  };
  return (
    <>
      {phone && (
        <div ref={tabs} className="column-tabs" role="group" aria-label={t("planning.statusFilter")}>
          {shown.map(s => (
            <button
              key={s}
              type="button"
              data-tab={s}
              aria-current={s === current ? "true" : undefined}
              onClick={() => {
                show(s);
                onShow(s);
              }}
            >
              {t(`status.${s}`)} {known(s) && <span className="num">{cardsIn(s).length}</span>}
            </button>
          ))}
        </div>
      )}
      <div ref={scroller} className={"board" + (shown.length === 1 ? " single" : "")} data-scroll-x onScroll={follow}>
        {children}
      </div>
    </>
  );
}

function Placeholders({seed}: {seed: number}) {
  return (
    <div className="placeholders" aria-hidden>
      {Array.from({length: [0, 4, 3, 2, 1, 3, 0][seed] ?? 2}, (_, i) => (
        <div key={i} className="skeleton-line" style={{height: 74 + ((seed + i) % 3) * 16}} />
      ))}
    </div>
  );
}
