import {Languages} from "lucide-react";
import {languages, useI18n, type Lang} from "../i18n";

/** Compact language switch for the signed-out screen; signed in, the language is chosen in Settings (PB-1417). */
export function LanguageSelect() {
  const {lang, setLang, t} = useI18n();
  return (
    <label className="switcher lang-switch">
      <Languages size={16} aria-hidden />
      <select aria-label={t("app.language")} value={lang} onChange={e => setLang(e.target.value as Lang)}>
        {languages.map(l => (
          <option key={l.code} value={l.code} lang={l.code}>
            {l.label}
          </option>
        ))}
      </select>
    </label>
  );
}
