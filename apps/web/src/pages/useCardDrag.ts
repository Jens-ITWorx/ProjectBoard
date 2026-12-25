import {useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent} from "react";

/** Where a dragged card would land: a column (or a day) and, if that matters there, the card it goes before. */
export type DropTarget = {zone: string; before: string | null};
type Drag = {id: string; height: number; target: DropTarget | null};

const THRESHOLD = 5;
const HOLD = 220;
const EDGE = 56;

export const reducedMotion = () => {
  const motion = document.documentElement.dataset.motion;
  return motion === "off" || (motion !== "on" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
};

/** The zone under the pointer and, between its cards, the one the dragged card would push down. */
function targetAt(x: number, y: number, dragged: string): DropTarget | null {
  const zone = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-zone]");
  if (!zone) return null;
  const cards = Array.from(zone.querySelectorAll<HTMLElement>("[data-card-id]"));
  const next = cards.find(card => {
    if (card.dataset.cardId === dragged) return false;
    const r = card.getBoundingClientRect();
    return y < r.top + r.height / 2;
  });
  return {zone: zone.dataset.zone!, before: next?.dataset.cardId ?? null};
}

/**
 * Drag a card with a mouse, a pen or a finger (PB-1701). The card you lift follows the pointer as a copy that is
 * moved outside React, so a board with hundreds of cards stays smooth; React only hears when the landing place
 * changes. A mouse drags after a few pixels, a finger after holding the card for a moment (so swiping still scrolls).
 * Near an edge the board and the column scroll along; Escape puts the card back.
 *
 * Elements marked data-zone="..." accept cards, data-scroll-x and data-scroll-y scroll while dragging.
 */
export function useCardDrag(onDrop: (id: string, target: DropTarget) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const drop = useRef(onDrop);
  const stop = useRef<(() => void) | null>(null);
  useEffect(() => {
    drop.current = onDrop;
  });
  useEffect(() => () => stop.current?.(), []);

  // Keeps its identity, so memoized cards that get it do not re-render.
  const onPointerDown = useCallback((e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0 || !e.isPrimary || stop.current) return;
    // Buttons, menus and fields on the card keep their own meaning.
    if ((e.target as Element).closest("button, input, select, textarea, [popover]")) return;
    const card = e.currentTarget;
    const id = card.dataset.cardId!;
    const touch = e.pointerType === "touch";
    const start = {x: e.clientX, y: e.clientY};
    const at = {...start};
    let ghost: HTMLElement | null = null;
    let grip = {x: 0, y: 0};
    let current: DropTarget | null = null;
    let frame = 0;
    let landing = 0;

    const place = (x: number, y: number) => {
      if (ghost) ghost.style.translate = `${x - grip.x}px ${y - grip.y}px`;
    };
    const aim = () => {
      const next = targetAt(at.x, at.y, id);
      if (next?.zone === current?.zone && next?.before === current?.before) return;
      current = next;
      setDrag(d => d && {...d, target: next});
    };
    const scroll = () => {
      frame = requestAnimationFrame(scroll);
      const under = document.elementFromPoint(at.x, at.y);
      const push = (el: HTMLElement | null | undefined, axis: "x" | "y") => {
        if (!el) return;
        const r = el.getBoundingClientRect();
        const [p, from, to] = axis === "x" ? [at.x, r.left, r.right] : [at.y, r.top, r.bottom];
        const by = p < from + EDGE ? (p - from - EDGE) / 4 : p > to - EDGE ? (p - to + EDGE) / 4 : 0;
        if (by) el.scrollBy(axis === "x" ? by : 0, axis === "y" ? by : 0);
      };
      push(document.querySelector<HTMLElement>("[data-scroll-x]"), "x");
      push(under?.closest<HTMLElement>("[data-scroll-y]"), "y");
      aim();
    };
    const lift = () => {
      const r = card.getBoundingClientRect();
      grip = {x: start.x - r.left, y: start.y - r.top};
      ghost = card.cloneNode(true) as HTMLElement;
      ghost.removeAttribute("data-card-id");
      ghost.inert = true;
      ghost.setAttribute("aria-hidden", "true");
      ghost.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
      ghost.classList.add("card-ghost");
      ghost.style.width = r.width + "px";
      document.body.append(ghost);
      document.documentElement.classList.add("dragging-card");
      setDrag({id, height: r.height, target: null});
      place(at.x, at.y);
      if (touch) navigator.vibrate?.(12);
      frame = requestAnimationFrame(scroll);
    };
    const hold = touch ? window.setTimeout(lift, HOLD) : 0;

    const move = (ev: PointerEvent) => {
      if (ev.pointerId !== e.pointerId) return;
      at.x = ev.clientX;
      at.y = ev.clientY;
      const far = Math.hypot(at.x - start.x, at.y - start.y);
      if (!ghost) {
        // A finger that moves before the hold is over wants to scroll.
        if (touch) return void (far > 8 && end());
        if (far < THRESHOLD) return;
        lift();
      }
      place(at.x, at.y);
      // The animation frame already checks the target after edge scrolling.
    };
    const end = () => {
      clearTimeout(hold);
      clearTimeout(landing);
      cancelAnimationFrame(frame);
      window.removeEventListener("blur", end);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", key, true);
      document.removeEventListener("touchmove", hush);
      document.removeEventListener("contextmenu", quiet, true);
      document.documentElement.classList.remove("dragging-card");
      ghost?.remove();
      ghost = null;
      stop.current = null;
      setDrag(null);
    };
    const up = (ev: PointerEvent) => {
      if (ev.pointerId !== e.pointerId) return;
      if (!ghost) return end();
      at.x = ev.clientX;
      at.y = ev.clientY;
      aim();
      // The click that follows belongs to the drag, not to the link on the card.
      const swallow = (c: MouseEvent) => {
        c.preventDefault();
        c.stopPropagation();
      };
      window.addEventListener("click", swallow, {capture: true, once: true});
      setTimeout(() => window.removeEventListener("click", swallow, true), 50);
      const landed = current;
      const slot = document.querySelector("[data-slot]")?.getBoundingClientRect();
      const finish = () => {
        end();
        if (landed) drop.current(id, landed);
      };
      if (!landed || !slot || reducedMotion()) return finish();
      // Settle into the gap, then let React put the real card there.
      cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      ghost.classList.add("landing");
      place(slot.left + grip.x, slot.top + grip.y);
      landing = window.setTimeout(finish, 130);
    };
    const cancel = (ev: PointerEvent) => ev.pointerId === e.pointerId && end();
    const key = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape" || !ghost) return;
      ev.preventDefault();
      ev.stopPropagation();
      end();
    };
    // Once a finger holds a card, moving it must not scroll the page or open the browser's own menu.
    const hush = (ev: TouchEvent) => ghost && ev.cancelable && ev.preventDefault();
    const quiet = (ev: Event) => touch && ev.preventDefault();

    stop.current = end;
    window.addEventListener("blur", end);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", key, true);
    document.addEventListener("touchmove", hush, {passive: false});
    document.addEventListener("contextmenu", quiet, true);
  }, []);

  return {drag, onPointerDown};
}
