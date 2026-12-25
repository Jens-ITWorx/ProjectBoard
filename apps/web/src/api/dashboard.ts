import {useQuery} from "@tanstack/react-query";
import {keys, useApi} from "./react";
import type {Schemas, TaskStatus} from "./queries";
import type {ActivityEvent} from "../ActivityEntry";

// Mirrors the backend's Dashboard model (GET /workspaces/{wid}/dashboard, PB-1104).
export type DashTask = Omit<Schemas["DashTask"], "also"> & {
  also?: ("focus" | "blocked" | "overdue" | "review")[];
};
export type Counts = Schemas["Counts"];
export type Activity = ActivityEvent & {project_id: string; project: string};
export type DashProject = Schemas["DashProject"];
type Lists = "resume" | "focus" | "blocked" | "overdue" | "review";
/** The schema leaves the activity, the reasons and the statuses of this answer loose; the lists here are exact. */
export type Dashboard = Omit<Schemas["Dashboard"], Lists | "activity" | "flow"> &
  Record<Lists, DashTask[]> & {activity: Activity[]; flow: Record<TaskStatus, number>};

/** Only the overview needs complete attention lists. Other screens use the smaller pulse response. */
export function useDashboard(wid: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.workspace(wid, "dashboard"),
    queryFn: ({signal}) => api.get<Dashboard>(`/workspaces/${wid}/dashboard`, signal),
    enabled: !!wid,
    // PB-1502: the status strip is the workspace's pulse; it stays fresh without a reload.
    refetchInterval: 60_000,
  });
}
