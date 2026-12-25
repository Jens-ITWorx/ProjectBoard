import type {Messages} from "./en";

export type Lang = "en" | "nl";
export const languages: {code: Lang; label: string}[] = [
  {code: "en", label: "English"},
  {code: "nl", label: "Nederlands"},
];

// Only the language on screen is in memory: the other catalog loads when someone switches to it.
const loaded: Partial<Record<Lang, Messages>> = {};
const loading: Partial<Record<Lang, Promise<Messages>>> = {};
const loaders: Record<Lang, () => Promise<Messages>> = {
  en: () => import("./en").then(m => m.en),
  nl: () => import("./nl").then(m => m.nl),
};
/** A language's catalog once it has loaded. */
export const catalog = (lang: Lang): Messages | undefined => loaded[lang];
/** Makes a catalog available at once, without loading it (tests use this). */
export function registerCatalog(lang: Lang, messages: Messages) {
  loaded[lang] = messages;
}
/** Loads a language's catalog once; a failed load can be tried again. */
export function loadCatalog(lang: Lang): Promise<Messages> {
  const ready = loaded[lang];
  if (ready) return Promise.resolve(ready);
  return (loading[lang] ??= loaders[lang]().then(
    messages => (loaded[lang] = messages),
    error => {
      delete loading[lang];
      throw error;
    },
  ));
}
/** Until a catalog is there, keys stand in for their text. */
export const NO_MESSAGES = {} as Messages;
/** Locale used for dates and numbers. Times are always shown in Europe/Brussels. */
export const locales: Record<Lang, string> = {en: "en-GB", nl: "nl-BE"};
/** PB-1405: the workspace time zone, set at build time from PROJECTBOARD_TIME_ZONE (same as the API). */
export const TIME_ZONE: string = import.meta.env.VITE_TIME_ZONE || "Europe/Brussels";

// Dot paths to every string in the catalog, e.g. "tasks.add".
type Paths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Paths<T[K], `${P}${K}.`>;
}[keyof T & string];
export type MessageKey = Paths<Messages>;
export type Vars = Record<string, string | number>;

/** Look up a key, pick the singular/plural form ("one|many") by `count`, and fill in {placeholders}. */
export function translate(messages: Messages, key: MessageKey, vars: Vars = {}): string {
  let value: unknown = messages;
  for (const part of key.split(".")) value = (value as Record<string, unknown> | undefined)?.[part];
  let text = typeof value === "string" ? value : key;
  if (text.includes("|")) {
    const [one, many] = text.split("|");
    text = Number(vars.count) === 1 ? one : many;
  }
  return text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
}

export function detectLanguage(stored: string | null, browser: readonly string[]): Lang {
  if (stored === "en" || stored === "nl") return stored;
  return browser.some(l => l.toLowerCase().startsWith("nl")) ? "nl" : "en";
}

// The language that non-React code (error texts) should use; kept in step by I18nProvider.
let active: Lang = "en";
export const activeLanguage = () => active;
export const setActiveLanguage = (lang: Lang) => {
  active = lang;
};
export const activeMessages = (): Messages => loaded[active] ?? loaded.en ?? loaded.nl ?? NO_MESSAGES;

function asDate(value: string | number | Date): Date | null {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "10 Dec 2026" / "10 dec 2026". A plain YYYY-MM-DD is a calendar date and is not shifted by time zones. */
export function formatDate(value: string | Date | null | undefined, lang: Lang): string {
  if (!value) return "";
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const [y, m, d] = value.split("-").map(Number);
    return new Intl.DateTimeFormat(locales[lang], {
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    }).format(Date.UTC(y, m - 1, d));
  }
  const date = asDate(value);
  return date
    ? new Intl.DateTimeFormat(locales[lang], {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: TIME_ZONE,
      }).format(date)
    : String(value);
}

/** "10 Dec 2026, 14:32" in Brussels time, 24-hour clock. */
export function formatDateTime(value: string | Date | null | undefined, lang: Lang): string {
  if (!value) return "";
  const date = asDate(value);
  return date
    ? new Intl.DateTimeFormat(locales[lang], {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
        timeZone: TIME_ZONE,
      }).format(date)
    : String(value);
}

export function formatNumber(value: number, lang: Lang): string {
  return new Intl.NumberFormat(locales[lang]).format(value);
}

/** Days from today (Brussels) to a YYYY-MM-DD date: negative when overdue. */
export function daysUntil(day: string, now: Date = new Date()): number {
  const today = new Intl.DateTimeFormat("en-CA", {timeZone: TIME_ZONE}).format(now);
  return Math.round((Date.parse(day.slice(0, 10)) - Date.parse(today)) / 86_400_000);
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** "5 minutes ago", "in 2 days", "yesterday". Calendar dates (YYYY-MM-DD) are compared by day in Brussels. */
export function formatRelative(value: string | Date, lang: Lang, now: Date = new Date()): string {
  const rtf = new Intl.RelativeTimeFormat(locales[lang], {numeric: "auto"});
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const days = daysUntil(value, now);
    return Math.abs(days) < 7 ? rtf.format(days, "day") : formatDate(value, lang);
  }
  const date = asDate(value);
  if (!date) return String(value);
  const seconds = (date.getTime() - now.getTime()) / 1000;
  for (const [unit, size] of UNITS) if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  return rtf.format(0, "second");
}
