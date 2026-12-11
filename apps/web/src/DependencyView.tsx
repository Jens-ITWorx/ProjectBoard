import { useEffect, useState } from "react";

type TaskLink = { id: string; key: string; title: string };
type TaskRelations = { task: TaskLink; parent: TaskLink | null; prerequisites: TaskLink[]; blocker: string | null };
type Page = { tasks: TaskRelations[]; has_more: boolean };

export function DependencyView({ projectId, token, onTask }: {
  projectId: string;
  token: string;
  onTask: (id: string) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError("");
    fetch(`/api/v1/projects/${projectId}/dependencies?offset=${offset}`, {
      headers: { Authorization: "Bearer " + token },
      signal: controller.signal,
    }).then(response => {
      if (!response.ok) throw new Error("Could not load dependencies (" + response.status + ")");
      return response.json();
    }).then(setPage).catch(problem => {
      if (!controller.signal.aborted) setError(String(problem));
    });
    return () => controller.abort();
  }, [projectId, token, offset]);

  function taskLink(task: TaskLink) {
    return <button type="button" onClick={() => onTask(task.id)}>{task.key} · {task.title}</button>;
  }

  return <section aria-label="Project dependencies">
    {error && <p role="alert">{error}</p>}
    {!page && !error && <p role="status">Loading dependencies…</p>}
    {page?.tasks.length === 0 && <p role="status">No task dependencies or blockers.</p>}
    {page?.tasks.map(row => <article key={row.task.id}>
      <h3>{taskLink(row.task)}</h3>
      {row.parent && <div>Parent {taskLink(row.parent)}</div>}
      {row.prerequisites.length > 0 && <div>Prerequisites
        <ul>{row.prerequisites.map(task => <li key={task.id}>{taskLink(task)}</li>)}</ul>
      </div>}
      {row.blocker && <p>Blocker · {row.blocker}</p>}
    </article>)}
    {offset > 0 && <button onClick={() => setOffset(offset - 100)}>Previous dependencies</button>}
    {page?.has_more && <button onClick={() => setOffset(offset + 100)}>More dependencies</button>}
  </section>;
}
