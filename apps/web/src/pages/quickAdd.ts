import type {Priority} from "../api/queries";
import {addDays, isRealDate, todayISO, weekday} from "../time";

/**
 * Quick add with optional inline tokens, in Dutch or English (PB-1404):
 *   "Factuur sturen !hoog @jens ^vrijdag"  -> title, priority high, assignee Jens, deadline next Friday.
 * - Priority: !kritiek !hoog !normaal !laag (also !critical !high !normal !low, !dringend/!urgent, !1..!4).
 * - Person: @ followed by a member's name, first name, unique start of a name, or subject.
 * - Deadline: ^2026-12-20, ^20/12, ^20/12/2026, ^vandaag ^morgen ^overmorgen, ^maandag..^zondag (also English),
 *   ^+3d (days) or ^+2w (weeks).
 * A token that looks like one of these but is not understood is reported as a problem instead of ending up in
 * the title. Start a word with a backslash to keep it literally: "\!belangrijk" stays "!belangrijk".
 */
export type Problem = {token: string; reason: "priority" | "person" | "ambiguous" | "date"};
export type QuickAdd = {title: string; priority?: Priority; assignee?: string; due?: string; problems: Problem[]};
export type Person = {subject: string; name: string};

const PRIORITIES: Record<string, Priority> = {
  critical: "critical",
  kritiek: "critical",
  kritisch: "critical",
  urgent: "critical",
  dringend: "critical",
  high: "high",
  hoog: "high",
  normal: "normal",
  normaal: "normal",
  low: "low",
  laag: "low",
  "1": "critical",
  "2": "high",
  "3": "normal",
  "4": "low",
};

const WEEKDAYS: Record<string, number> = {
  maandag: 0,
  ma: 0,
  monday: 0,
  mon: 0,
  dinsdag: 1,
  di: 1,
  tuesday: 1,
  tue: 1,
  woensdag: 2,
  wo: 2,
  wednesday: 2,
  wed: 2,
  donderdag: 3,
  do: 3,
  thursday: 3,
  thu: 3,
  vrijdag: 4,
  vr: 4,
  friday: 4,
  fri: 4,
  zaterdag: 5,
  za: 5,
  saturday: 5,
  sat: 5,
  zondag: 6,
  zo: 6,
  sunday: 6,
  sun: 6,
};
const RELATIVE: Record<string, number> = {vandaag: 0, today: 0, morgen: 1, tomorrow: 1, overmorgen: 2};

/** Lower case without accents, spaces, dots, dashes or underscores: "Zoë De Smet" -> "zoedesmet". */
const fold = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .replace(/[\s._-]+/g, "");

/** The member a "@…" token means, or a problem. Exact matches win over prefixes. */
export function matchPerson(token: string, people: Person[]): Person | "none" | "ambiguous" {
  const want = fold(token);
  if (!want) return "none";
  const exact = people.filter(p => p.subject === token || fold(p.name) === want || fold(p.subject) === want);
  if (exact.length === 1) return exact[0];
  const words = (p: Person) => p.name.split(/\s+/).map(fold);
  const firstName = people.filter(p => words(p).includes(want));
  if (firstName.length === 1) return firstName[0];
  if (firstName.length > 1 || exact.length > 1) return "ambiguous";
  const prefix = people.filter(p => fold(p.name).startsWith(want) || words(p).some(w => w.startsWith(want)));
  return prefix.length === 1 ? prefix[0] : prefix.length > 1 ? "ambiguous" : "none";
}

/** The deadline a "^…" token means, as YYYY-MM-DD, or null. */
export function parseDue(token: string, today: string): string | null {
  const t = token.toLowerCase();
  if (t in RELATIVE) return addDays(today, RELATIVE[t]);
  if (t in WEEKDAYS) return addDays(today, (WEEKDAYS[t] - weekday(today) + 7) % 7 || 7);
  const offset = /^\+(\d{1,3})([dw])$/.exec(t);
  if (offset) return addDays(today, Number(offset[1]) * (offset[2] === "w" ? 7 : 1));
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return isRealDate(t) ? t : null;
  const dm = /^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}))?$/.exec(t);
  if (dm) {
    const pad = (n: string) => n.padStart(2, "0");
    const year = Number(today.slice(0, 4));
    let iso = `${dm[3] ?? year}-${pad(dm[2])}-${pad(dm[1])}`;
    // Without a year, a day that already passed this year means next year.
    if (!dm[3] && isRealDate(iso) && iso < today) iso = `${year + 1}-${pad(dm[2])}-${pad(dm[1])}`;
    return isRealDate(iso) ? iso : null;
  }
  return null;
}

export function parseQuickAdd(input: string, people: Person[] = [], today: string = todayISO()): QuickAdd {
  const result: QuickAdd = {title: "", problems: []};
  const words: string[] = [];
  for (const word of input.trim().split(/\s+/).filter(Boolean)) {
    if (/^\\[!@^]/.test(word)) {
      words.push(word.slice(1));
      continue;
    }
    const priority = /^!(\w+)$/.exec(word);
    const person = /^@(\S+)$/.exec(word);
    const due = /^\^(\S+)$/.exec(word);
    if (priority) {
      const value = PRIORITIES[priority[1].toLowerCase()];
      if (value) result.priority = value;
      else result.problems.push({token: word, reason: "priority"});
    } else if (person) {
      const match = matchPerson(person[1], people);
      if (typeof match === "object") result.assignee = match.subject;
      else result.problems.push({token: word, reason: match === "ambiguous" ? "ambiguous" : "person"});
    } else if (due) {
      const value = parseDue(due[1], today);
      if (value) result.due = value;
      else result.problems.push({token: word, reason: "date"});
    } else words.push(word);
  }
  result.title = words.join(" ");
  return result;
}
