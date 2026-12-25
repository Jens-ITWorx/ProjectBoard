import type {Project, Stats} from "./api/queries";

/** Up to this many projects, everything is shown everywhere; above it, places that are not the gallery choose. */
export const FEW = 10;

/** Two letters that stand for a project: from its key, or from its name when the key is a letter and a number. */
export function projectMark(p: Pick<Project, "key" | "name">): string {
  if (/^[A-Z]{2}/.test(p.key)) return p.key.slice(0, 2);
  const words = p.name.match(/[\p{L}\p{N}]+/gu) ?? [];
  const [first = p.key, second] = words;
  const letters = second ? first.charAt(0) + second.charAt(0) : first.slice(0, 2);
  return letters.toUpperCase();
}

/**
 * Favourites first, then by name, split in projects you work in and the rest (PB-1703). A workspace fed by a Git server
 * can hold dozens of projects without a single task; those should not push the few that matter out of sight.
 */
export function splitProjects<P extends Project>(
  projects: P[],
  {
    stats,
    favorites,
    lang,
    keep,
    prioritizeAttention = false,
  }: {stats?: Stats[]; favorites: Set<string>; lang: string; keep?: string | null; prioritizeAttention?: boolean},
): {main: P[]; rest: P[]} {
  // Today promotes urgent work without changing the order elsewhere or overriding an explicit favourite.
  const figures = new Map(prioritizeAttention ? stats?.map(s => [s.id, s]) : undefined);
  const attention = (a: P, b: P) => {
    const first = figures.get(a.id),
      second = figures.get(b.id);
    return (second?.overdue ?? 0) - (first?.overdue ?? 0) || (second?.blocked ?? 0) - (first?.blocked ?? 0);
  };
  const live = projects
    .filter(p => p.status !== "archived")
    .sort(
      (a, b) =>
        Number(favorites.has(b.id)) - Number(favorites.has(a.id)) ||
        attention(a, b) ||
        a.name.localeCompare(b.name, lang, {numeric: true}),
    );
  if (live.length <= FEW) return {main: live, rest: []};
  const busy = new Set(stats?.filter(s => s.total > 0).map(s => s.id));
  const inMain = (p: P) => favorites.has(p.id) || busy.has(p.id) || p.id === keep;
  return {main: live.filter(inMain), rest: live.filter(p => !inMain(p))};
}
