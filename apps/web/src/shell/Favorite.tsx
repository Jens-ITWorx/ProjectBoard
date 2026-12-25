import {createContext, useState, useContext, useEffect, type ReactNode} from "react";
import {Star} from "lucide-react";
import {useI18n} from "../i18n";

export type Bookmark = {kind: "task" | "project"; id: string; pid?: string};
type Store = {wid: string; items: Bookmark[]; toggle: (item: Bookmark) => void};
const context = createContext<Store>({wid: "", items: [], toggle: () => {}});
const valid = (s: unknown) => typeof s === "string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(s);
export function readFavorites(raw: string | null): Bookmark[] {
  try {
    const data = JSON.parse(raw ?? "[]");
    return Array.isArray(data)
      ? data
          .filter(v => v && valid(v.id) && (v.kind === "project" || (v.kind === "task" && valid(v.pid))))
          .slice(0, 100)
      : [];
  } catch {
    return [];
  }
}
function load(key: string) {
  try {
    return readFavorites(localStorage.getItem(key));
  } catch {
    return [];
  }
}
export function FavoritesProvider({wid, account, children}: {wid: string; account: string; children: ReactNode}) {
  const key = "pref:stars:" + encodeURIComponent(account) + ":" + wid;
  const [items, set] = useState(() => load(key));
  const [issue, warn] = useState("");
  const {t} = useI18n();
  useEffect(() => {
    const sync = (e: StorageEvent) => {
      if (e.key === key) set(readFavorites(e.newValue));
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [key]);
  function toggle(item: Bookmark) {
    const filtered = items.filter(v => v.id !== item.id || v.kind !== item.kind);
    const next = filtered.length === items.length ? [item, ...items] : filtered;
    if (next.length > 100) {
      warn(t("shell.favoritesFull"));
      return;
    }
    set(next);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      warn("");
    } catch {
      warn(t("shell.favoritesVolatile"));
    }
  }
  return (
    <context.Provider value={{wid, items, toggle}}>
      {issue && <p role="alert">{issue}</p>}
      {children}
    </context.Provider>
  );
}
export function useFavorites(wid: string) {
  const store = useContext(context);
  return store.wid === wid ? store.items : [];
}
export function Favorite({wid, ...item}: Bookmark & {wid: string}) {
  const {toggle} = useContext(context);
  const pressed = useFavorites(wid).some(v => v.id === item.id && v.kind === item.kind);
  const {t} = useI18n();
  const label = t(pressed ? "shell.removeFavorite" : "shell.addFavorite");
  return (
    <button
      type="button"
      className="favorite"
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      onClick={() => toggle(item)}
    >
      <Star size={16} aria-hidden fill={pressed ? "currentColor" : "none"} />
    </button>
  );
}
