import {describe, expect, it} from "vitest";
import {applyMove, byPosition, columnsOf, initials, matchesOnly, restoreCard, type BoardTask} from "./boardModel";

const task = (
  key: string,
  project: string,
  status: BoardTask["status"],
  board_position: number | null = null,
): BoardTask => ({
  id: key,
  project_id: project,
  project: project === "p2" ? "Alpha site" : "Website",
  key,
  title: key,
  priority: "normal",
  status,
  board_position,
  assignee: null,
  due_date: null,
  milestone_id: null,
  blocked: false,
  checklist_done: 0,
  checklist_total: 0,
  comments: 0,
});

const keys = (rows: BoardTask[], project: string, status: BoardTask["status"]) =>
  (
    columnsOf(
      rows.filter(x => x.project_id === project),
      byPosition,
    ).get(status) ?? []
  ).map(x => x.key);

describe("board model", () => {
  const rows = [
    task("W-2", "p1", "backlog"),
    task("W-10", "p1", "backlog", 0),
    task("W-3", "p1", "ready"),
    task("A-1", "p2", "backlog"),
  ];

  it("orders cards by position, then key", () => {
    expect(keys(rows, "p1", "backlog")).toEqual(["W-10", "W-2"]);
  });
  it("moves a card within a column", () =>
    expect(keys(applyMove(rows, "W-2", "backlog", "W-10"), "p1", "backlog")).toEqual(["W-2", "W-10"]));
  it("moves a card to another column at a position or at the end", () => {
    const moved = applyMove(rows, "W-3", "backlog", "W-2");
    expect(keys(moved, "p1", "backlog")).toEqual(["W-10", "W-3", "W-2"]);
    expect(keys(moved, "p1", "ready")).toEqual([]);
    expect(keys(applyMove(rows, "W-3", "backlog", null), "p1", "backlog")).toEqual(["W-10", "W-2", "W-3"]);
  });
  it("keeps other projects untouched and does not mutate its input", () => {
    const moved = applyMove(rows, "W-2", "backlog", "W-10");
    expect(moved.find(x => x.id === "A-1")).toBe(rows[3]);
    expect(rows[0].board_position).toBeNull();
  });
  it("puts back only the refused card, in front of the card that followed it (M11)", () => {
    const moved = applyMove(applyMove(rows, "W-10", "ready", null), "W-2", "ready", null);
    const back = restoreCard(moved, rows[1], "W-2");
    // W-2 is no longer in the backlog, so W-10 returns with its own position; W-2 keeps its move.
    expect(keys(back, "p1", "backlog")).toEqual(["W-10"]);
    expect(keys(back, "p1", "ready")).toEqual(["W-3", "W-2"]);
    expect(keys(restoreCard(applyMove(rows, "W-10", "ready", null), rows[1], "W-2"), "p1", "backlog")).toEqual([
      "W-10",
      "W-2",
    ]);
  });
  it("makes initials", () => {
    expect(initials("alice")).toBe("AL");
    expect(initials("jan.peeters@example.com")).toBe("JP");
  });
});

describe("matchesOnly", () => {
  const base = {
    id: "1",
    project_id: "p",
    project: "P",
    key: "P-0001",
    title: "t",
    priority: "normal",
    status: "ready",
    board_position: null,
    assignee: null,
    due_date: null,
    milestone_id: null,
  } as BoardTask;
  const today = "2026-12-10";
  it("keeps open tasks only for open", () => {
    expect(matchesOnly(base, "open", today)).toBe(true);
    expect(matchesOnly({...base, status: "done"}, "open", today)).toBe(false);
    expect(matchesOnly({...base, status: "cancelled"}, "open", today)).toBe(false);
  });
  it("blocked needs the flag and an open status", () => {
    expect(matchesOnly(base, "blocked", today)).toBe(false);
    expect(matchesOnly({...base, blocked: true}, "blocked", today)).toBe(true);
    expect(matchesOnly({...base, blocked: true, status: "done"}, "blocked", today)).toBe(false);
  });
  it("overdue means a deadline before today on an open task", () => {
    expect(matchesOnly({...base, due_date: "2026-12-09"}, "overdue", today)).toBe(true);
    expect(matchesOnly({...base, due_date: today}, "overdue", today)).toBe(false);
    expect(matchesOnly({...base, due_date: "2026-12-01", status: "done"}, "overdue", today)).toBe(false);
  });
  it("no filter keeps everything", () => {
    expect(matchesOnly({...base, status: "done"}, "", today)).toBe(true);
  });
});
