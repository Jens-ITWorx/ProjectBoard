import {Eraser, LogOut, Monitor, Moon, Sun} from "lucide-react";
import {useNavigate, useParams} from "react-router";
import {languages, useI18n, type Lang} from "../i18n";
import {paths, workspaceTabs} from "../routes";
import {Members} from "./Members";
import {RoleLabel} from "./RoleLabel";
import {Templates} from "./Templates";
import {useShell} from "../shell/Layout";
import {Page} from "../shell/Page";
import {Button, ConfirmButton, Select, Tabs} from "../ui";
import {usePreferences, type Density, type Motion, type Theme} from "../ui/preferences";

export function Settings({user, onSignOut, onForget}: {user: string; onSignOut: () => void; onForget: () => void}) {
  const {t} = useI18n();
  const navigate = useNavigate();
  const {wid, workspace} = useShell();
  const {tab} = useParams();
  const active = workspaceTabs.find(x => x === tab) ?? "appearance";
  const labels = {
    appearance: t("settings.appearance"),
    members: t("settings.members"),
    templates: t("planning.templates"),
    account: t("settings.account"),
  };
  return (
    <Page title={t("settings.title")}>
      <div className="settings">
        <Tabs
          label={t("settings.title")}
          tabs={workspaceTabs.map(id => ({id, label: labels[id]}))}
          active={active}
          onChange={id => navigate(paths.settings(wid, id), {replace: true})}
        >
          {active === "appearance" && <Appearance />}
          {active === "members" && <Members wid={wid} myRole={workspace?.role ?? ""} />}
          {active === "templates" && <Templates />}
          {active === "account" && (
            <>
              <p>{t("settings.signedInAs", {user})}</p>
              {workspace && (
                <p>
                  {workspace.name} <RoleLabel role={workspace.role} />
                </p>
              )}
              <p className="actions">
                <Button icon={LogOut} onClick={onSignOut}>
                  {t("app.signOut")}
                </Button>
                <ConfirmButton
                  variant="ghost"
                  icon={Eraser}
                  title={t("settings.forgetTitle")}
                  message={t("settings.forgetText")}
                  confirmLabel={t("settings.forgetConfirm")}
                  onConfirm={onForget}
                >
                  {t("settings.forget")}
                </ConfirmButton>
              </p>
              <p className="meta">{t("settings.forgetHint")}</p>
            </>
          )}
        </Tabs>
      </div>
    </Page>
  );
}

const themes: {
  id: Theme;
  icon: typeof Sun;
  label: "settings.themeLight" | "settings.themeDark" | "settings.themeSystem";
}[] = [
  {id: "light", icon: Sun, label: "settings.themeLight"},
  {id: "dark", icon: Moon, label: "settings.themeDark"},
  {id: "system", icon: Monitor, label: "settings.themeSystem"},
];

function Appearance() {
  const {t, lang, setLang} = useI18n();
  const prefs = usePreferences();
  return (
    <>
      <fieldset className="themes">
        <legend>{t("settings.theme")}</legend>
        {themes.map(({id, icon: Icon, label}) => (
          <label key={id} className={"theme-choice " + id}>
            <input type="radio" name="theme" checked={prefs.theme === id} onChange={() => prefs.setTheme(id)} />
            <span className="theme-picture" aria-hidden>
              <i />
              <i />
              <i />
            </span>
            <span className="theme-name">
              <Icon size={15} aria-hidden /> {t(label)}
            </span>
          </label>
        ))}
      </fieldset>
      <div className="form-row">
        <Select label={t("settings.language")} value={lang} onChange={e => setLang(e.target.value as Lang)}>
          {languages.map(l => (
            <option key={l.code} value={l.code} lang={l.code}>
              {l.label}
            </option>
          ))}
        </Select>
        <Select
          label={t("settings.density")}
          value={prefs.density}
          onChange={e => prefs.setDensity(e.target.value as Density)}
        >
          <option value="comfortable">{t("settings.comfortable")}</option>
          <option value="compact">{t("settings.compact")}</option>
        </Select>
        <Select
          label={t("settings.motion")}
          value={prefs.motion}
          onChange={e => prefs.setMotion(e.target.value as Motion)}
        >
          <option value="system">{t("settings.motionSystem")}</option>
          <option value="on">{t("settings.motionOn")}</option>
          <option value="off">{t("settings.motionOff")}</option>
        </Select>
      </div>
    </>
  );
}
