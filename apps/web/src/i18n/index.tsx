import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from "react";
import {
  catalog,
  detectLanguage,
  formatDate,
  formatDateTime,
  formatNumber,
  formatRelative,
  loadCatalog,
  NO_MESSAGES,
  setActiveLanguage,
  translate,
  type Lang,
  type MessageKey,
  type Vars,
} from "./core";

export * from "./core";

// Preferences survive sign-out on purpose: they are not account data.
export const LANG_KEY = "pref:lang";

type I18n = {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: MessageKey, vars?: Vars) => string;
  date: (value: string | Date | null | undefined) => string;
  dateTime: (value: string | Date | null | undefined) => string;
  number: (value: number) => string;
  relative: (value: string | Date) => string;
};

const I18nContext = createContext<I18n | null>(null);

/** The language to start in: the stored choice, else the browser's. main.tsx loads its catalog before rendering. */
export function initialLanguage(): Lang {
  let stored: string | null = null;
  try {
    stored = localStorage.getItem(LANG_KEY);
  } catch {
    /* storage blocked */
  }
  return detectLanguage(stored, typeof navigator === "undefined" ? [] : (navigator.languages ?? [navigator.language]));
}

export function I18nProvider({children, initial}: {children: ReactNode; initial?: Lang}) {
  const [lang, setLangState] = useState<Lang>(() => initial ?? initialLanguage());
  // Re-renders when a catalog that was not there at first render arrives.
  const [, setArrived] = useState(0);
  const requested = useRef(lang);
  setActiveLanguage(lang);
  useEffect(() => {
    document.documentElement.lang = lang;
    if (!catalog(lang))
      void loadCatalog(lang).then(
        () => setArrived(n => n + 1),
        () => {},
      );
  }, [lang]);
  // The switch waits for the new catalog, so the page never shows keys in between.
  const setLang = useCallback((next: Lang) => {
    try {
      localStorage.setItem(LANG_KEY, next);
    } catch {
      /* storage blocked */
    }
    requested.current = next;
    if (catalog(next)) return setLangState(next);
    loadCatalog(next).then(
      () => requested.current === next && setLangState(next),
      () => {},
    );
  }, []);
  const messages = catalog(lang) ?? NO_MESSAGES;
  const value = useMemo<I18n>(
    () => ({
      lang,
      setLang,
      t: (key, vars) => translate(messages, key, vars),
      date: v => formatDate(v, lang),
      dateTime: v => formatDateTime(v, lang),
      number: v => formatNumber(v, lang),
      relative: v => formatRelative(v, lang),
    }),
    [lang, setLang, messages],
  );
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n must be used inside I18nProvider");
  return value;
}
