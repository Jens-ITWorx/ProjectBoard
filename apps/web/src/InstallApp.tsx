import {useEffect, useState} from "react";
import {Download} from "lucide-react";
import {Button} from "./ui";
import {useI18n} from "./i18n";

type InstallEvent = Event & {prompt: () => Promise<void>; userChoice: Promise<{outcome: string}>};

/** Shows an install button only when the browser offers installation; otherwise renders nothing. */
export function InstallApp() {
  const {t} = useI18n();
  const [event, setEvent] = useState<InstallEvent | null>(null);
  useEffect(() => {
    const capture = (e: Event) => {
      e.preventDefault();
      setEvent(e as InstallEvent);
    };
    const done = () => setEvent(null);
    window.addEventListener("beforeinstallprompt", capture);
    window.addEventListener("appinstalled", done);
    return () => {
      window.removeEventListener("beforeinstallprompt", capture);
      window.removeEventListener("appinstalled", done);
    };
  }, []);
  if (!event || matchMedia("(display-mode: standalone)").matches) return null;
  return (
    <Button
      icon={Download}
      onClick={() =>
        void event
          .prompt()
          .then(() => event.userChoice)
          .then(() => setEvent(null))
      }
    >
      {t("app.installApp")}
    </Button>
  );
}
