import {describe, expect, it} from "vitest";
import {byUrgency, columnsOf, viewQuery, type BoardTask} from "./boardModel";

const card: BoardTask = {
  id: "1",
  project_id: "p",
  project: "P",
  key: "P-0001",
  title: "Test",
  status: "ready",
  priority: "normal",
  assignee: null,
  due_date: null,
  milestone_id: null,
  board_position: null,
  blocked: false,
  checklist_done: 0,
  checklist_total: 0,
  comments: 0,
};

describe("saved views", () => {
  it("restores the filters and opens views of the former lists on the board (PB-1701)", () => {
    const view = {id: "a", name: "Late", mode: "all", status: null, only: "overdue"} as const;
    expect(viewQuery(view)).toBe("only=overdue");
    expect(viewQuery({...view, project: "p", status: "ready"})).toBe("project=p&status=ready&only=overdue");
    expect(viewQuery({...view, mode: "inbox", only: null})).toBe("status=inbox");
    expect(viewQuery({...view, mode: "mine", status: "in_progress", only: null})).toBe("who=me&status=in_progress");
    expect(viewQuery({...view, mode: "focus", only: null})).toBe("mode=focus");
    expect(viewQuery({...view, mode: "focus"})).toBe("mode=focus&only=overdue");
  });
});

describe("the board of all projects", () => {
  it("puts the most urgent card of every column first", () => {
    const rows: BoardTask[] = [
      {...card, id: "later", due_date: "2026-02-01"},
      {...card, id: "none"},
      {...card, id: "sooner", due_date: "2026-01-01", project: "Z"},
      {...card, id: "critical", priority: "critical"},
      {...card, id: "elsewhere", status: "done"},
    ];
    const columns = columnsOf(rows, byUrgency);
    expect(columns.get("ready")!.map(x => x.id)).toEqual(["critical", "sooner", "later", "none"]);
    expect(columns.get("done")!.map(x => x.id)).toEqual(["elsewhere"]);
    expect(columns.get("backlog")).toBeUndefined();
  });
});
