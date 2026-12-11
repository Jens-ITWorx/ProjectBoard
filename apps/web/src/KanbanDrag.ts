import { useEffect, useRef, useState, type PointerEvent } from "react";

type Card = { id: string; project_id: string; title: string; key: string };
type Point = { x: number; y: number };
export type DropPosition = { status: string; before: string | null; marker: string | null; edge: "before" | "after" };

function columnAt(board: HTMLElement, { x, y }: Point) {
  const column = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-board-status]");
  return column && board.contains(column) ? column : null;
}

function positionAt(column: HTMLElement, y: number, card: Card): DropPosition {
  const cards = Array.from(column.querySelectorAll<HTMLElement>("[data-board-card]"))
    .filter(element => element.dataset.boardCard !== card.id);
  const status = column.dataset.boardStatus!;
  const sameProject = cards.filter(element => element.dataset.boardProject === card.project_id);
  const next = sameProject.find(element => {
    const rect = element.getBoundingClientRect();
    return y < rect.top + rect.height / 2;
  });
  if (next) return { status, before: next.dataset.boardCard!, marker: next.dataset.boardCard!, edge: "before" };

  const last = sameProject.at(-1);
  if (last) return { status, before: null, marker: last.dataset.boardCard!, edge: "after" };
  const nextGroup = cards.find(element => element.dataset.boardProject!.localeCompare(card.project_id) > 0);
  return nextGroup
    ? { status, before: null, marker: nextGroup.dataset.boardCard!, edge: "before" }
    : { status, before: null, marker: cards.at(-1)?.dataset.boardCard ?? null, edge: "after" };
}

function edgeSpeed(position: number, start: number, end: number) {
  const zone = Math.min(42, (end - start) / 3);
  if (zone <= 0 || position < start || position > end) return 0;
  if (position - start < zone) return -Math.ceil(18 * (1 - (position - start) / zone));
  if (end - position < zone) return Math.ceil(18 * (1 - (end - position) / zone));
  return 0;
}

type Gesture = { card: Card; pointer: number; handle: HTMLButtonElement; start: Point; point: Point; started: boolean };

export function useKanbanDrag(onDrop: (card: Card, position: DropPosition) => void) {
  const board = useRef<HTMLDivElement>(null);
  const ghost = useRef<HTMLDivElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const frame = useRef(0);
  const slot = useRef<DropPosition | null>(null);
  const [dragged, setDragged] = useState<Card | null>(null);
  const [position, setPosition] = useState<DropPosition | null>(null);

  function draw() {
    const active = gesture.current, element = board.current;
    if (!active?.started || !element) return;
    const { x, y } = active.point;
    if (ghost.current) ghost.current.style.transform = `translate3d(${Math.min(x + 13, innerWidth - ghost.current.offsetWidth - 8)}px, ${Math.min(y + 15, innerHeight - ghost.current.offsetHeight - 8)}px, 0)`;
    const bounds = element.getBoundingClientRect();
    if (y >= Math.max(0, bounds.top) && y <= Math.min(innerHeight, bounds.bottom)) {
      element.scrollLeft += edgeSpeed(x, bounds.left, bounds.right);
    }
    const column = columnAt(element, active.point);
    const lane = column?.querySelector<HTMLElement>(".kanban-cards");
    if (lane) {
      const rect = lane.getBoundingClientRect();
      lane.scrollTop += edgeSpeed(y, Math.max(rect.top, 0), Math.min(rect.bottom, innerHeight));
    }
    const next = column ? positionAt(column, y, active.card) : null;
    if (next?.status !== slot.current?.status || next?.marker !== slot.current?.marker || next?.edge !== slot.current?.edge) {
      slot.current = next;
      setPosition(next);
    }
    frame.current = requestAnimationFrame(draw);
  }

  function finish() {
    const active = gesture.current;
    gesture.current = null;
    if (active?.handle.hasPointerCapture(active.pointer)) active.handle.releasePointerCapture(active.pointer);
    cancelAnimationFrame(frame.current);
    slot.current = null;
    setDragged(null);
    setPosition(null);
  }

  useEffect(() => {
    function cancel(event: KeyboardEvent) {
      if (event.key === "Escape" && gesture.current) finish();
    }
    window.addEventListener("keydown", cancel);
    return () => { window.removeEventListener("keydown", cancel); cancelAnimationFrame(frame.current); };
  }, []);

  function start(event: PointerEvent<HTMLButtonElement>, card: Card) {
    if (!event.isPrimary || event.button !== 0 || gesture.current) return;
    const point = { x: event.clientX, y: event.clientY };
    event.currentTarget.setPointerCapture(event.pointerId);
    gesture.current = { card, pointer: event.pointerId, handle: event.currentTarget, start: point, point, started: false };
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    active.point = { x: event.clientX, y: event.clientY };
    if (!active.started && Math.hypot(active.point.x - active.start.x, active.point.y - active.start.y) >= 5) {
      active.started = true;
      setDragged(active.card);
      frame.current = requestAnimationFrame(draw);
    }
  }

  function end(event: PointerEvent<HTMLButtonElement>) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    const column = active.started && board.current && columnAt(board.current, { x: event.clientX, y: event.clientY });
    finish();
    if (column) onDrop(active.card, positionAt(column, event.clientY, active.card));
  }

  function cancelPointer(event: PointerEvent<HTMLButtonElement>) {
    if (gesture.current?.pointer === event.pointerId) finish();
  }

  return { board, ghost, dragged, position, start, move, end, cancelPointer };
}
