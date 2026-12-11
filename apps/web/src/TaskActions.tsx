import { useEffect, useId, useRef, useState, type ReactNode } from "react";

function positionActions(button: HTMLButtonElement, panel: HTMLDivElement) {
  const bounds = button.getBoundingClientRect();
  const inset = 8, gap = 4;
  const { clientHeight, clientWidth } = document.documentElement;
  const below = clientHeight - bounds.bottom - inset - gap;
  const above = bounds.top - inset - gap;
  const left = Math.max(inset, Math.min(bounds.right - 284, clientWidth - 284 - inset));
  const placeAbove = below < 240 && above > below;
  panel.style.left = `${left}px`;
  panel.style.top = placeAbove ? "auto" : `${bounds.bottom + gap}px`;
  panel.style.bottom = placeAbove ? `${clientHeight - bounds.top + gap}px` : "auto";
  panel.style.maxHeight = `${placeAbove ? above : below}px`;
}

export function TaskActions({ title, disabled, children }: {
  title: string;
  disabled: boolean;
  children: (close: () => void) => ReactNode;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  function close() {
    if (panel.current?.matches(":popover-open")) panel.current.hidePopover();
  }

  useEffect(() => {
    if (!open) return;
    function followAnchor(event: Event) {
      if (event.target instanceof Node && panel.current?.contains(event.target)) return;
      const button = trigger.current;
      const actions = panel.current;
      if (!button || !actions) return;
      const bounds = button.getBoundingClientRect();
      const x = bounds.left + bounds.width / 2;
      const y = bounds.top + bounds.height / 2;
      if (button.contains(document.elementFromPoint(x, y))) positionActions(button, actions);
      else close();
    }
    window.addEventListener("scroll", followAnchor, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", followAnchor, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  return <>
    <button ref={trigger} type="button" className="card-icon task-actions-trigger" disabled={disabled}
      popoverTarget={id} aria-label={`Task actions for ${title}`} aria-expanded={open}
      onClick={event => {
        if (panel.current) positionActions(event.currentTarget, panel.current);
      }}>
      <span aria-hidden="true">⋯</span>
    </button>
    <div id={id} ref={panel} popover="auto" className="task-actions-panel" role="group"
      aria-label={`Actions for ${title}`} onToggle={event => setOpen(event.currentTarget.matches(":popover-open"))}>
      {children(close)}
    </div>
  </>;
}
