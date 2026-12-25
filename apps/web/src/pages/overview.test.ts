import {describe, expect, it} from "vitest";
import {todayList} from "./Overview";
import type {DashTask} from "../api/dashboard";

const task = (id: string): DashTask => ({
  id,
  project_id: "p",
  project: "Project",
  key: "P-" + id,
  title: "Taak " + id,
  status: "in_progress",
  priority: "normal",
  assignee: null,
  due_date: null,
  waiting_on: [],
});

describe("todayList (PB-1419)", () => {
  it("lists every task once, under its most urgent reason", () => {
    const a = task("1"),
      b = task("2"),
      c = task("3");
    const list = todayList({focus: [a, b, c], overdue: [b], blocked: [], review: [a, b]});
    expect(list.map(x => [x.task.id, x.why])).toEqual([
      ["2", "overdue"],
      ["1", "review"],
      ["3", "focus"],
    ]);
  });

  it("is empty when nothing needs attention", () => {
    expect(todayList({focus: [], overdue: [], blocked: [], review: []})).toEqual([]);
  });
});
