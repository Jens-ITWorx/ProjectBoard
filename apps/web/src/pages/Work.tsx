import {useState, useLayoutEffect} from "react";
import {useQuery} from "@tanstack/react-query";
import {Link, useSearchParams, useLocation} from "react-router";
import {useCards} from "./Board";
import {byUrgency, type BoardTask} from "./boardModel";
import {isOpen} from "./TaskCard";
import {useShell} from "../shell/Layout";
import {Page} from "../shell/Page";
import {usePeople, type Schemas} from "../api/queries";
import {errorText, keys, useApi} from "../api/react";
import {locales, useI18n, type Lang} from "../i18n";
import {paths, recent} from "../routes";
import {LoadError, Skeleton, StatusBadge} from "../ui";
import {addDays, todayISO, weekday, isRealDate} from "../time";

const modes = ["mine", "calendar", "blocked", "review", "load", "health", "recent"] as const;
const ranges = ["day", "week", "month", "all"] as const;
type Estimates = Record<string, number>;
/** "Mon" … "Sun" / "ma" … "zo", from the browser, so they never need a translation. */
const weekdayNames = (lang: Lang) =>
  Array.from({length: 7}, (_, i) =>
    // 1 January 2024 was a Monday.
    new Intl.DateTimeFormat(locales[lang], {weekday: "short", timeZone: "UTC"}).format(Date.UTC(2024, 0, 1 + i)),
  );
function hours(key: string): Estimates {
  try {
    return JSON.parse(localStorage.getItem(key) || "{}") || {};
  } catch {
    return {};
  }
}
export default function Work() {
  const {wid, account} = useShell();
  return <WorkspacePlan key={wid + ":" + account} />;
}
function WorkspacePlan() {
  const {wid, account, projects} = useShell();
  const cards = useCards("");
  const api = useApi();
  const location = useLocation();
  const loaded = !!cards.data;
  useLayoutEffect(() => {
    if (!loaded) return;
    const page = document.querySelector("main");
    const key = "scroll:" + location.key;
    try {
      const y = sessionStorage.getItem(key);
      if (y) {
        const [top, inside] = JSON.parse(y);
        window.scrollTo({top, behavior: "instant"});
        if (page) page.scrollTop = inside;
      }
    } catch {
      /* storage optional */
    }
    return () => {
      try {
        sessionStorage.setItem(key, JSON.stringify([window.scrollY, page?.scrollTop || 0]));
      } catch {
        /* storage optional */
      }
    };
  }, [location.key, loaded]);
  const {lang, t, date} = useI18n();
  const person = usePeople(wid);
  const [params, set] = useSearchParams();
  const mode = modes.find(x => x === params.get("show")) ?? "mine";
  const calendar = mode === "calendar",
    load = mode === "load",
    health = mode === "health",
    blocked = mode === "blocked";
  const trends = useQuery({
    queryKey: keys.workspace(wid, "throughput"),
    queryFn: ({signal}) => api.get<Schemas["ThroughputWeek"][]>("/workspaces/" + wid + "/throughput", signal),
    enabled: health,
  });
  const today = todayISO();
  const selected = params.get("day") || today;
  const day = isRealDate(selected) && selected >= "1000-01-01" && selected <= "9998-12-31" ? selected : today;
  const range = [0, 1, 2, 3].find(i => String(i) === params.get("range")) ?? 1;
  const project = params.get("project") || "";
  const query = params.get("q") || "";
  function changeParams(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    set(next, {replace: true});
  }
  const pick = (v: string) => changeParams("day", v);
  const zoom = (i: number) => changeParams("range", String(i));
  const savedKey = "work-view:" + wid + ":" + account;
  const [saved, save] = useState(() => {
    try {
      return localStorage.getItem(savedKey) || "";
    } catch {
      return "";
    }
  });
  function remember(v: string) {
    try {
      if (v) localStorage.setItem(savedKey, v);
      else localStorage.removeItem(savedKey);
      save(v);
    } catch {
      warn(true);
    }
  }
  const pref = "capacity:" + wid + ":" + account;
  const [values, update] = useState(() => hours(pref));
  const [volatile, warn] = useState(false);
  const amount = (id: string, label: string, initial: number) => (
    <label className="estimate">
      {label}
      <input
        type="number"
        min="0"
        step="0.5"
        defaultValue={values[id] ?? initial}
        key={id}
        onChange={e => {
          const n = {...values, [id]: Math.max(0, Number(e.target.value))};
          update(n);
          try {
            localStorage.setItem(pref, JSON.stringify(n));
          } catch {
            warn(true);
          }
        }}
      />
    </label>
  );
  const start = range === 1 ? addDays(day, -weekday(day)) : range === 2 ? day.slice(0, 8) + "01" : day;
  const end = range === 2 ? addDays(start, 32).slice(0, 8) + "01" : addDays(start, range ? 7 : 1);
  const all = cards.data ?? [];
  const open = all.filter(x => isOpen(x.status)).sort(byUrgency);
  const groups = new Map<string, BoardTask[]>();
  const index = new Map(all.map(x => [x.id, x]));
  const impacts = new Map<string, number>();
  const unassigned = open.filter(x => !x.assignee).length;
  for (const x of open) for (const d of x.waiting ?? []) impacts.set(d.id, (impacts.get(d.id) ?? 0) + 1);
  for (const x of mode === "review" ? all : open) {
    if (
      (mode === "mine" && x.assignee !== account) ||
      (mode === "review" && x.status !== "verification" && !x.historical_done) ||
      (blocked && !x.blocked) ||
      mode === "recent" ||
      (project && x.project_id !== project) ||
      !(x.key + " " + x.title + " " + x.project).toLowerCase().includes(query.trim().toLowerCase()) ||
      (calendar && range !== 3 && x.due_date && (x.due_date < start || x.due_date >= end))
    )
      continue;
    const group = calendar ? (x.due_date ?? "") : load ? (x.assignee ?? "") : x.project_id;
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group)!.push(x);
  }
  const entries = [...groups];
  if (calendar) entries.sort(([a], [b]) => (a || "z").localeCompare(b || "z"));
  if (load) entries.sort((a, b) => (!a[0] ? -1 : !b[0] ? 1 : b[1].length - a[1].length));
  const links = recent
    .list(wid)
    .map(r => {
      const task = r.kind === "task" ? all.find(x => x.id === r.id) : null;
      const p = r.kind === "project" ? projects.find(x => x.id === r.id) : null;
      return task ? (
        <Link state={{inApp: true}} key={task.id} to={paths.task(wid, task.project_id, task.id)}>
          {task.key} · {task.title}
        </Link>
      ) : p ? (
        <Link key={p.id} to={paths.project(wid, p.id)}>
          {p.name}
        </Link>
      ) : null;
    })
    .filter(Boolean);
  const table = (id: string) => <Link to={paths.project(wid, id, "table")}>{t("work.bulk")}</Link>;
  const change = (n: number) =>
    pick(range === 2 ? (n < 0 ? addDays(start, -1) : end) : addDays(day, n * (range ? 7 : 1)));
  return (
    <Page title={t("planning.mine")}>
      <nav className="actions work-nav" aria-label={t("planning.mine")}>
        {modes.map(item => (
          <button
            type="button"
            className={"btn " + (item === mode ? "btn-primary" : "btn-secondary")}
            aria-current={item === mode ? "page" : undefined}
            key={item}
            onClick={() => {
              set({show: item});
            }}
          >
            {t(`work.tab.${item}`)}
          </button>
        ))}
      </nav>
      <details className="work-help">
        <summary>{t("work.help")}</summary>
        <p>{t("work.helpText")}</p>
        <Link to={paths.section(wid, "projects")}>{t("shell.projects")}</Link>
      </details>
      {mode !== "recent" && (
        <div className="actions plan-filter">
          <input
            type="search"
            aria-label={t("work.search")}
            placeholder={t("work.search")}
            value={query}
            onChange={e => changeParams("q", e.target.value)}
          />
          <select
            aria-label={t("shell.projects")}
            value={project}
            onChange={e => changeParams("project", e.target.value)}
          >
            <option value="">{t("planning.allProjects")}</option>
            {projects
              .filter(p => p.status !== "archived")
              .map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
          </select>
          {project && table(project)}
          <button type="button" className="btn btn-ghost" onClick={() => remember(params.toString() || "show=mine")}>
            {t("work.saveView")}
          </button>
          {saved && (
            <>
              <button className="btn btn-secondary" onClick={() => set(new URLSearchParams(saved))}>
                {t("work.savedView")}
              </button>
              <button className="btn" onClick={() => remember("")}>
                {t("work.forgetView")}
              </button>
            </>
          )}
          {volatile && <span role="alert">{t("work.saveFailed")}</span>}
        </div>
      )}
      {calendar && (
        <div className="plan-filter actions">
          {ranges.map((name, i) => (
            <button key={name} className="btn btn-secondary" aria-pressed={i === range} onClick={() => zoom(i)}>
              {t(`work.range.${name}`)}
            </button>
          ))}
          {range !== 3 && (
            <>
              <button className="btn" aria-label={t("work.previous")} onClick={() => change(-1)}>
                ‹
              </button>
              <input
                type="date"
                aria-label={t("work.tab.calendar")}
                value={day}
                min="1000-01-01"
                max="9998-12-31"
                onChange={e => {
                  if (e.target.value && e.target.validity.valid) pick(e.target.value);
                }}
              />
              <button className="btn" aria-label={t("work.next")} onClick={() => change(1)}>
                ›
              </button>
              <button className="btn" onClick={() => pick(today)}>
                {t("work.today")}
              </button>
            </>
          )}
        </div>
      )}
      {calendar && (range === 2 || range === 1) && (
        <div className="work-month">
          {weekdayNames(lang).map(d => (
            <strong key={d}>{d}</strong>
          ))}
          {Array.from({length: range === 1 ? 7 : 42}, (_, i) => addDays(start, i - weekday(start))).map(d => {
            const count = groups.get(d)?.length || 0;
            return d < start || d >= end ? (
              <span key={d} />
            ) : (
              <button
                className="btn"
                key={d}
                aria-current={d === today ? "date" : undefined}
                aria-label={date(d) + " · " + count}
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.set("day", d);
                  next.set("range", "0");
                  set(next);
                }}
              >
                {Number(d.slice(-2))}
                {count > 0 && <b>{count}</b>}
              </button>
            );
          })}
        </div>
      )}
      {load && <p>{t("work.loadHint")}</p>}
      {health && (
        <section className="weekly">
          <h2>{t("work.perWeek")}</h2>
          <LoadError error={errorText(trends.error)} busy={trends.isFetching} onRetry={() => void trends.refetch()} />
          {trends.data?.map(x => (
            <div key={x.start}>
              {date(x.start)}
              <meter
                aria-label={date(x.start)}
                min={0}
                max={Math.max(1, ...trends.data.map(v => v.completed))}
                value={x.completed}
              />
              {x.completed}
              {x.mean_hours != null && (
                <small>
                  {t("work.leadTime")} · {x.mean_hours} h
                </small>
              )}
            </div>
          ))}
          <small>{t("work.perWeekHint")}</small>
        </section>
      )}
      <LoadError error={errorText(cards.error)} busy={cards.isFetching} onRetry={() => void cards.refetch()} />
      {cards.isPending && <Skeleton lines={5} />}
      {cards.data && (
        <div className="work-lists" key={mode}>
          {mode === "recent" && links}
          {calendar && !entries.some(([k]) => k) && <p>{t("work.noDeadlines")}</p>}
          {!calendar && !(mode === "recent" ? links.length : entries.length) && (
            <p>
              {t("work.empty")}{" "}
              {mode === "mine" && unassigned > 0 ? (
                <Link to="?show=load">
                  {unassigned} {t("common.unassigned")}
                </Link>
              ) : (
                <Link to={paths.section(wid, "board")}>{t("shell.board")}</Link>
              )}
            </p>
          )}
          {entries.map(([key, items]) => {
            const name = calendar
              ? key
                ? date(key)
                : t("common.noDeadline")
              : load
                ? key
                  ? person(key)
                  : t("common.unassigned")
                : items[0].project;
            const sum = items.reduce((s, x) => s + (values[x.id] || 0), 0),
              cap = values["c:" + key] ?? 40;
            const tasks = items.map(x => (
              <div className="plan-row" key={x.id}>
                <Link
                  className="work-item"
                  state={{inApp: true, review: mode === "review"}}
                  to={paths.task(wid, x.project_id, x.id)}
                >
                  <span>
                    <span className="meta">
                      {x.project} · {x.key} {x.due_date && !calendar && date(x.due_date)}
                    </span>{" "}
                    {x.title}
                  </span>
                  {x.historical_done ? <strong>{t("work.importCheck")}</strong> : <StatusBadge status={x.status} />}
                </Link>
                {load && amount(x.id, x.key + " · h", 0)}
                {x.blocked && (
                  <div className="why">
                    {x.reason}
                    {x.waiting?.map(d => {
                      const dependency = index.get(d.id);
                      return (
                        <Link key={d.id} state={{inApp: true}} to={paths.task(wid, x.project_id, d.id)}>
                          ↳ {t("work.waitingFor")} {x.key.split("-").slice(0, -1).join("-")}-
                          {String(d.number).padStart(4, "0")} ·{" "}
                          {dependency?.assignee ? person(dependency.assignee) : t("common.unassigned")} ·{" "}
                          {t("work.dependents", {count: impacts.get(d.id) ?? 0})}
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            ));
            const batch = !project && (load || calendar || health) && (
              <details>
                <summary>{t("work.byProject")}</summary>
                {[...new Map(items.map(x => [x.project_id, x.project])).entries()].map(([id, title]) => (
                  <div key={id} className="plan-link">
                    {title} · {table(id)}
                  </div>
                ))}
              </details>
            );
            if (calendar && !key)
              return (
                <details key="none" open={entries.length === 1}>
                  <summary>
                    {name} · {items.length}
                  </summary>
                  {batch}
                  {tasks}
                </details>
              );
            const late = items.filter(x => x.due_date && x.due_date < today).length;
            return (
              <section key={key} className={calendar && key === today ? "plan-today" : ""}>
                <h2>
                  {name} · {items.length}
                </h2>
                {load && key && (
                  <div className="actions">
                    {amount("c:" + key, t("work.capacity"), 40)}
                    <meter aria-label={t("work.tab.load")} max={Math.max(cap, sum, 1)} value={sum} />
                    <strong className={sum > cap ? "tone-warning" : ""}>
                      {sum} / {cap} h · {t("work.notEstimated", {count: items.filter(x => !values[x.id]).length})}{" "}
                      {sum > cap && t("work.overCapacity")}
                    </strong>
                  </div>
                )}
                {health && (
                  <p>
                    {items.filter(x => x.blocked).length} {t("work.tab.blocked")} · {t("work.overdue", {count: late})} ·{" "}
                    {items.filter(x => !x.assignee).length} {t("common.unassigned")}
                  </p>
                )}
                {(blocked || health) && <Link to={paths.project(wid, key, "plan")}>{t("work.viewDependencies")}</Link>}
                {batch}
                {tasks}
              </section>
            );
          })}
        </div>
      )}
    </Page>
  );
}
