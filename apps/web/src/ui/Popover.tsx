import {useId, useLayoutEffect, useRef, useState, type ReactNode} from "react";
import type {LucideIcon} from "lucide-react";
import {ICON, type Variant} from ".";

/**
 * A small panel that belongs to a button (PB-1701). The browser's own popover does the hard parts: it sits above
 * everything, closes on Escape or a click elsewhere, and gives the focus back to its button.
 */
export function Popover({
  label,
  icon: Icon,
  children,
  content,
  variant = "ghost",
  className = "",
  panelClass = "",
  title,
  disabled,
}: {
  /** Accessible name of the button and of the panel. */
  label: string;
  icon?: LucideIcon;
  /** What the button shows besides its icon. */
  children?: ReactNode;
  content: (close: () => void) => ReactNode;
  variant?: Variant;
  className?: string;
  panelClass?: string;
  title?: string;
  disabled?: boolean;
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const close = () => document.getElementById(id)?.hidePopover?.();

  useLayoutEffect(() => {
    const el = panel.current;
    const from = button.current;
    if (!open || !el || !from) return;
    const place = () => {
      const b = from.getBoundingClientRect();
      const [w, h] = [el.offsetWidth, el.offsetHeight];
      const below = b.bottom + 6 + h <= window.innerHeight - 8;
      const above = b.top - 6 - h >= 8;
      const top = below || !above ? b.bottom + 6 : b.top - 6 - h;
      const left = b.left + w <= window.innerWidth - 8 ? b.left : b.right - w;
      el.style.top = Math.max(8, Math.min(top, window.innerHeight - h - 8)) + "px";
      el.style.left = Math.max(8, Math.min(left, window.innerWidth - w - 8)) + "px";
      el.style.visibility = "visible";
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(el);
    window.addEventListener("resize", place);
    el.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
    };
  }, [open]);

  return (
    <>
      <button
        ref={button}
        type="button"
        className={`btn btn-${variant}${children ? "" : " btn-icon"} ${className}`}
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={title}
        disabled={disabled}
        popoverTarget={id}
      >
        {Icon && <Icon size={ICON} aria-hidden />}
        {children}
      </button>
      <div
        ref={panel}
        id={id}
        popover="auto"
        role="dialog"
        aria-label={label}
        className={"popover " + panelClass}
        style={{visibility: "hidden"}}
        onToggle={e => setOpen(e.newState === "open")}
        // Escape closes this panel only, not the task panel behind it.
        onKeyDown={e => e.key === "Escape" && e.stopPropagation()}
      >
        {open && content(close)}
      </div>
    </>
  );
}
