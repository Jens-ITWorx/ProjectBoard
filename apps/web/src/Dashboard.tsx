export type Project = { id: string; key: string; name: string; description: string; status: string };
export type WorkspaceSummary = { active_projects: number; tasks_by_status: Record<string, number>; explicit_blockers: number };
export type ProjectProgress = { id: string; total: number; done: number };

const workflow = [
  ['inbox', 'Inbox'], ['backlog', 'Backlog'], ['ready', 'Ready'], ['in_progress', 'In progress'],
  ['verification', 'Verification'], ['done', 'Done'],
];

function ProjectStatus({ status }: { status: string }) {
  return <span className="status-pill" data-tone={status}><i aria-hidden="true"/>{status.replaceAll('_', ' ')}</span>;
}

export function Dashboard({ summary, projects, portfolio, resumable, onProject, onProjects, onPlanning }: {
  summary: WorkspaceSummary | null;
  projects: Project[];
  portfolio: ProjectProgress[];
  resumable?: Project;
  onProject: (id: string) => void;
  onProjects: () => void;
  onPlanning: () => void;
}) {
  const counts = summary?.tasks_by_status ?? {};
  const completed = counts.done ?? 0;
  const open = Object.entries(counts).reduce((total, [status, count]) => total + (status === 'done' || status === 'cancelled' ? 0 : count), 0);
  const total = open + completed;
  const percentage = total ? Math.round(completed / total * 100) : 0;
  const projectProgress = new Map(portfolio.map(project => [project.id, project]));
  const displayedProjects = projects.filter(project => project.status !== 'archived')
    .sort((a, b) => Number(b.status === 'active') - Number(a.status === 'active') || a.name.localeCompare(b.name)).slice(0, 5);

  return <div className="dashboard">
    <div className="page-heading dashboard-heading">
      <h1>Workspace overview</h1>
      <button className="primary-action" onClick={onPlanning}>Open planning <span aria-hidden="true">↗</span></button>
    </div>

    <div className="overview-columns">
      <section className="progress-panel" aria-labelledby="overview-progress">
        <h2 id="overview-progress">Task progress</h2>
        {summary ? <>
          <div className="progress-number"><strong>{percentage}%</strong><span>completed</span></div>
          <div className="completion-caption"><span>{completed} of {total} tasks completed</span><span>{open} open</span></div>
          <progress aria-label="Workspace task completion" max={Math.max(total, 1)} value={completed}/>
          <dl className="workflow-breakdown">{workflow.map(([status, label]) => <div key={status}>
            <dt><span className="status-dot" data-tone={status} aria-hidden="true"/>{label}</dt><dd>{counts[status] ?? 0}</dd>
          </div>)}</dl>
        </> : <p className="panel-empty" role="status">Loading task progress…</p>}
      </section>

      <section className="attention-panel" aria-labelledby="overview-attention">
        <h2 id="overview-attention">Needs attention</h2>
        <dl className="attention-list">
          <div><dt><i className="attention-mark" data-tone="blocked" aria-hidden="true">!</i>Blocked tasks</dt><dd>{summary?.explicit_blockers ?? '—'}</dd></div>
          <div><dt><i className="attention-mark" data-tone="verification" aria-hidden="true">✓</i>Awaiting verification</dt><dd>{summary ? (counts.verification ?? 0) : '—'}</dd></div>
          <div><dt><i className="attention-mark" data-tone="ready" aria-hidden="true">→</i>Ready to start</dt><dd>{summary ? (counts.ready ?? 0) : '—'}</dd></div>
        </dl>
        {resumable && <div className="resume-row"><button className="quiet-action" onClick={() => onProject(resumable.id)}>Resume {resumable.name} <span aria-hidden="true">↗</span></button></div>}
      </section>
    </div>

    <section className="overview-panel" aria-labelledby="overview-projects">
      <div className="section-heading">
        <h2 id="overview-projects">Projects {summary && <span className="count-pill">{summary.active_projects}</span>}</h2>
        <button className="quiet-action" onClick={onProjects}>Manage projects <span aria-hidden="true">↗</span></button>
      </div>
      {displayedProjects.length === 0 && <p className="panel-empty">{summary ? 'No active projects in this workspace.' : 'Loading projects…'}</p>}
      {displayedProjects.length > 0 && <>
        <div className="projects-table-head" aria-hidden="true"><span>Project</span><span>Status</span><span>Tasks completed</span></div>
        <ul className="overview-projects">{displayedProjects.map(project => {
          const progress = projectProgress.get(project.id);
          return <li key={project.id}>
            <button className="project-row" onClick={() => onProject(project.id)}>
              <span className="project-identity"><span className="project-mark" aria-hidden="true" data-tone={project.status}>{project.key.slice(0, 2)}</span>
              <span className="project-row-text"><strong>{project.name}</strong><small>{project.description || project.key}</small></span></span>
              <ProjectStatus status={project.status}/>
              <span className="project-progress">{progress ? `${progress.done} / ${progress.total}` : '—'} <span className="sr-only">tasks completed</span></span>
              <span className="project-arrow" aria-hidden="true">↗</span>
            </button>
          </li>;
        })}</ul>
      </>}
    </section>
  </div>;
}
