import {useState} from "react";
import {Link, useLocation, useSearchParams} from "react-router";
import {keepPreviousData, useQuery} from "@tanstack/react-query";
import {Favorite} from "../shell/Favorite";
import {taskScopes} from "./useTask";
import {Ban, ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, SlidersHorizontal, X} from "lucide-react";
import {errorText, keys, useAction, useApi, useDebounced} from "../api/react";
import {
  taskPriorities as priorities,
  taskStatuses as statuses,
  usePeople,
  type Member,
  type Schemas,
} from "../api/queries";
import {useI18n, type MessageKey} from "../i18n";
import {paths} from "../routes";
import {
  Button,
  Checkbox,
  DueDate,
  EmptyState,
  Input,
  PriorityBadge,
  Select,
  Skeleton,
  StatusBadge,
  useToast,
  LoadError,
} from "../ui";

type Table = Schemas["TaskTable"];
type Row = Schemas["TaskRow"];
type SortKey = "key" | "title" | "status" | "priority" | "assignee" | "due_date" | "progress";
export const PAGE_SIZE = 50;

const columns: {id: SortKey; label: MessageKey; className?: string}[] = [
  {id: "key", label: "table.key"},
  {id: "title", label: "table.title"},
  {id: "status", label: "table.status"},
  {id: "priority", label: "table.priority"},
  {id: "assignee", label: "table.assignee"},
  {id: "due_date", label: "table.deadline"},
  {id: "progress", label: "table.checklist", className: "num"},
];

/**
 * Filters, sorting and paging live in the URL (?q=&status=&priority=&assignee=&sort=&dir=&page=),
 * so a filtered view can be shared, refreshed and navigated with back/forward.
 */
export function useTableParams() {
  const [params, setParams] = useSearchParams();
  const get = (name: string) => params.get(name) ?? "";
  const sort = (columns.some(c => c.id === get("sort")) ? get("sort") : "key") as SortKey;
  const state = {
    q: get("q"),
    status: get("status"),
    priority: get("priority"),
    assignee: get("assignee"),
    sort,
    dir: get("dir") === "desc" ? ("desc" as const) : ("asc" as const),
    page: Math.max(1, Number(get("page")) || 1),
    // PB-1413: done and cancelled tasks are hidden unless ?closed=1 (or a status filter asks for them).
    closed: get("closed") === "1" ? "1" : "",
  };
  const update = (changes: Partial<Record<keyof typeof state, string | number>>, resetPage = true) => {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value === "" || value === undefined || (name === "page" && value === 1)) next.delete(name);
      else next.set(name, String(value));
    }
    if (resetPage && !("page" in changes)) next.delete("page");
    setParams(next, {replace: true});
  };
  return {...state, update, filtered: !!(state.q || state.status || state.priority || state.assignee)};
}

export function TaskTable({
  wid,
  pid,
  tid,
  members,
  writable,
}: {
  writable: boolean;
  wid: string;
  pid: string;
  tid: string;
  members: Member[];
}) {
  const person = usePeople(wid);
  const api = useApi();
  const {t, number} = useI18n();
  const toast = useToast();
  const action = useAction();
  const view = useTableParams();
  const [selection, setSelection] = useState<Map<string, Row>>(new Map());
  const selected = new Set(selection.keys());
  // PB-1409: on phones the three filter fields fold behind one button, so the first task stays above the fold.
  const [filtersOpen, setFiltersOpen] = useState(false);
  const activeFilters = [view.status, view.priority, view.assignee].filter(Boolean).length;
  const {update} = view;
  // The search box writes to the URL as you type; only the request waits for a pause.
  const term = useDebounced(view.q.trim(), 250);

  const query = new URLSearchParams({
    sort: view.sort,
    direction: view.dir,
    limit: String(PAGE_SIZE),
    offset: String((view.page - 1) * PAGE_SIZE),
  });
  if (term) query.set("q", term);
  if (view.status) query.set("status", view.status);
  else if (!view.closed) query.set("open", "true");
  if (view.priority) query.set("priority", view.priority);
  if (view.assignee === "none") query.set("unassigned", "true");
  else if (view.assignee) query.set("assignee", view.assignee);
  const table = useQuery({
    queryKey: keys.project(pid, "table", query.toString()),
    queryFn: ({signal}) => api.get<Table>(`/projects/${pid}/task-table?${query}`, signal),
    placeholderData: keepPreviousData,
  });
  const rows = table.data?.tasks ?? [];
  const setSelected = (next: Set<string>) =>
    setSelection(new Map([...next].map(id => [id, selection.get(id) ?? rows.find(r => r.id === id)!])));
  const total = table.data?.total ?? 0;
  const pageIds = rows.map(r => r.id);
  const allOnPage = pageIds.length > 0 && pageIds.every(id => selected.has(id));
  const error = errorText(table.error);

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };
  const sortBy = (id: SortKey) =>
    update({sort: id === "key" ? "" : id, dir: view.sort === id && view.dir === "asc" ? "desc" : ""});

  const counts = table.data;
  const projectEmpty = !!counts && counts.active === 0 && !counts.closed && !view.q && !activeFilters && !view.closed;
  // PB-1420: a column that carries no information is left out: who did it when one person works alone,
  // the checklist when no task on this page has one.
  const solo = members.length <= 1;
  // Columns that would be empty on this page are not shown (deadline only when a task has one, or it is sorted on).
  const shown = columns.filter(
    c =>
      !(c.id === "assignee" && solo) &&
      !(c.id === "progress" && !rows.some(r => r.checklist_total)) &&
      !(c.id === "due_date" && view.sort !== "due_date" && !rows.some(r => r.due_date)) &&
      // Priority only when a task on this page differs from the default ("Normaal" is never shown).
      !(c.id === "priority" && view.sort !== "priority" && !view.priority && rows.every(r => r.priority === "normal")),
  );
  const has = (id: SortKey) => shown.some(c => c.id === id);
  return (
    <>
      {/* A project without tasks has nothing to search or filter: the empty state below says what to do. */}
      {!projectEmpty && (
        <div className={filtersOpen ? "form-row table-filters open" : "form-row table-filters"}>
          <Input
            className="grow"
            type="search"
            label={t("tasks.search")}
            hideLabel
            placeholder={t("tasks.search")}
            value={view.q}
            onChange={e => update({q: e.target.value})}
          />
          <Button
            className="filters-toggle"
            icon={SlidersHorizontal}
            aria-expanded={filtersOpen}
            onClick={() => setFiltersOpen(v => !v)}
          >
            {activeFilters ? t("table.filtersActive", {count: activeFilters}) : t("table.filters")}
          </Button>
          <Select
            className="filter-extra"
            label={t("table.status")}
            hideLabel
            value={view.status}
            onChange={e => update({status: e.target.value})}
          >
            <option value="">{t("common.allStatuses")}</option>
            {statuses.map(s => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </Select>
          <Select
            className="filter-extra"
            label={t("table.priority")}
            hideLabel
            value={view.priority}
            onChange={e => update({priority: e.target.value})}
          >
            <option value="">{t("common.allPriorities")}</option>
            {priorities.map(p => (
              <option key={p} value={p}>
                {t(`priority.${p}`)}
              </option>
            ))}
          </Select>
          {(!solo || !!view.assignee) && (
            <Select
              className="filter-extra"
              label={t("table.assigneeFilter")}
              hideLabel
              value={view.assignee}
              onChange={e => update({assignee: e.target.value})}
            >
              <option value="">{t("table.anyone")}</option>
              <option value="none">{t("table.nobody")}</option>
              {members.map(m => (
                <option key={m.subject} value={m.subject}>
                  {person(m.subject)}
                </option>
              ))}
            </Select>
          )}
          {/* PB-1422: on phones the rows are cards without a header row, so sorting is a field among the filters. */}
          <Select
            className="filter-extra sort-select"
            label={t("table.sort")}
            hideLabel
            value={`${view.sort}:${view.dir}`}
            onChange={e => {
              const [sort, dir] = e.target.value.split(":");
              update({sort: sort === "key" ? "" : sort, dir: dir === "asc" ? "" : dir});
            }}
          >
            {shown.flatMap(c =>
              (["asc", "desc"] as const).map(d => (
                <option key={c.id + d} value={`${c.id}:${d}`}>
                  {t(d === "asc" ? "table.sortAsc" : "table.sortDesc", {column: t(c.label)})}
                </option>
              )),
            )}
          </Select>
          {view.filtered && (
            <Button variant="ghost" icon={X} onClick={() => update({q: "", status: "", priority: "", assignee: ""})}>
              {t("table.clearFilters")}
            </Button>
          )}
          {!view.status && (!!counts?.closed || !!view.closed) && (
            <Checkbox
              className="show-closed filter-extra"
              label={t("table.showClosed", {count: number(counts?.closed ?? 0)})}
              checked={!!view.closed}
              onChange={e => update({closed: e.target.checked ? "1" : ""})}
            />
          )}
        </div>
      )}

      {writable && selected.size > 0 && (
        <BulkBar
          count={selected.size}
          members={members}
          person={person}
          busy={action.busy}
          onClear={() => setSelected(new Set())}
          onApply={change => {
            const bulk = (body: Change & {task_ids: string[]}, undo = false) => {
              const expected = Object.fromEntries(
                body.task_ids.map(id => {
                  const row = selection.get(id)!;
                  return [
                    id,
                    undo
                      ? {
                          status: change.status,
                          priority: change.priority,
                          assignee: change.assignee,
                          due_date: change.due_date,
                        }
                      : {status: row.status, priority: row.priority, assignee: row.assignee, due_date: row.due_date},
                  ];
                }),
              );
              return api.post(`/projects/${pid}/tasks/bulk`, {...body, expected});
            };
            const restore = undoBulk(change, [...selection.values()], selected);
            void action
              .run(() => bulk({task_ids: [...selected], ...change}), ...taskScopes(wid, pid))
              .then(ok => {
                if (!ok) {
                  setSelected(new Set());
                  void table.refetch();
                  return;
                }
                const count = selected.size;
                toast(t("table.bulkDone", {count}), {
                  action: restore
                    ? {
                        label: t("common.undo"),
                        run: () =>
                          void action
                            .run(() => Promise.all(restore.map(group => bulk(group, true))), ...taskScopes(wid, pid))
                            .then(back => back && toast(t("common.undone"))),
                      }
                    : undefined,
                });
                setSelected(new Set());
              });
          }}
        />
      )}
      {errorText(action.error) && <p role="alert">{errorText(action.error)}</p>}
      <LoadError error={error} busy={table.isFetching} onRetry={() => void table.refetch()} />
      {table.isPending && <Skeleton lines={5} />}
      {table.isSuccess &&
        total === 0 &&
        (view.filtered ? (
          <p role="status" className="notice">
            {t("tasks.noMatch")}
          </p>
        ) : (
          <EmptyState title={counts?.closed && !view.closed ? t("table.allClosed") : t("tasks.empty")} />
        ))}

      {rows.length > 0 && (
        <div className="table-wrap" aria-busy={table.isFetching || undefined}>
          <table className={"table task-table" + (selected.size ? " has-selection" : "")}>
            <thead>
              <tr>
                <th className="select-cell" hidden={!writable}>
                  <label className="hit">
                    <input
                      type="checkbox"
                      aria-label={t("table.selectAll")}
                      checked={allOnPage}
                      disabled={!writable || action.busy || table.isPlaceholderData}
                      onChange={() => {
                        const next = new Set(selected);
                        pageIds.forEach(id => (allOnPage ? next.delete(id) : next.add(id)));
                        setSelected(next);
                      }}
                    />
                    <span className="select-all-text" aria-hidden>
                      {t("table.selectAllShort")}
                    </span>
                  </label>
                </th>
                {shown.map(c => {
                  const active = view.sort === c.id;
                  const Icon = active ? (view.dir === "asc" ? ArrowUp : ArrowDown) : ArrowUpDown;
                  return (
                    <th
                      key={c.id}
                      className={c.className}
                      aria-sort={active ? (view.dir === "asc" ? "ascending" : "descending") : undefined}
                    >
                      <button
                        type="button"
                        className="sort"
                        onClick={() => sortBy(c.id)}
                        title={t("table.sortBy", {column: t(c.label)})}
                      >
                        {t(c.label)}
                        <Icon size={14} aria-hidden className={active ? undefined : "muted"} />
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <TableRow
                  key={r.id}
                  row={r}
                  writable={writable}
                  busy={action.busy || table.isPlaceholderData}
                  wid={wid}
                  pid={pid}
                  open={r.id === tid}
                  selected={selected.has(r.id)}
                  onToggle={() => toggle(r.id)}
                  number={number}
                  person={person}
                  showAssignee={has("assignee")}
                  showChecklist={has("progress")}
                  showDue={has("due_date")}
                  showPriority={has("priority")}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <nav className="pager actions" aria-label={t("table.pagination")}>
          {/* PB-1413: labelled buttons and the page number, not two small arrows. */}
          <Button icon={ChevronLeft} disabled={view.page <= 1} onClick={() => update({page: view.page - 1}, false)}>
            {t("table.previous")}
          </Button>
          <span className="meta num grow pager-text">
            {t("table.pageOf", {page: number(view.page), pages: number(Math.ceil(total / PAGE_SIZE))})}
            {" · "}
            {t("table.range", {
              from: number((view.page - 1) * PAGE_SIZE + 1),
              to: number(Math.min(view.page * PAGE_SIZE, total)),
              total: number(total),
            })}
          </span>
          <Button disabled={view.page * PAGE_SIZE >= total} onClick={() => update({page: view.page + 1}, false)}>
            {t("table.next")}
            <ChevronRight size={16} aria-hidden />
          </Button>
        </nav>
      )}
    </>
  );
}

function TableRow({
  writable,
  busy,
  row: r,
  wid,
  pid,
  open,
  selected,
  onToggle,
  number,
  person,
  showAssignee,
  showChecklist,
  showDue,
  showPriority,
}: {
  row: Row;
  writable: boolean;
  busy: boolean;
  wid: string;
  pid: string;
  open: boolean;
  selected: boolean;
  onToggle: () => void;
  number: (n: number) => string;
  person: (subject: string) => string;
  showAssignee: boolean;
  showChecklist: boolean;
  showDue: boolean;
  showPriority: boolean;
}) {
  const {t} = useI18n();
  const {search, pathname, state} = useLocation();
  const swapping = pathname.includes("/t/");
  return (
    <tr className={selected ? "selected" : undefined}>
      <td className="select-cell" hidden={!writable}>
        <label className="hit">
          <input
            type="checkbox"
            aria-label={t("table.selectTask", {key: r.key})}
            checked={selected}
            disabled={!writable || busy}
            onChange={onToggle}
          />
        </label>
      </td>
      <td className="meta key-cell">
        <div className="task-key">
          <Favorite kind="task" wid={wid} pid={pid} id={r.id} />
          {r.key}
        </div>
      </td>
      <td className="title-cell">
        <Link
          className="row-link"
          state={{fromTable: !swapping || !!state?.fromTable}}
          replace={swapping}
          to={paths.task(wid, pid, r.id) + search}
          aria-current={open ? "true" : undefined}
        >
          {r.title}
        </Link>
      </td>
      <td>
        <span className="row-status">
          <StatusBadge status={r.status} />
          {r.historical_done && <small className="tone-warning">Import · {t("status.verification")}</small>}
          {r.blocked && (
            <span role="img" aria-label={t("overview.blocked")} title={t("overview.blocked")} className="blocked-mark">
              <Ban size={15} aria-hidden />
            </span>
          )}
        </span>
      </td>
      {showPriority && (
        <td>
          {/* The default priority says nothing at rest: an empty cell (read out as "Normaal"); others get a badge. */}
          {r.priority === "normal" ? (
            <span className="sr-only">{t("priority.normal")}</span>
          ) : (
            <PriorityBadge priority={r.priority} />
          )}
        </td>
      )}
      {showAssignee && (
        <td>{r.assignee ? person(r.assignee) : <span className="muted">{t("common.unassigned")}</span>}</td>
      )}
      {showDue && (
        <td>
          <DueDate value={r.due_date} />
        </td>
      )}
      {showChecklist && (
        <td className="num">
          {r.checklist_total ? (
            <span className="checklist-cell">
              <progress value={r.checklist_done} max={r.checklist_total} aria-hidden />
              {number(r.checklist_done)}/{number(r.checklist_total)}
            </span>
          ) : (
            <span className="muted">–</span>
          )}
        </td>
      )}
    </tr>
  );
}

type Change = {
  status?: string;
  priority?: string;
  assignee?: string | null;
  set_assignee?: boolean;
  set_due_date?: boolean;
  due_date?: string | null;
};

/**
 * The bulk requests that put the changed fields back: one per group of tasks that had the same old values.
 * Null when a selected task is not on this page (its old values are unknown), so no Undo is offered.
 */
export function undoBulk(change: Change, rows: Row[], selected: Set<string>) {
  const groups = new Map<string, Change & {task_ids: string[]}>();
  for (const id of selected) {
    const row = rows.find(r => r.id === id);
    if (!row) return null;
    const before: Change = {};
    if (change.set_due_date) Object.assign(before, {set_due_date: true, due_date: row.due_date ?? null});
    if (change.status) before.status = row.status;
    if (change.priority) before.priority = row.priority;
    if (change.set_assignee) Object.assign(before, {assignee: row.assignee ?? null, set_assignee: true});
    const key = JSON.stringify(before);
    const group = groups.get(key) ?? {...before, task_ids: []};
    group.task_ids.push(id);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** One request changes status, priority and/or assignee of every selected task. */
function BulkBar({
  count,
  members,
  person,
  busy,
  onApply,
  onClear,
}: {
  count: number;
  members: Member[];
  person: (subject: string) => string;
  busy: boolean;
  onApply: (change: Change) => void;
  onClear: () => void;
}) {
  const {t} = useI18n();
  const [deadline, setDeadline] = useState("");
  const [status, setStatus] = useState(""),
    [priority, setPriority] = useState(""),
    [assignee, setAssignee] = useState("");
  const change: Change = {};
  if (deadline) Object.assign(change, {set_due_date: true, due_date: deadline === "none" ? null : deadline});
  if (status) change.status = status;
  if (priority) change.priority = priority;
  if (assignee) Object.assign(change, {assignee: assignee === "none" ? null : assignee, set_assignee: true});
  return (
    <form
      className="bulk-bar form-row"
      aria-label={t("table.bulkLabel")}
      onSubmit={e => {
        e.preventDefault();
        onApply(change);
      }}
    >
      <strong className="num">{t("common.selected", {count})}</strong>
      <Select label={t("table.status")} value={status} onChange={e => setStatus(e.target.value)}>
        <option value="">{t("table.keep")}</option>
        {statuses.map(s => (
          <option key={s} value={s}>
            {t(`status.${s}`)}
          </option>
        ))}
      </Select>
      <Select label={t("table.priority")} value={priority} onChange={e => setPriority(e.target.value)}>
        <option value="">{t("table.keep")}</option>
        {priorities.map(p => (
          <option key={p} value={p}>
            {t(`priority.${p}`)}
          </option>
        ))}
      </Select>
      <Select label={t("table.assignee")} value={assignee} onChange={e => setAssignee(e.target.value)}>
        <option value="">{t("table.keep")}</option>
        <option value="none">{t("table.nobody")}</option>
        {members.map(m => (
          <option key={m.subject} value={m.subject}>
            {person(m.subject)}
          </option>
        ))}
      </Select>
      <Input
        label={t("table.deadline")}
        type="date"
        disabled={deadline === "none"}
        value={deadline === "none" ? "" : deadline}
        onChange={e => setDeadline(e.target.value)}
      />
      <label>
        <input
          type="checkbox"
          checked={deadline === "none"}
          onChange={e => setDeadline(e.target.checked ? "none" : "")}
        />{" "}
        {t("common.noDeadline")}
      </label>
      <Button type="submit" variant="primary" busy={busy} disabled={Object.keys(change).length === 0}>
        {t("table.apply", {count})}
      </Button>
      <Button variant="ghost" icon={X} onClick={onClear}>
        {t("table.clearSelection")}
      </Button>
    </form>
  );
}
