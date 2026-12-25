import {useState} from "react";
import {useI18n} from "./i18n";
import {Button} from "./ui";

/**
 * The session ended while someone was working. Signing in again happens in a small window, so this page and
 * everything typed on it stay; only when that does not work, this window can go to the sign-in page itself.
 */
export function SessionBanner({onWindow, onRedirect}: {onWindow: () => Promise<unknown>; onRedirect: () => void}) {
  const {t} = useI18n();
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  return (
    <div role="alert" className="session-banner">
      <span>
        {t("app.sessionExpired")} {t(state === "failed" ? "app.signInWindowFailed" : "app.signInWindowHint")}
      </span>
      <Button
        variant="primary"
        busy={state === "busy"}
        onClick={() => {
          setState("busy");
          // On success the renewed session removes this banner.
          onWindow().then(
            () => setState("idle"),
            () => setState("failed"),
          );
        }}
      >
        {t("app.signInAgain")}
      </Button>
      {state === "failed" && <Button onClick={onRedirect}>{t("app.signInHere")}</Button>}
    </div>
  );
}
