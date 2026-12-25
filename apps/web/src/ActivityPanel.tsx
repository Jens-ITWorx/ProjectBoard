import {useInfiniteQuery, useQuery} from "@tanstack/react-query";
import {CheckCheck, RefreshCw} from "lucide-react";
import {errorText, keys, useAction, useApi} from "./api/react";
import {useI18n} from "./i18n";
import {ActivityEntry} from "./ActivityEntry";
import {Button, EmptyState, Skeleton} from "./ui";
import type {Schemas} from "./api/queries";

type ActivityPage = Schemas["ActivityPage"];

export function ActivityPanel({wid, pid}: {wid: string; pid: string}) {
  const api = useApi();
  const {t} = useI18n();
  const action = useAction();
  const base = "/projects/" + pid;
  const activity = useInfiniteQuery({
    queryKey: keys.project(pid, "activity"),
    queryFn: ({signal, pageParam}) =>
      api.get<ActivityPage>(base + "/activity" + (pageParam === null ? "" : "?before=" + pageParam), signal),
    initialPageParam: null as number | null,
    getNextPageParam: last => last.next ?? undefined,
  });
  const notifications = useQuery({
    queryKey: keys.project(pid, "notifications"),
    queryFn: ({signal}) => api.get<Schemas["UnreadOut"]>(base + "/notifications", signal),
  });
  const events = activity.data?.pages.flatMap(p => p.events).filter(e => !e.quiet) ?? [];
  const error = errorText(action.error, activity.error, notifications.error);
  const refresh = () => Promise.all([activity.refetch(), notifications.refetch()]);
  const unread = notifications.data?.unread ?? 0;

  return (
    <>
      <div className="actions">
        <p role="status" className="grow">
          {notifications.data?.more ? t("activity.unreadMore", {count: unread}) : t("activity.unread", {count: unread})}
        </p>
        <Button
          icon={CheckCheck}
          disabled={!unread}
          busy={action.busy}
          onClick={() =>
            void action.run(
              () => api.post(base + "/notifications/read"),
              keys.project(pid, "notifications"),
              keys.project(pid, "activity"),
            )
          }
        >
          {t("activity.markAll")}
        </Button>
        <Button variant="ghost" icon={RefreshCw} busy={activity.isFetching} onClick={() => void refresh()}>
          {t("common.refresh")}
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {activity.isPending && <Skeleton lines={5} />}
      {activity.isSuccess && events.length === 0 && <EmptyState title={t("activity.empty")} />}
      {events.length > 0 && (
        <ul className="activity-list">
          {events.map(e => (
            <ActivityEntry key={e.seq} event={e} wid={wid} pid={pid}>
              {e.unread && (
                <Button
                  variant="ghost"
                  disabled={action.busy}
                  onClick={() =>
                    void action.run(
                      () => api.post(base + "/notifications/read-items", {seqs: e.seqs ?? [e.seq]}),
                      keys.project(pid, "notifications"),
                      keys.project(pid, "activity"),
                    )
                  }
                >
                  {t("activity.markRead")}
                </Button>
              )}
            </ActivityEntry>
          ))}
        </ul>
      )}
      {activity.hasNextPage && (
        <p style={{marginTop: 12}}>
          <Button busy={activity.isFetchingNextPage} onClick={() => void activity.fetchNextPage()}>
            {t("activity.older")}
          </Button>
        </p>
      )}
    </>
  );
}
