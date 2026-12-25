import type {Schemas, TaskStatus} from "../api/queries";

export type BoardTask = Schemas["PlannedCard"];

/** Cards in board order: by position (unplaced last), then by key. */
export function byPosition(a: BoardTask, b: BoardTask) {
  return (
    (a.board_position ?? Number.MAX_SAFE_INTEGER) - (b.board_position ?? Number.MAX_SAFE_INTEGER) ||
    a.key.localeCompare(b.key, undefined, {numeric: true})
  );
}

const RANK = {critical: 0, high: 1, normal: 2, low: 3};

/** Cards of several projects together have no shared positions: the most urgent first (PB-1701). */
export function byUrgency(a: BoardTask, b: BoardTask) {
  return (
    RANK[a.priority] - RANK[b.priority] ||
    (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999") ||
    a.project.localeCompare(b.project) ||
    byPosition(a, b)
  );
}

/** Cards per column, each column in order. */
export function columnsOf(tasks: BoardTask[], order: (a: BoardTask, b: BoardTask) => number) {
  const out = new Map<TaskStatus, BoardTask[]>();
  for (const x of tasks) {
    const column = out.get(x.status);
    if (column) column.push(x);
    else out.set(x.status, [x]);
  }
  for (const column of out.values()) column.sort(order);
  return out;
}

/**
 * The board after moving `id` into `status` of its own project, before `before` (null: at the end).
 * Used for the optimistic update: the order matches the server's. The numbers do not (the server stores spaced
 * positions and writes only the moved task, PB-1203); the refetch after the last move brings the real ones.
 */
export function applyMove(tasks: BoardTask[], id: string, status: TaskStatus, before: string | null): BoardTask[] {
  const moved = tasks.find(x => x.id === id);
  if (!moved) return tasks;
  const column = tasks
    .filter(x => x.project_id === moved.project_id && x.status === status && x.id !== id)
    .sort(byPosition);
  const at = before === null ? column.length : column.findIndex(x => x.id === before);
  column.splice(at < 0 ? column.length : at, 0, {...moved, status});
  const placed = new Map(column.map((x, i) => [x.id, {...x, board_position: i}]));
  return tasks.map(x => placed.get(x.id) ?? x);
}

/**
 * The board with one card put back where it was before a refused move (`snapshot` is the card as it was, `before`
 * the card that followed it there). Every other card stays as it is now, so other moves still in progress keep
 * their optimistic place.
 */
export function restoreCard(tasks: BoardTask[], snapshot: BoardTask, before: string | null): BoardTask[] {
  const follower = before !== null && tasks.find(x => x.id === before);
  if (follower && follower.project_id === snapshot.project_id && follower.status === snapshot.status)
    return applyMove(tasks, snapshot.id, snapshot.status, before);
  return tasks.map(x =>
    x.id === snapshot.id ? {...x, status: snapshot.status, board_position: snapshot.board_position} : x,
  );
}

/**
 * The element of a card. Compared as text instead of put in a selector: the id can come from the address (?task=) and
 * hold characters that would make the selector invalid.
 */
export const cardElement = (id: string, within = "") =>
  Array.from(document.querySelectorAll<HTMLElement>(`${within} [data-card-id]`)).find(el => el.dataset.cardId === id);

/** Initials for the assignee avatar: "alice" -> "AL", "Jan Peeters" -> "JP". */
export function initials(name: string) {
  const parts = name
    .replace(/@.*/, "")
    .split(/[\s._-]+/)
    .filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : (parts[0] ?? "?").slice(0, 2)).toUpperCase();
}

export type Only = "" | "open" | "blocked" | "overdue";

/** Filters behind the overview tiles; must match the counts of GET /workspaces/{wid}/dashboard. */
export function matchesOnly(x: BoardTask, only: Only, today: string) {
  const open = x.status !== "done" && x.status !== "cancelled";
  if (only === "open") return open;
  if (only === "blocked") return open && !!x.blocked;
  if (only === "overdue") return open && !!x.due_date && x.due_date < today;
  return true;
}

export type SavedView = Schemas["SavedViewOut"];

/** The board's query for a saved view. Views saved on the former Inbox, Focus and My work lists open as filters. */
export function viewQuery(view: SavedView) {
  const params = new URLSearchParams();
  if (view.project) params.set("project", view.project);
  if (view.mode === "mine") params.set("who", "me");
  if (view.mode === "focus") params.set("mode", "focus");
  const status = view.mode === "inbox" ? "inbox" : view.status;
  if (status) params.set("status", status);
  if (view.only) params.set("only", view.only);
  return params.toString();
}
