/**
 * Calendar dates as people in the workspace see them. ProjectBoard is used in Belgium, so "today" is the date in
 * Europe/Brussels, not the browser's or the server's zone (PB-1404, PB-1405).
 */
import {TIME_ZONE} from "./i18n/core";

export const WORKSPACE_TIME_ZONE = TIME_ZONE;

/** YYYY-MM-DD of `now` in the workspace time zone. */
export function todayISO(now: Date = new Date(), timeZone = WORKSPACE_TIME_ZONE): string {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", {timeZone, year: "numeric", month: "2-digit", day: "2-digit"}).format(now);
}

/** Adds days to a YYYY-MM-DD date without time-zone or daylight-saving effects. */
export function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d + days));
  return date.toISOString().slice(0, 10);
}

/** 0 = Monday … 6 = Sunday, for a YYYY-MM-DD date. */
export function weekday(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
}

/** A real calendar date in YYYY-MM-DD form (rejects 2026-02-30). */
export function isRealDate(iso: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return false;
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d;
}
