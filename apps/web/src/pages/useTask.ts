import {useCallback, useSyncExternalStore} from "react";
import {useQuery} from "@tanstack/react-query";
import {keys, useApi} from "../api/react";
import type {Task} from "../api/queries";
import {useShell} from "../shell/Layout";

export function useCanEdit(pid: string) {
  const {workspace, projects} = useShell();
  return !!workspace && workspace.role !== "viewer" && projects.some(p => p.id === pid && p.status !== "archived");
}

export function useTask(pid: string | null | undefined, tid: string | null | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: keys.task(pid ?? "", tid ?? "", "record"),
    enabled: !!pid && !!tid,
    queryFn: ({signal}) => api.get<Task>(`/projects/${pid}/tasks/${tid}`, signal),
  });
}

/** PB-1601. Keep unsaved edits within this tab and account. A late successful
 * request can clear only its own draft, including after navigation. */
const prefix = "pb:edit:";
const drafts = new Map<string, string>();
const listeners = new Set<() => void>();
function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => {
    listeners.delete(notify);
  };
}
function read(key: string) {
  if (drafts.has(key)) return drafts.get(key)!;
  try {
    return sessionStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}
function write(key: string, value: string) {
  drafts.set(key, value);
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
    drafts.delete(key);
  } catch {
    // The in-memory version still works if browser storage is disabled.
  }
  listeners.forEach(fn => fn());
}

export function clearTaskDrafts() {
  drafts.clear();
  try {
    for (let i = sessionStorage.length - 1; i >= 0; i--) {
      const key = sessionStorage.key(i);
      if (key?.startsWith(prefix)) sessionStorage.removeItem(key);
    }
  } catch {
    // Private mode may block browser storage.
  }
  listeners.forEach(fn => fn());
}

export type Draft = {value: string; base: string};
export function useDraft(path: string) {
  const {account, wid} = useShell();
  return useAccountDraft(account, wid, path);
}
export function useAccountDraft(account: string, wid: string, path: string) {
  const key = prefix + JSON.stringify([account, wid, path]);
  const snapshot = useSyncExternalStore(subscribe, () => read(key));
  let draft: Draft | null = null;
  try {
    const data = snapshot && JSON.parse(snapshot);
    if (typeof data?.value === "string" && typeof data?.base === "string") draft = data;
  } catch {
    // Ignore malformed stored drafts.
  }
  const set = useCallback(
    (value: string, base = "") => write(key, value === base ? "" : JSON.stringify({value, base})),
    [key],
  );
  const clear = useCallback(() => {
    if (read(key) === snapshot) write(key, "");
  }, [key, snapshot]);
  return {draft, set, clear};
}

// Keep unrelated workspace queries (members, projects, views...) warm.
export function taskScopes(wid: string, pid: string) {
  return [
    keys.project(pid),
    ...["planning", "dashboard", "portfolio", "pulse", "unowned-critical", "stars", "recent", "search"].map(k =>
      keys.workspace(wid, k),
    ),
  ];
}
