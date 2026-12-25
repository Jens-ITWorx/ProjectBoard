import {describe, expect, it} from "vitest";
import {en} from "./en";
import {nl} from "./nl";
import {daysUntil, detectLanguage, formatDate, formatDateTime, formatNumber, translate} from "./core";

function leaves(value: unknown, prefix = ""): string[] {
  return Object.entries(value as Record<string, unknown>).flatMap(([k, v]) =>
    typeof v === "string" ? [prefix + k] : leaves(v, `${prefix}${k}.`),
  );
}
const placeholders = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort();
function get(obj: unknown, path: string): string {
  return path.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown>)[k], obj) as string;
}

describe("catalogs", () => {
  it("have the same keys", () => expect(leaves(nl).sort()).toEqual(leaves(en).sort()));
  it("use the same placeholders and plural forms", () => {
    for (const key of leaves(en)) {
      expect(placeholders(get(nl, key)), key).toEqual(placeholders(get(en, key)));
      expect(get(nl, key).includes("|"), key).toBe(get(en, key).includes("|"));
    }
  });
  it("have no empty strings", () => {
    for (const key of leaves(nl)) expect(get(nl, key).trim(), key).not.toBe("");
  });
});

describe("translate", () => {
  it("fills placeholders", () =>
    expect(translate(en, "errors.forTask", {message: "Refused.", task: "PB-0001"})).toBe("Refused. (PB-0001)"));
  it("picks plural forms", () => {
    expect(translate(nl, "activity.unread", {count: 1})).toBe("1 ongelezen wijziging");
    expect(translate(nl, "activity.unread", {count: 4})).toBe("4 ongelezen wijzigingen");
  });
  it("falls back to the key", () => expect(translate(en, "nope.missing" as never)).toBe("nope.missing"));
});

describe("language detection", () => {
  it("prefers the stored choice", () => expect(detectLanguage("en", ["nl-BE"])).toBe("en"));
  it("uses the browser language", () => {
    expect(detectLanguage(null, ["nl-BE", "en"])).toBe("nl");
    expect(detectLanguage("xx", ["fr-BE"])).toBe("en");
  });
});

describe("formatting", () => {
  it("formats calendar dates without shifting the day", () => {
    expect(formatDate("2026-12-10", "nl")).toBe("10 dec 2026");
    expect(formatDate("2026-12-10", "en")).toBe("10 Dec 2026");
  });
  it("shows timestamps in Brussels time on a 24-hour clock", () => {
    expect(formatDateTime("2026-07-01T12:05:00Z", "nl")).toMatch(/1 jul 2026.*14:05/);
    expect(formatDateTime("2026-12-01T23:30:00Z", "en")).toMatch(/2 Dec 2026.*00:30/);
  });
  it("uses Belgian number separators", () => expect(formatNumber(1234.5, "nl")).toBe("1.234,5"));
  it("counts days in Brussels", () => {
    const now = new Date("2026-12-10T23:30:00Z"); // already 11 Dec in Brussels
    expect(daysUntil("2026-12-11", now)).toBe(0);
    expect(daysUntil("2026-12-10", now)).toBe(-1);
  });
});

describe("relative time", () => {
  const now = new Date("2026-12-10T12:00:00Z");
  it("describes recent moments", async () => {
    const {formatRelative} = await import("./core");
    expect(formatRelative("2026-12-10T11:55:00Z", "en", now)).toBe("5 minutes ago");
    expect(formatRelative("2026-12-10T11:55:00Z", "nl", now)).toBe("5 minuten geleden");
    expect(formatRelative("2026-12-10T11:59:58Z", "en", now)).toBe("now");
  });
  it("describes calendar dates by day", async () => {
    const {formatRelative} = await import("./core");
    expect(formatRelative("2026-12-11", "en", now)).toBe("tomorrow");
    expect(formatRelative("2026-12-09", "nl", now)).toBe("gisteren");
    expect(formatRelative("2027-01-20", "en", now)).toBe("20 Jan 2027");
  });
});
