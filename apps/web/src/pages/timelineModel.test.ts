import {describe, expect, it} from "vitest";
import {pack, REACH, span, ticks, toDay, toISO} from "./timelineModel";

describe("timeline geometry (PB-1701)", () => {
  it("counts calendar days, also over the switch to summer time", () => {
    expect(toISO(toDay("2026-03-29"))).toBe("2026-03-29");
    expect(toDay("2026-03-30") - toDay("2026-03-28")).toBe(2);
  });

  it("draws every date and today, from a Monday, and stops at a far-away year", () => {
    const line = span(["2026-11-02", "9998-01-01"], "2026-12-14", "month");
    expect(line.from).toBeLessThan(toDay("2026-11-02"));
    expect(new Date(line.from * 864e5).getUTCDay()).toBe(1);
    expect(line.to).toBeGreaterThan(toDay("2026-12-14") + REACH);
    expect(line.to).toBeLessThan(toDay("2026-12-14") + REACH + 100);
  });

  it("stacks cards only where they would overlap", () => {
    const {rows, placed} = pack([{x: 300}, {x: 0}, {x: 50}], 100);
    expect(rows).toBe(2);
    expect(placed.map(p => [p.x, p.row])).toEqual([
      [0, 0],
      [50, 1],
      [300, 0],
    ]);
  });

  it.each(["week", "month", "quarter"] as const)("has header cells without gaps on the %s scale", scale => {
    const {from, to} = span([], "2026-12-14", scale);
    const {upper, lower} = ticks(from, to, scale);
    for (const row of [upper, lower]) {
      expect(row[0].day).toBe(from);
      row.slice(1).forEach((cell, i) => expect(cell.day).toBe(row[i].day + row[i].days));
      const last = row[row.length - 1];
      expect(last.day + last.days).toBe(to);
    }
  });
});
