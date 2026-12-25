import type {ReactNode} from "react";
import {Moon, Sun} from "lucide-react";
import {useI18n} from "./i18n";
import {LanguageSelect} from "./shell/LanguageSelect";
import {Button} from "./ui";
import {Mark} from "./ui/Logo";
import {effectiveTheme, usePreferences} from "./ui/preferences";
import "./signin.css";

// A glimpse of the board next to the form: [project colour, lines of text, has a person]. Grey lines on purpose, no
// invented tasks.
const BOARD: [number, number, boolean][][] = [
  [
    [1, 2, false],
    [5, 1, true],
    [3, 2, false],
    [0, 1, false],
  ],
  [
    [0, 1, true],
    [2, 2, true],
  ],
  [
    [3, 2, true],
    [1, 1, true],
    [5, 2, false],
  ],
  [
    [2, 1, false],
    [4, 2, true],
    [1, 1, false],
    [6, 1, false],
  ],
];

function Glimpse() {
  return (
    <div className="glimpse" aria-hidden>
      <div className="glimpse-window">
        <div className="glimpse-bar">
          <b />
          <i />
          <i />
        </div>
        <div className="glimpse-board">
          {BOARD.map((cards, c) => (
            <div key={c} className="glimpse-column">
              <i />
              {cards.map(([color, lines, person], i) => (
                <div key={i} className={`glimpse-card pc-${color}${c === 2 && i === 0 ? " moving" : ""}`}>
                  <b />
                  {Array.from({length: lines}, (_, n) => (
                    <i key={n} />
                  ))}
                  {person && <u />}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function ThemeButton({label = false}: {label?: boolean}) {
  const {t} = useI18n();
  const {theme, setTheme} = usePreferences();
  const dark = effectiveTheme(theme) === "dark";
  const text = t(dark ? "shell.toLight" : "shell.toDark");
  return (
    <Button
      variant="ghost"
      icon={dark ? Sun : Moon}
      aria-label={text}
      title={text}
      onClick={() => setTheme(dark ? "light" : "dark")}
    >
      {label ? <span>{text}</span> : undefined}
    </Button>
  );
}

/** The signed-out screen. `onSignIn` is missing while the session is being read, or when sign-in is not set up. */
export function SignIn({message, onSignIn, busy}: {message: ReactNode; onSignIn?: () => void; busy: boolean}) {
  const {t} = useI18n();
  return (
    <main className="splash">
      <section className="splash-panel">
        <header>
          <span className="wordmark">
            <Mark size={30} />
            <strong>ProjectBoard</strong>
          </span>
        </header>
        <div className="splash-body">
          <h1>{t("splash.title")}</h1>
          <p className="splash-text">{t("splash.text")}</p>
          {/* The button keeps its place while the session loads, so nothing jumps. */}
          {(onSignIn || busy) && (
            <Button variant="primary" className="splash-button" busy={busy} onClick={onSignIn}>
              {t("app.signIn")}
            </Button>
          )}
          <p role="status" className="splash-message">
            {message}
          </p>
        </div>
        <footer>
          <LanguageSelect />
          <ThemeButton />
        </footer>
      </section>
      <Glimpse />
    </main>
  );
}
