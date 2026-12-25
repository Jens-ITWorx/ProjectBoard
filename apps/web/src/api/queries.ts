import {useCallback, useMemo} from "react";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {useI18n} from "../i18n";
import {keys, useApi} from "./react";
import type {components} from "./schema";

// Shared reads used by the shell and by several pages, so they always share one cache entry.
// Every answer's shape comes from the backend's OpenAPI schema (npm run types:generate).
export type Schemas = components["schemas"];
export type Workspace = Schemas["WorkspaceOut"];
export type Project = Schemas["ProjectOut"];
export type Task = Schemas["TaskOut"];
export type TaskStatus = Task["status"];
export type Priority = Task["priority"];
export type Member = Schemas["Member"];
export const taskStatuses: TaskStatus[] = [
  "inbox",
  "backlog",
  "ready",
  "in_progress",
  "verification",
  "done",
  "cancelled",
];
export const taskPriorities: Priority[] = ["critical", "high", "normal", "low"];

/**
 * PB-1302: once per session, let the server store the readable name from this user's own verified token, so
 * activity shows names instead of OIDC subjects. Idempotent; failures are ignored (names are a nicety).
 */
export function useProfileSync() {
  const api = useApi();
  const client = useQueryClient();
  return useQuery({
    queryKey: ["profile-sync"],
    queryFn: async () => {
      const stored = await api.post<Schemas["ProfileOut"]>("/me/profile").catch(() => null);
      // PB-1401: member lists fetched before the name was stored would otherwise show the subject until they expire.
      if (stored?.display_name) await client.invalidateQueries({predicate: q => q.queryKey[2] === "members"});
      return stored;
    },
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
}

export function useWorkspaces() {
  const api = useApi();
  return useQuery({queryKey: keys.workspaces, queryFn: ({signal}) => api.get<Workspace[]>("/workspaces", signal)});
}

export function useProjects(wid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.workspace(wid, "projects"),
    queryFn: ({signal}) => api.pages<Project>("/workspaces/" + wid + "/projects", signal),
  });
}

export type Stats = Schemas["PortfolioProject"];

/** Figures of every project in the workspace, in one request. */
export function usePortfolio(wid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.workspace(wid, "portfolio"),
    queryFn: ({signal}) => api.get<Stats[]>(`/workspaces/${wid}/portfolio`, signal),
  });
}

export function useProjectTasks(pid: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: keys.project(pid ?? "", "tasks"),
    queryFn: ({signal}) => api.pages<Task>("/projects/" + pid + "/tasks", signal),
    enabled: !!pid,
  });
}

export function useUnread(pid: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: keys.project(pid ?? "", "notifications"),
    queryFn: ({signal}) => api.get<Schemas["UnreadOut"]>("/projects/" + pid + "/notifications", signal),
    enabled: !!pid,
    refetchInterval: 60_000,
  });
}

/** PB-1410: which optional areas (repositories, agents, integrations) a project uses. */
export type Features = Schemas["FeaturesOut"];
export function useFeatures(pid: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: keys.project(pid ?? "", "features"),
    queryFn: ({signal}) => api.get<Features>("/projects/" + pid + "/features", signal),
    enabled: !!pid,
    staleTime: 5 * 60_000,
  });
}

/** PB-1401: the workspace's members and agents with readable names (one cache entry for every screen). */
export function useMembers(wid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.workspace(wid, "members"),
    queryFn: ({signal}) => api.get<Member[]>("/workspaces/" + wid + "/planning-members", signal),
    enabled: !!wid,
    staleTime: 5 * 60_000,
  });
}

/** PB-1420: a workspace where one person works alone; assignee columns and initials then say nothing. */
export function useSolo(wid: string) {
  const members = useMembers(wid);
  return members.isSuccess && members.data.length <= 1;
}

/** An OIDC subject that means nothing to a person, such as a hash or UUID. */
export const OPAQUE_SUBJECT = /^[0-9a-f-]{20,}$/i;

/**
 * PB-1401: turns a subject (assignee, submitter, reviewer) into what people should read: the member's name, an
 * agent's name, the subject when it is readable, else "Unknown user". Never shows an opaque subject.
 */
export function usePeople(wid: string) {
  const {t} = useI18n();
  const members = useMembers(wid);
  const names = useMemo(() => new Map((members.data ?? []).map(m => [m.subject, m.name])), [members.data]);
  return useCallback(
    (subject: string) => {
      const name = names.get(subject) ?? subject;
      return OPAQUE_SUBJECT.test(name) ? t("common.unknownPerson") : name;
    },
    [names, t],
  );
}
