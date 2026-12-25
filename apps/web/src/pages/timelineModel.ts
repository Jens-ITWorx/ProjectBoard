// Geometry of the timeline (PB-1701): calendar days as whole numbers, so nothing shifts with the clock or the zone.

export const scales = ["week", "month", "quarter"] as const;
export type Scale = (typeof scales)[number];
/** Width of one day in pixels. */
export const DAY: Record<Scale, number> = {week: 46, month: 15, quarter: 5};

export const toDay = (iso: string) => {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / 864e5);
};
export const toISO = (day: number) => new Date(day * 864e5).toISOString().slice(0, 10);

/** Furthest the line reaches from today. A date beyond it stands at the edge; its label still says the real day. */
export const REACH = 1100;

/** First and last day to draw: every date with some room around it, and never less than about a screen. */
export function span(dates: string[], today: string, scale: Scale): {from: number; to: number} {
  const now = toDay(today);
  const days = dates.map(toDay).map(d => Math.min(Math.max(d, now - REACH), now + REACH));
  const room = Math.round(240 / DAY[scale]);
  const least = Math.round(1800 / DAY[scale]);
  let from = Math.min(now, ...days) - room;
  // Start on a Monday, so weeks line up (1970-01-01 was a Thursday).
  from -= (((from + 3) % 7) + 7) % 7;
  return {from, to: Math.max(from + least, Math.max(now, ...days) + room + Math.round(220 / DAY[scale]))};
}

/** Puts items in as few rows as needed: each goes in the first row where the previous one has ended. */
export function pack<T extends {x: number}>(
  items: T[],
  width: number,
  gap = 8,
): {rows: number; placed: (T & {row: number})[]} {
  const ends: number[] = [];
  const placed = [...items]
    .sort((a, b) => a.x - b.x)
    .map(item => {
      let row = ends.findIndex(end => end <= item.x);
      if (row < 0) row = ends.length;
      ends[row] = item.x + width + gap;
      return {...item, row};
    });
  return {rows: ends.length, placed};
}

export type Tick = {day: number; days: number; kind: "month" | "quarter" | "week" | "day"};
/** The two header rows: months (or quarters) above, weeks or days below. */
export function ticks(from: number, to: number, scale: Scale): {upper: Tick[]; lower: Tick[]} {
  const upper: Tick[] = [];
  const step = scale === "quarter" ? 3 : 1;
  const start = new Date(from * 864e5);
  let y = start.getUTCFullYear();
  let m = start.getUTCMonth() - (start.getUTCMonth() % step);
  for (;;) {
    const a = Math.max(from, Date.UTC(y, m, 1) / 864e5);
    const b = Math.min(to, Date.UTC(y, m + step, 1) / 864e5);
    if (a >= to) break;
    upper.push({day: a, days: b - a, kind: scale === "quarter" ? "quarter" : "month"});
    m += step;
    if (m > 11) {
      m -= 12;
      y++;
    }
  }
  const lower: Tick[] = [];
  if (scale === "quarter")
    for (const q of upper) {
      const d = new Date(q.day * 864e5);
      for (let n = d.getUTCMonth(); ; n++) {
        const a = Math.max(q.day, Date.UTC(d.getUTCFullYear(), n, 1) / 864e5);
        const b = Math.min(q.day + q.days, Date.UTC(d.getUTCFullYear(), n + 1, 1) / 864e5);
        if (a >= q.day + q.days) break;
        lower.push({day: a, days: b - a, kind: "month"});
      }
    }
  else
    for (let day = from; day < to; day += scale === "week" ? 1 : 7)
      lower.push({day, days: scale === "week" ? 1 : Math.min(7, to - day), kind: scale === "week" ? "day" : "week"});
  return {upper, lower};
}
