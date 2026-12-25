import {expect, it} from "vitest";
import type {Stats} from "../api/queries";
import {idle, risk} from "./ProjectCard";

const now = Date.parse("2026-12-17T14:00:00Z");
const stats: Stats = {
  id: "p",
  name: "Project",
  status: "active",
  flow: {inbox: 0, backlog: 0, ready: 1, in_progress: 0, verification: 0, done: 1, cancelled: 0},
  done: 1,
  total: 2,
  last_activity: "2026-12-03T14:00:00Z",
  milestone: null,
  overdue: 0,
  blocked: 0,
};

it("counts only unfinished projects with a known change at least fourteen days ago", () => {
  expect(idle(stats, now)).toBe(true);
  expect(idle(stats, now - 1)).toBe(false);
  expect(idle({...stats, last_activity: null}, now)).toBe(false);
  expect(idle({...stats, done: 2}, now)).toBe(false);
});
it("flags blockers, overdue work and missed milestones separately from inactivity", () => {
  expect(risk(stats)).toBe(0);
  expect(risk({...stats, blocked: 1})).toBe(1);
  expect(risk({...stats, overdue: 2})).toBe(2);
  expect(risk({...stats, milestone: {name: "Ship", due_date: "2001-01-01"}})).toBe(1);
});
