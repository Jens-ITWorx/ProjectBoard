import {describe, expect, it} from "vitest";
import {todayISO} from "../time";
import {matchPerson, parseDue, parseQuickAdd} from "./quickAdd";

const people = [
  {subject: "8f2c1d9e4b7a", name: "Jens Peeters"},
  {subject: "alice", name: "Alice Janssens"},
  {subject: "zoe", name: "Zoë De Smet"},
  {subject: "jan", name: "Jan Smets"},
];
const TODAY = "2026-12-11"; // a Friday

describe("quick add (PB-1404)", () => {
  it("keeps plain titles", () =>
    expect(parseQuickAdd("  Write release notes ")).toEqual({title: "Write release notes", problems: []}));

  it("understands the review's Dutch example", () =>
    expect(parseQuickAdd("Factuur sturen !hoog @Jens ^morgen", people, TODAY)).toEqual({
      title: "Factuur sturen",
      priority: "high",
      assignee: "8f2c1d9e4b7a",
      due: "2026-12-12",
      problems: [],
    }));

  it("reads English tokens and numeric priorities too", () => {
    expect(parseQuickAdd("Fix login !high @alice ^2026-12-20", people, TODAY)).toMatchObject({
      title: "Fix login",
      priority: "high",
      assignee: "alice",
      due: "2026-12-20",
    });
    expect(parseQuickAdd("!1 Outage").priority).toBe("critical");
    expect(parseQuickAdd("Storing !dringend").priority).toBe("critical");
  });

  it("flags tokens it does not understand instead of putting them in the title", () => {
    const parsed = parseQuickAdd("Deploy !belangrijk @piet ^gisteren ^2026-13-45", people, TODAY);
    expect(parsed.title).toBe("Deploy");
    expect(parsed.problems).toEqual([
      {token: "!belangrijk", reason: "priority"},
      {token: "@piet", reason: "person"},
      {token: "^gisteren", reason: "date"},
      {token: "^2026-13-45", reason: "date"},
    ]);
  });

  it("leaves embedded and escaped characters alone", () => {
    expect(parseQuickAdd("Say hi! to mail@example.com", people, TODAY)).toEqual({
      title: "Say hi! to mail@example.com",
      problems: [],
    });
    expect(parseQuickAdd("Lees \\!belangrijk en \\@team", people, TODAY)).toEqual({
      title: "Lees !belangrijk en @team",
      problems: [],
    });
  });

  it("can produce an empty title", () => expect(parseQuickAdd("!low").title).toBe(""));
});

describe("people", () => {
  it("matches full names, first names, unique prefixes and subjects, ignoring case and accents", () => {
    expect(matchPerson("jens", people)).toMatchObject({subject: "8f2c1d9e4b7a"});
    expect(matchPerson("JensPeeters", people)).toMatchObject({subject: "8f2c1d9e4b7a"});
    expect(matchPerson("jens.peeters", people)).toMatchObject({subject: "8f2c1d9e4b7a"});
    expect(matchPerson("zoe", people)).toMatchObject({subject: "zoe"});
    expect(matchPerson("smet", people)).toMatchObject({subject: "zoe"}); // a whole word wins over "Smets"
    expect(matchPerson("ali", people)).toMatchObject({subject: "alice"});
    expect(matchPerson("8f2c1d9e4b7a", people)).toMatchObject({subject: "8f2c1d9e4b7a"});
  });

  it("refuses ambiguous and unknown names", () => {
    expect(matchPerson("ja", people)).toBe("ambiguous"); // Janssens, Jan
    expect(matchPerson("piet", people)).toBe("none");
  });
});

describe("deadlines", () => {
  it("reads relative days, weekdays and offsets from today", () => {
    expect(parseDue("vandaag", TODAY)).toBe("2026-12-11");
    expect(parseDue("overmorgen", TODAY)).toBe("2026-12-13");
    expect(parseDue("maandag", TODAY)).toBe("2026-12-14");
    expect(parseDue("vrijdag", TODAY)).toBe("2026-12-18"); // the coming Friday, not today
    expect(parseDue("+3d", TODAY)).toBe("2026-12-14");
    expect(parseDue("+2w", TODAY)).toBe("2026-12-25");
  });

  it("reads Belgian day/month dates and rolls a past day into next year", () => {
    expect(parseDue("20/12", TODAY)).toBe("2026-12-20");
    expect(parseDue("3/1", TODAY)).toBe("2027-01-03");
    expect(parseDue("31-01-2027", TODAY)).toBe("2027-01-31");
    expect(parseDue("30/2", TODAY)).toBeNull();
  });

  it("uses the Brussels date around midnight", () => {
    // 23:30 UTC on 11 December is already 12 December in Brussels.
    expect(todayISO(new Date("2026-12-11T23:30:00Z"))).toBe("2026-12-12");
    expect(todayISO(new Date("2026-07-01T22:30:00Z"))).toBe("2026-07-02"); // summer time
  });
});
