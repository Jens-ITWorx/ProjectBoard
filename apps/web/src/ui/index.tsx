// Base component library (PB-1003). Styles live in style.css and use the tokens from tokens.css.
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type Ref,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import {createPortal} from "react-dom";
import {Link, type LinkProps} from "react-router";
import {
  RefreshCw,
  ArrowDown,
  ArrowUp,
  Check,
  ChevronsUp,
  Circle,
  CircleCheck,
  CircleDashed,
  CircleDot,
  CircleX,
  Inbox,
  LoaderCircle,
  PanelRight,
  Minus,
  ShieldCheck,
  Undo2,
  WifiOff,
  X,
  type LucideIcon,
} from "lucide-react";
import {daysUntil, useI18n} from "../i18n";
export {Markdown} from "./Markdown";

const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(" ");
export const ICON = 16;

/* ---------- Buttons ---------- */

export type Variant = "primary" | "secondary" | "destructive" | "ghost";
type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {variant?: Variant; icon?: LucideIcon; busy?: boolean};

/** One primary action per view; destructive for actions that remove or revoke. */
export function Button({
  variant = "secondary",
  icon: Icon,
  busy,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      {...rest}
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={cx("btn", `btn-${variant}`, !children && "btn-icon", className)}
    >
      {busy ? <LoaderCircle size={ICON} className="spin" aria-hidden /> : Icon && <Icon size={ICON} aria-hidden />}
      {children}
    </button>
  );
}

/** A navigation link that looks like a button. */
export function LinkButton({variant = "secondary", className, ...rest}: LinkProps & {variant?: Variant}) {
  return <Link {...rest} className={cx("btn", `btn-${variant}`, className)} />;
}

/* ---------- Badges ---------- */

export type Tone = "neutral" | "info" | "success" | "warning" | "critical";

export function Badge({
  tone = "neutral",
  icon: Icon,
  children,
  title,
}: {
  tone?: Tone;
  icon?: LucideIcon;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={cx("tag", `tone-${tone}`)} title={title}>
      {Icon && <Icon size={14} aria-hidden />}
      {children}
    </span>
  );
}

const statusLook: Record<string, [Tone, LucideIcon]> = {
  inbox: ["neutral", Inbox],
  backlog: ["neutral", CircleDashed],
  ready: ["info", Circle],
  in_progress: ["info", CircleDot],
  verification: ["warning", ShieldCheck],
  done: ["success", CircleCheck],
  cancelled: ["critical", CircleX],
};

/** Task status: colour, icon and text, so it reads without colour. */
export function StatusBadge({status}: {status: string}) {
  const {t} = useI18n();
  const [tone, icon] = statusLook[status] ?? ["neutral", Circle];
  return (
    <Badge tone={tone} icon={icon}>
      {status in statusLook ? t(`status.${status}` as never) : status}
    </Badge>
  );
}

/** PB-1422: a status as coloured icon plus text, without a pill: for headings such as board columns. */
export function StatusLabel({status, children}: {status: string; children?: ReactNode}) {
  const {t} = useI18n();
  const [tone, Icon] = statusLook[status] ?? ["neutral", Circle];
  return (
    <span className={cx("status-label", `tone-${tone}`)}>
      <Icon size={14} aria-hidden />
      <span>{status in statusLook ? t(`status.${status}` as never) : status}</span>
      {children}
    </span>
  );
}

const priorityLook: Record<string, [Tone, LucideIcon]> = {
  critical: ["critical", ChevronsUp],
  high: ["warning", ArrowUp],
  normal: ["neutral", Minus],
  low: ["neutral", ArrowDown],
};

export function PriorityBadge({priority}: {priority: string}) {
  const {t} = useI18n();
  const [tone, icon] = priorityLook[priority] ?? ["neutral", Minus];
  return (
    <Badge tone={tone} icon={icon}>
      {priority in priorityLook ? t(`priority.${priority}` as never) : priority}
    </Badge>
  );
}

/* ---------- Form fields ---------- */

type FieldOwn = {label: string; hint?: string; error?: string; hideLabel?: boolean; className?: string; id?: string};

function useField(
  {label, hint, error, hideLabel, className, id: givenId}: FieldOwn,
  control: (props: {id: string; "aria-describedby"?: string; "aria-invalid"?: boolean}) => ReactNode,
) {
  const autoId = useId();
  const id = givenId ?? autoId;
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  return (
    <div className={cx("field", className)}>
      <label htmlFor={id} className={hideLabel ? "sr-only" : undefined}>
        {label}
      </label>
      {control({
        id,
        "aria-describedby": [hintId, errorId].filter(Boolean).join(" ") || undefined,
        "aria-invalid": error ? true : undefined,
      })}
      {hint && (
        <small id={hintId} className="field-hint">
          {hint}
        </small>
      )}
      {error && (
        <small id={errorId} className="field-error" role="alert">
          {error}
        </small>
      )}
    </div>
  );
}

/**
 * Labelled controls. `hideLabel` keeps the label for screen readers only; use it
 * together with a placeholder so sighted users still see what the field is for.
 */
export function Input({
  label,
  hint,
  error,
  hideLabel,
  className,
  id,
  ...rest
}: FieldOwn & InputHTMLAttributes<HTMLInputElement> & {ref?: Ref<HTMLInputElement>}) {
  return useField({label, hint, error, hideLabel, className, id}, a => <input {...rest} {...a} />);
}

export function Select({
  label,
  hint,
  error,
  hideLabel,
  className,
  id,
  children,
  ...rest
}: FieldOwn & SelectHTMLAttributes<HTMLSelectElement>) {
  return useField({label, hint, error, hideLabel, className, id}, a => (
    <select {...rest} {...a}>
      {children}
    </select>
  ));
}

export function Textarea({
  label,
  hint,
  error,
  hideLabel,
  className,
  id,
  ...rest
}: FieldOwn & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return useField({label, hint, error, hideLabel, className, id}, a => <textarea {...rest} {...a} />);
}

export function Checkbox({
  label,
  className,
  ...rest
}: {label: ReactNode; className?: string} & Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  return (
    <label className={cx("check", className)}>
      <input type="checkbox" {...rest} />
      <span>{label}</span>
    </label>
  );
}

/* ---------- Combobox (searchable multi-select) ---------- */

export type Option = {value: string; label: string};

/** ARIA 1.2 combobox with a listbox; chosen values show as removable chips. */
export function Combobox({
  label,
  options,
  value,
  onChange,
  onSearch,
  placeholder,
}: {
  label: string;
  options: Option[];
  value: string[];
  onChange: (value: string[]) => void;
  onSearch?: (value: string) => void;
  placeholder?: string;
}) {
  const {t} = useI18n();
  const id = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeValue, setActiveValue] = useState<string | null>(null);
  // Enter with nothing to pick puts the list away until its options change, so the next Enter reaches the form.
  const [putAway, setPutAway] = useState<string | null>(null);
  const chosen = options.filter(o => value.includes(o.value));
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return options.filter(o => !value.includes(o.value) && (!q || o.label.toLowerCase().includes(q))).slice(0, 50);
  }, [options, value, query]);
  const active = activeValue === null ? 0 : matches.findIndex(option => option.value === activeValue);
  const offered = JSON.stringify(matches.map(option => option.value));
  const shown = open && putAway !== offered;
  const pick = (option: Option | undefined) => {
    if (!option) return;
    onChange([...value, option.value]);
    onSearch?.("");
    setQuery("");
    setActiveValue(null);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setPutAway(null);
      const next = matches[Math.min(active + 1, matches.length - 1)];
      if (next) setActiveValue(next.value);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const previous = matches[Math.max(active - 1, 0)];
      if (previous) setActiveValue(previous.value);
    } else if (e.key === "Enter" && shown) {
      e.preventDefault();
      if (matches[active]) pick(matches[active]);
      else setPutAway(offered);
    } else if (e.key === "Escape" && shown) {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    } else if (e.key === "Backspace" && !query && value.length) onChange(value.slice(0, -1));
  };
  const listId = `${id}-list`;
  return (
    <div className="field combobox">
      <label htmlFor={id}>{label}</label>
      {chosen.length > 0 && (
        <ul className="chips" aria-label={t("common.selected", {count: chosen.length})}>
          {chosen.map(o => (
            <li key={o.value} className="chip">
              {o.label}
              <button
                type="button"
                className="chip-remove"
                aria-label={`${t("common.remove")} ${o.label}`}
                onClick={() => onChange(value.filter(v => v !== o.value))}
              >
                <X size={14} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      <input
        id={id}
        role="combobox"
        aria-expanded={shown}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={shown && matches[active] ? `${id}-opt-${active}` : undefined}
        value={query}
        placeholder={placeholder}
        autoComplete="off"
        onChange={e => {
          setQuery(e.target.value);
          onSearch?.(e.target.value);
          setOpen(true);
          setPutAway(null);
          setActiveValue(null);
        }}
        onFocus={() => {
          setOpen(true);
          setPutAway(null);
        }}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {shown && (
        <ul id={listId} role="listbox" className="listbox" aria-label={label}>
          {matches.length === 0 && (
            <li className="listbox-empty" role="presentation">
              {t("common.noOptions")}
            </li>
          )}
          {matches.map((o, i) => (
            <li
              key={o.value}
              id={`${id}-opt-${i}`}
              role="option"
              aria-selected={i === active}
              className={cx(i === active && "active")}
              onMouseDown={e => {
                e.preventDefault();
                pick(o);
              }}
              onMouseEnter={() => setActiveValue(o.value)}
            >
              {o.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/* ---------- Dialog and Drawer ---------- */

/*
 * Open modal dialogs, innermost last. A modal dialog makes the rest of the page inert, so toasts are rendered
 * inside the innermost one; otherwise their Undo could not be reached while a drawer or dialog is open.
 */
let modals: HTMLDialogElement[] = [];
const modalListeners = new Set<() => void>();
function setModals(next: HTMLDialogElement[]) {
  modals = next;
  modalListeners.forEach(listener => listener());
}
function useTopModal() {
  return useSyncExternalStore(
    listener => {
      modalListeners.add(listener);
      return () => modalListeners.delete(listener);
    },
    () => modals[modals.length - 1] ?? null,
    () => null,
  );
}

function useModal(onClose: () => void, docked = false, existing?: React.RefObject<HTMLDialogElement | null>) {
  const internal = useRef<HTMLDialogElement>(null);
  const ref = existing ?? internal;
  // The opener, captured while rendering, gets focus back on close.
  const [opener] = useState(() =>
    typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null),
  );
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    if (!docked) return;
    // PB-1504: a docked inspector is not modal; Escape still closes it, unless a modal sits on top of it.
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && modals.length === 0) close.current();
    };
    const root = document.documentElement;
    root.dataset.inspector = "open";
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      delete root.dataset.inspector;
    };
  }, [docked]);
  useEffect(() => {
    const dialog = ref.current;
    if (docked) {
      if (dialog && typeof dialog.show === "function" && !dialog.open) dialog.show();
      dialog?.focus();
    } else {
      if (dialog && typeof dialog.showModal === "function" && !dialog.open) dialog.showModal();
      if (dialog) setModals([...modals, dialog]);
    }
    // A closed <dialog> cannot hold focus, so React's autoFocus fails and showModal() picks the first focusable
    // element (the close button). Fields that should start focused carry data-autofocus instead.
    dialog?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => {
      if (!docked) setModals(modals.filter(m => m !== dialog));
      if (dialog?.open) dialog.close();
      opener?.focus?.();
    };
  }, [opener, docked, ref]);
  return {
    ref,
    onCancel: (e: {preventDefault: () => void}) => {
      e.preventDefault();
      onClose();
    },
    // Escape in a text field that has content leaves the field first, so typing is never lost
    // by accident; the next Escape closes. Widgets that handle Escape themselves (combobox,
    // native select) prevent the default, and then the dialog stays open.
    onKeyDown: (e: KeyboardEvent<HTMLDialogElement>) => {
      const target = e.target as HTMLElement;
      if (e.key !== "Escape" || e.defaultPrevented) return;
      const editable =
        target instanceof HTMLTextAreaElement ||
        (target instanceof HTMLInputElement && !["checkbox", "radio", "button", "submit"].includes(target.type));
      if (editable && (target as HTMLInputElement).value) {
        e.preventDefault();
        target.blur();
        ref.current?.focus();
      }
    },
  };
}

/** Modal dialog with a title, focus trap (native <dialog>) and Escape to close. */
export function Dialog({
  title,
  onClose,
  children,
  actions,
  className,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  const {t} = useI18n();
  const {ref, onCancel, onKeyDown} = useModal(onClose);
  const titleId = useId();
  return (
    <dialog
      ref={ref}
      onCancel={onCancel}
      onKeyDown={onKeyDown}
      tabIndex={-1}
      aria-labelledby={titleId}
      className={cx("dialog", className)}
    >
      <header className="dialog-head">
        <h2 id={titleId}>{title}</h2>
        <Button variant="ghost" icon={X} aria-label={t("common.close")} onClick={onClose} />
      </header>
      <div className="dialog-body">{children}</div>
      {actions && <footer className="dialog-actions">{actions}</footer>}
    </dialog>
  );
}

/** The inspector is non-modal when the list and the detail can fit side by side. */
export const DOCK_QUERY = "(min-width: 1280px)";
const sizes = [380, 480, 660];
function initialWidth() {
  try {
    return Math.min(780, Math.max(360, Number(localStorage.getItem("pref:inspector")) || 480));
  } catch {
    return 480;
  }
}

export function Drawer({
  title,
  onClose,
  children,
  closeLabel,
  dock = false,
}: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  closeLabel?: string;
  /** PB-1504: from 1280 px wide, a fixed inspector column that narrows the page instead of covering it. */
  dock?: boolean;
}) {
  const {t} = useI18n();
  const [wide, setWide] = useState(() => typeof window !== "undefined" && !!window.matchMedia?.(DOCK_QUERY).matches);
  const docked = dock && wide;
  const [width, resize] = useState(initialWidth);
  useEffect(() => {
    if (!window.matchMedia) return;
    const media = window.matchMedia(DOCK_QUERY);
    const update = () => setWide(media.matches);
    update();
    media.addEventListener?.("change", update);
    return () => media.removeEventListener?.("change", update);
  }, []);
  useEffect(() => {
    if (!docked) return;
    const root = document.documentElement;
    root.style.setProperty("--inspector-width", width + "px");
    const timer = setTimeout(() => {
      try {
        localStorage.setItem("pref:inspector", String(width));
      } catch {
        /* optional */
      }
    }, 150);
    return () => {
      clearTimeout(timer);
      root.style.removeProperty("--inspector-width");
    };
  }, [docked, width]);
  const ref = useRef<HTMLDialogElement>(null);
  const finish = () => {
    const d = ref.current;
    if (!d || getComputedStyle(d).animationName === "none") {
      onClose();
      return;
    }
    if (d.classList.contains("leaving")) return;
    d.classList.add("leaving");
    setTimeout(() => {
      if (d.isConnected) onClose();
    }, 140);
  };
  const {onCancel, onKeyDown} = useModal(finish, docked, ref);
  const label = t("common.panelWidth");
  const choose = (w: number) => resize(Math.max(360, Math.min(w, 780)));
  const titleId = useId();
  return (
    <dialog
      ref={ref}
      onCancel={onCancel}
      onKeyDown={onKeyDown}
      tabIndex={-1}
      aria-labelledby={titleId}
      className={docked ? "drawer docked" : "drawer"}
    >
      {docked && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={label}
          aria-valuemin={360}
          aria-valuemax={780}
          aria-valuenow={width}
          tabIndex={0}
          className="drag-edge"
          onPointerDown={e => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={e => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) choose(Math.round(window.innerWidth - e.clientX));
          }}
          onKeyDown={e => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              choose(width + (e.key === "ArrowLeft" ? 24 : -24));
            }
          }}
        />
      )}
      <header className="dialog-head">
        <h2 id={titleId}>{title}</h2>
        {docked && (
          <label className="pane-size" title={label}>
            <PanelRight size={17} aria-hidden />
            <select
              aria-label={label}
              value={sizes.includes(width) ? width : ""}
              onChange={e => choose(Number(e.target.value))}
            >
              {!sizes.includes(width) && <option value="">{width}px</option>}
              <option value="380">{t("common.panelCompact")}</option>
              <option value="480">{t("common.panelNormal")}</option>
              <option value="660">{t("common.panelWide")}</option>
            </select>
          </label>
        )}
        <Button variant="ghost" icon={X} aria-label={closeLabel ?? t("common.close")} onClick={finish} />
      </header>
      <div className="drawer-body">{children}</div>
    </dialog>
  );
}

/* ---------- Tabs ---------- */

export type TabItem<T extends string> = {id: T; label: string; badge?: ReactNode};

/** ARIA tabs: one tab stop, arrow keys / Home / End move between tabs, panels are labelled. */
export function Tabs<T extends string>({
  label,
  tabs,
  active,
  onChange,
  children,
}: {
  label: string;
  tabs: TabItem<T>[];
  active: T;
  onChange: (id: T) => void;
  children: ReactNode;
}) {
  const base = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const move = (index: number) => {
    const next = tabs[(index + tabs.length) % tabs.length];
    onChange(next.id);
    listRef.current?.querySelector<HTMLButtonElement>(`[data-tab="${next.id}"]`)?.focus();
  };
  const current = tabs.findIndex(x => x.id === active);
  // PB-1409: mark hidden tabs on either side, so a cut-off tab row visibly scrolls; keep the active tab in view.
  const [edges, setEdges] = useState("");
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const update = () => {
      const left = list.scrollLeft > 2;
      const right = list.scrollLeft + list.clientWidth < list.scrollWidth - 2;
      setEdges((left ? " more-left" : "") + (right ? " more-right" : ""));
    };
    update();
    list.addEventListener("scroll", update, {passive: true});
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            update();
            const selected = list.querySelector<HTMLElement>('[aria-selected="true"]');
            if (selected && list.scrollWidth > list.clientWidth)
              list.scrollLeft +=
                selected.getBoundingClientRect().left -
                list.getBoundingClientRect().left +
                (selected.offsetWidth - list.clientWidth) / 2;
          });
    observer?.observe(list);
    return () => {
      list.removeEventListener("scroll", update);
      observer?.disconnect();
    };
  }, [tabs.length]);
  useEffect(() => {
    listRef.current
      ?.querySelector<HTMLElement>(`[data-tab="${active}"]`)
      ?.scrollIntoView?.({block: "nearest", inline: "nearest"});
  }, [active]);
  return (
    <>
      <div
        ref={listRef}
        role="tablist"
        aria-label={label}
        className={"tabs" + edges}
        onKeyDown={e => {
          const keyMap: Record<string, number> = {
            ArrowRight: current + 1,
            ArrowLeft: current - 1,
            Home: 0,
            End: tabs.length - 1,
          };
          if (e.key in keyMap) {
            e.preventDefault();
            move(keyMap[e.key]);
          }
        }}
      >
        {tabs.map(x => (
          <button
            key={x.id}
            type="button"
            role="tab"
            data-tab={x.id}
            id={`${base}-tab-${x.id}`}
            aria-controls={`${base}-panel`}
            aria-selected={x.id === active}
            tabIndex={x.id === active ? 0 : -1}
            className="tab"
            onClick={() => onChange(x.id)}
          >
            {x.label}
            {x.badge !== undefined && x.badge !== null && <span className="tab-badge num">{x.badge}</span>}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${base}-panel`}
        aria-labelledby={`${base}-tab-${active}`}
        tabIndex={0}
        className="tab-panel"
      >
        {children}
      </div>
    </>
  );
}

/* ---------- Toasts ---------- */

/** An action offered in a toast, e.g. Undo. It runs at most once. */
export type ToastAction = {label: string; run: () => void};
type ToastOptions = {tone?: Tone; action?: ToastAction};
type Toast = {id: number; text: string; tone: Tone; action?: ToastAction};
type ShowToast = (text: string, options?: Tone | ToastOptions) => void;
const ToastContext = createContext<ShowToast | null>(null);

/** Time left once someone stops pointing at a toast or leaves it with the keyboard. */
const TOAST_REST = 2000;

/**
 * Short confirmations ("Plan saved"), optionally with Undo. Errors stay inline next to what failed. A toast stays
 * while it is pointed at or has focus, and focus returns to where it came from when the toast goes.
 */
export function ToastProvider({children, timeout = 5000}: {children: ReactNode; timeout?: number}) {
  const {t} = useI18n();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const top = useTopModal();
  const next = useRef(0);
  const clocks = useRef(new Map<number, {left: number; since: number; timer?: ReturnType<typeof setTimeout>}>());
  const origin = useRef<HTMLElement | null>(null);
  const dismiss = useCallback((id: number) => {
    clearTimeout(clocks.current.get(id)?.timer);
    clocks.current.delete(id);
    setToasts(list => list.filter(x => x.id !== id));
  }, []);
  const run = useCallback(
    (id: number) => {
      const clock = clocks.current.get(id);
      if (!clock || clock.timer !== undefined) return;
      clock.since = Date.now();
      clock.timer = setTimeout(() => dismiss(id), clock.left);
    },
    [dismiss],
  );
  const hold = useCallback((id: number) => {
    const clock = clocks.current.get(id);
    if (!clock || clock.timer === undefined) return;
    clearTimeout(clock.timer);
    clock.timer = undefined;
    clock.left = Math.max(TOAST_REST, clock.left - (Date.now() - clock.since));
  }, []);
  /** Closed by hand: the button that had focus disappears, so focus goes back instead of to the page's start. */
  const close = (id: number) => {
    dismiss(id);
    const back = origin.current?.isConnected ? origin.current : (top ?? document.querySelector<HTMLElement>("main"));
    back?.focus({preventScroll: true});
  };
  const show = useCallback<ShowToast>(
    (text, options) => {
      const {tone = "success", action} = typeof options === "string" ? {tone: options} : (options ?? {});
      const id = ++next.current;
      setToasts(list => [...list.slice(-2), {id, text, tone, action}]);
      // An Undo needs time to read and reach: twice as long.
      clocks.current.set(id, {left: action ? timeout * 2 : timeout, since: 0});
      run(id);
    },
    [run, timeout],
  );
  // The list moves along when a dialog opens or closes, without a blur or mouseleave: nothing may stay on hold.
  useEffect(() => {
    for (const id of clocks.current.keys()) run(id);
  }, [top, run]);
  const list = (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map(x => (
        <div
          key={x.id}
          className={cx("toast", `tone-${x.tone}`)}
          onMouseEnter={() => hold(x.id)}
          onMouseLeave={e => {
            if (!e.currentTarget.contains(document.activeElement)) run(x.id);
          }}
          onFocus={e => {
            const from = e.relatedTarget as HTMLElement | null;
            if (from && !from.closest(".toasts")) origin.current = from;
            hold(x.id);
          }}
          onBlur={e => {
            if (!e.currentTarget.contains(e.relatedTarget) && !e.currentTarget.matches(":hover")) run(x.id);
          }}
        >
          {x.tone === "success" ? <Check size={ICON} aria-hidden /> : null}
          <span className="grow">{x.text}</span>
          {x.action && (
            <Button
              variant="secondary"
              icon={Undo2}
              onClick={() => {
                close(x.id);
                x.action!.run();
              }}
            >
              {x.action.label}
            </Button>
          )}
          <Button variant="ghost" icon={X} aria-label={t("common.dismiss")} onClick={() => close(x.id)} />
        </div>
      ))}
    </div>
  );
  return (
    <ToastContext.Provider value={show}>
      {children}
      {top ? createPortal(list, top) : list}
    </ToastContext.Provider>
  );
}

export function useToast() {
  const show = useContext(ToastContext);
  if (!show) throw new Error("useToast must be used inside ToastProvider");
  return show;
}

/**
 * A button for a destructive action that asks first. The dialog names what is removed and what follows;
 * `onConfirm` resolves to true when it worked (the dialog then closes) or false to keep it open with the error.
 */
export function ConfirmButton({
  title,
  message,
  confirmLabel,
  onConfirm,
  busy,
  error,
  ...button
}: Omit<ButtonProps, "onClick"> & {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  onConfirm: () => Promise<boolean> | boolean | void;
  error?: string | null;
}) {
  const {t} = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button {...button} busy={busy} onClick={() => setOpen(true)} />
      {open && (
        <Dialog
          title={title}
          onClose={() => setOpen(false)}
          actions={
            <>
              {/* Focus starts on Cancel, so an accidental Enter never removes anything. */}
              <Button data-autofocus onClick={() => setOpen(false)}>
                {t("common.cancel")}
              </Button>
              <Button
                variant="destructive"
                busy={busy}
                onClick={async () => {
                  if ((await onConfirm()) !== false) setOpen(false);
                }}
              >
                {confirmLabel}
              </Button>
            </>
          }
        >
          {error && <p role="alert">{error}</p>}
          <p>{message}</p>
        </Dialog>
      )}
    </>
  );
}

/* ---------- Connection ---------- */

/** navigator.onLine with its events. Offline is certain; online only means a network is there. */
export function useOnline() {
  const [online, setOnline] = useState(() => typeof navigator === "undefined" || navigator.onLine !== false);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine !== false);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

/** Shown under the top bar while the browser is offline; disappears by itself when the connection is back. */
export function OfflineBanner() {
  const {t} = useI18n();
  const online = useOnline();
  if (online) return null;
  return (
    <p className="offline-banner" role="status">
      <WifiOff size={ICON} aria-hidden />
      <span>
        <strong>{t("offline.title")}</strong> {t("offline.detail")}
      </span>
    </p>
  );
}

/* ---------- States ---------- */

export function EmptyState({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: {to: string; label: string};
}) {
  return (
    <div className="empty-state" role="status">
      <strong>{title}</strong>
      {children && <p>{children}</p>}
      {action && (
        <LinkButton variant="primary" to={action.to}>
          {action.label}
        </LinkButton>
      )}
    </div>
  );
}

/** Placeholder rows in the final layout while data loads. */
export function Skeleton({lines = 3, height = 44}: {lines?: number; height?: number}) {
  const {t} = useI18n();
  return (
    <div className="skeleton" aria-busy="true" aria-label={t("common.loading")}>
      {Array.from({length: lines}, (_, i) => (
        <div key={i} className="skeleton-line" style={{height}} aria-hidden />
      ))}
    </div>
  );
}

/* ---------- Dates ---------- */

/** Relative time ("5 minutes ago") with the exact time on hover and for assistive tech. */
export function RelativeTime({value}: {value: string | null | undefined}) {
  const {t, relative, dateTime, date} = useI18n();
  if (!value) return <span className="muted">{t("common.unknownTime")}</span>;
  const exact = /^\d{4}-\d{2}-\d{2}$/.test(value) ? date(value) : dateTime(value);
  return (
    <time dateTime={value} title={exact}>
      {relative(value)}
    </time>
  );
}

/**
 * Deadline with a warning cue when it is today or overdue (icon/text, not colour alone). Without a date it renders
 * nothing (PB-1413: "Geen deadline" on every row drowned out the rows that have one), unless `empty` asks for the text.
 */
export function DueDate({value, empty}: {value: string | null | undefined; empty?: boolean}) {
  const {t, date} = useI18n();
  if (!value) return empty ? <span className="muted">{t("common.noDeadline")}</span> : null;
  const day = value.slice(0, 10);
  const diff = daysUntil(day);
  const label = <time dateTime={day}>{date(day)}</time>;
  if (diff < 0)
    return (
      <Badge tone="critical" icon={CircleX}>
        {label} · {t("time.overdue")}
      </Badge>
    );
  if (diff === 0)
    return (
      <Badge tone="warning" icon={CircleDot}>
        {label} · {t("time.today")}
      </Badge>
    );
  return label;
}

/**
 * A load that failed: what went wrong, and a retry. Used wherever data could not be fetched, so no list just
 * stops with a red sentence. Renders nothing without an error.
 */
export function LoadError({error, onRetry, busy}: {error: string; onRetry: () => void; busy?: boolean}) {
  const {t} = useI18n();
  if (!error) return null;
  return (
    <div className="inline-error" role="alert">
      <p>{error}</p>
      <Button icon={RefreshCw} busy={busy} onClick={onRetry}>
        {t("common.retry")}
      </Button>
    </div>
  );
}
