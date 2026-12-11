import { createPortal } from "react-dom";
import { useKanbanDrag, type DropPosition } from "./KanbanDrag";
import { TaskActions } from "./TaskActions";
import {useEffect,useState} from "react";
type Task={board_position:number|null;id:string;project_id:string;key:string;title:string;description:string;priority:string;status:string;project:string;assignee:string|null;due_date:string|null;milestone_id:string|null};
type Milestone={id:string;name:string;due_date:string|null;tasks:{id:string;title:string;status:string}[]};
type View={id:string;name:string;mode:string;status:string|null};
type Template={id:string;name:string;tasks:{title:string}[]};
type Schedule={id:string;template_id:string;interval_days:number;next_due:string};
type Project={id:string;name:string;status:string;total:number;done:number;blocked:number};
const statuses=["inbox","backlog","ready","in_progress","verification","done","cancelled"];
const statusLabels:Record<string,string>={inbox:"Inbox",backlog:"Backlog",ready:"Ready",in_progress:"In progress",verification:"Verification",done:"Done",cancelled:"Cancelled"};
const dateLabel=new Intl.DateTimeFormat("en",{month:"short",day:"numeric",timeZone:"UTC"});
export function Planning({wid,pid,token,onOpenTask}:{wid:string;pid:string;token:string;onOpenTask:(projectId:string,taskId:string)=>void}){
 const [mode,setMode]=useState("all"),[filter,setFilter]=useState(""),[tasks,setTasks]=useState<Task[]>([]),[milestones,setMilestones]=useState<Milestone[]>([]),[views,setViews]=useState<View[]>([]),[templates,setTemplates]=useState<Template[]>([]),[portfolio,setPortfolio]=useState<Project[]>([]),[error,setError]=useState(""),[busy,setBusy]=useState(true),[members,setMembers]=useState<{subject:string;role:string}[]>([]);
 const [schedules,setSchedules]=useState<Schedule[]>([]);
 const [dropTarget,setDropTarget]=useState("");
 const [layout,setLayout]=useState<"board"|"list">("board");
 const w="/workspaces/"+wid,p="/projects/"+pid;
 async function api<T>(path:string,method="GET",body?:unknown):Promise<T>{const r=await fetch("/api/v1"+path,{method,headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok)throw Error(await r.text());return (r.status===204?undefined:await r.json()) as T}
 async function refresh(){const rows:Task[]=[];for(let offset=0;;offset+=100){const page=await api<{tasks:Task[];has_more:boolean}>(w+"/planning?mode="+mode+"&offset="+offset);rows.push(...page.tasks);if(!page.has_more)break}setTasks(rows);setMembers(await api<{subject:string;role:string}[]>(w+"/planning-members"));setViews(await api<View[]>(w+"/saved-views"));setTemplates(await api<Template[]>(w+"/templates"));setPortfolio(await api<Project[]>(w+"/portfolio"));setMilestones(pid?await api<Milestone[]>(p+"/roadmap"):[]);setSchedules(pid?await api<Schedule[]>(p+"/recurring"):[])}
 async function run(fn:()=>Promise<unknown>){setBusy(true);setError("");try{await fn();await refresh()}catch(e){setError(String(e))}finally{setBusy(false)}}
 useEffect(()=>{void run(async()=>{})},[wid,pid,token,mode]);
 function selectMode(next:string){
  if(next===mode)return;
  setBusy(true);
  setMode(next);
 }
 const showBoard=mode==="all"&&layout==="board";
 const visible=tasks.filter(t=>!filter||t.status===filter).sort((a,b)=>a.project_id.localeCompare(b.project_id)||(a.board_position??Number.MAX_SAFE_INTEGER)-(b.board_position??Number.MAX_SAFE_INTEGER)||a.key.localeCompare(b.key));
 function move(t:Task,status:string){void run(()=>api("/projects/"+t.project_id+"/tasks/"+t.id,"PUT",{title:t.title,description:t.description,priority:t.priority,status}))}
 function place(task:Task, position:DropPosition){
  const sameLane=visible.filter(row=>row.status===task.status&&row.project_id===task.project_id);
  const current=sameLane.findIndex(row=>row.id===task.id);
  if(task.status===position.status&&(sameLane[current+1]?.id??null)===position.before)return;
  void run(async()=>{
   try{
    const result=await api<{status:string;task_ids:string[]}>(`/projects/${task.project_id}/tasks/${task.id}/board-placement`,"PUT",{
     from_status:task.status,status:position.status,before_task_id:position.before,
    });
    const indexes=new Map(result.task_ids.map((id,index)=>[id,index]));
    setTasks(rows=>rows.map(row=>indexes.has(row.id)?{...row,status:result.status,board_position:indexes.get(row.id)!}:row));
   }catch(error){
    await refresh().catch(()=>{});
    throw error;
   }
  });
 }
 const drag=useKanbanDrag((card,position)=>{
  const task=tasks.find(row=>row.id===card.id);
  if(task&&!busy)place(task,position);
 });
 function taskCard(t:Task){
  const taskPath="/projects/"+t.project_id+"/tasks/"+t.id;
  function shift(direction:number){void run(()=>api(taskPath+"/board-position","PUT",{direction}))}
  return <article className="work-card" key={t.id} data-board-card={t.id} data-board-project={t.project_id}
   data-drag-source={drag.dragged?.id===t.id||undefined} data-insert-at={drag.position?.marker===t.id?drag.position.edge:undefined}>
   <div className="work-card-top">
    <span className="task-key">{t.key}</span>
    <div className="work-card-controls">
     {showBoard&&<button className="card-icon drag-handle" type="button" disabled={busy}
      title="Drag to move" aria-label={"Drag "+t.title+" to another status"}
      onPointerDown={event=>drag.start(event,t)} onPointerMove={drag.move} onPointerUp={drag.end}
      onPointerCancel={drag.cancelPointer} onLostPointerCapture={drag.cancelPointer}>⋮⋮</button>}
     <TaskActions title={t.title} disabled={busy}>{close=><>
      <label className="task-action-status">Status<select aria-label="Task status" value={t.status} disabled={busy} onChange={event=>{close();move(t,event.target.value)}}>
       {statuses.map(status=><option key={status} value={status}>{statusLabels[status]}</option>)}
      </select></label>
      <div className="task-actions-order">
       <button type="button" disabled={busy} onClick={()=>{close();shift(-1)}}><span aria-hidden="true">↑</span> Move up</button>
       <button type="button" disabled={busy} onClick={()=>{close();shift(1)}}><span aria-hidden="true">↓</span> Move down</button>
      </div>
      <details className="work-card-plan">
       <summary>Task plan</summary>
       <form key={JSON.stringify([t.assignee,t.due_date,t.milestone_id])} onSubmit={event=>{
        event.preventDefault();
        const form=new FormData(event.currentTarget);
        void run(()=>api(taskPath+"/plan","PUT",{assignee:form.get("assignee")||null,due_date:form.get("due")||null,milestone_id:form.get("milestone")||null}));
       }}>
        <label>Assignee<select name="assignee" disabled={busy} defaultValue={t.assignee||""}><option value="">Unassigned</option>{members.map(member=><option key={member.subject} value={member.subject}>{member.subject} · {member.role}</option>)}</select></label>
        <label>Deadline<input name="due" type="date" disabled={busy} defaultValue={t.due_date||""}/></label>
        <label>Milestone<select name="milestone" disabled={busy} defaultValue={t.milestone_id||""}><option value="">None</option>{t.project_id===pid?milestones.map(milestone=><option key={milestone.id} value={milestone.id}>{milestone.name}</option>):t.milestone_id&&<option value={t.milestone_id}>Current milestone</option>}</select></label>
        <button disabled={busy}>Save plan</button>
       </form>
      </details>
     </>}</TaskActions>
    </div>
   </div>
   <button type="button" className="work-card-title" onClick={()=>onOpenTask(t.project_id,t.id)}>{t.title}</button>
   <p className="work-card-project" title={t.assignee?`${t.project} · ${t.assignee}`:t.project}>{t.project}{t.assignee&&` · ${t.assignee}`}</p>
   <div className="work-card-meta">
    {!showBoard&&<span className="task-list-status"><i className="status-dot" data-tone={t.status} aria-hidden="true"/>{statusLabels[t.status]}</span>}
    <span className="priority-label" data-priority={t.priority}><i aria-hidden="true"/>{t.priority}</span>
    {t.due_date&&<time dateTime={t.due_date}>{dateLabel.format(new Date(t.due_date+"T00:00:00Z"))}</time>}
   </div>
  </article>
 }
 return <section className="planning-workspace">
  {error&&<p role="alert">{error}</p>}
  <div aria-busy={busy}>
   <fieldset className="planning-toolbar" disabled={busy}>
    <nav className="planning-tabs" aria-label="Planning views">{[["all","Kanban"],["inbox","Inbox"],["mine","My Work"],["focus","Focus"]].map(([value,label])=><button key={value} aria-pressed={mode===value} onClick={()=>selectMode(value)}>{label}</button>)}</nav>
    <div className="planning-filters">
     {mode==="all"&&<div className="planning-layout" role="group" aria-label="Task layout">
      <button aria-pressed={layout==="board"} onClick={()=>setLayout("board")}>Board</button>
      <button aria-pressed={layout==="list"} onClick={()=>setLayout("list")}>List</button>
     </div>}
     <select aria-label="Status filter" value={filter} onChange={event=>setFilter(event.target.value)}><option value="">All statuses</option>{statuses.map(status=><option key={status} value={status}>{statusLabels[status]}</option>)}</select>
     <details className="saved-views"><summary>Saved views</summary><div className="saved-views-content">
      <form onSubmit={event=>{event.preventDefault();const form=new FormData(event.currentTarget);void run(()=>api(w+"/saved-views","POST",{name:form.get("name"),mode,status:filter||null}))}}><input name="name" aria-label="Saved view name" placeholder="Name this view" required/><button>Save view</button></form>
      {views.map(view=><div key={view.id} className="saved-view-row"><button onClick={()=>{selectMode(view.mode);setFilter(view.status||"")}}>{view.name}</button><button aria-label={"Delete "+view.name} onClick={()=>void run(()=>api(w+"/saved-views/"+view.id,"DELETE"))}>Delete</button></div>)}
     </div></details>
    </div>
   </fieldset>
 {mode==="inbox"&&pid&&<form onSubmit={event=>{
  event.preventDefault();
  const form=event.currentTarget;
  const title=String(new FormData(form).get("title")||"").trim();
  if(title)void run(async()=>{await api(p+"/tasks/inbox","POST",{title});form.reset()});
 }}><input name="title" aria-label="Inbox task" disabled={busy} required maxLength={300}/><button disabled={busy}>Capture task</button></form>}
   <div className="planning-result" role="status">{busy&&tasks.length===0?"Loading tasks…":`${visible.length} ${visible.length===1?"task":"tasks"}`}</div>
   {showBoard?<div ref={drag.board} className="kanban-board" role="region" aria-label="Kanban board" tabIndex={0} data-dragging={!!drag.dragged||undefined}>
    {statuses.map(status=>{
     const cards=visible.filter(task=>task.status===status);
     const selected=drag.position?.status===status;
     return <section className="kanban-column" key={status} data-board-status={status} data-drop-target={selected||undefined}>
      <header className="kanban-column-heading"><span className="status-dot" data-tone={status} aria-hidden="true"/><h2>{statusLabels[status]}</h2><span className="lane-count">{cards.length}</span></header>
      <div className="kanban-cards" data-insert-empty={selected&&!drag.position?.marker||undefined}>{cards.length?cards.map(taskCard):<p className="empty-lane">{busy?"…":"No tasks"}</p>}</div>
     </section>
    })}
   </div>:<div className="planning-list" role="region" aria-label="Task list">{visible.length?visible.map(taskCard):!busy&&<p className="panel-empty">No tasks match this view.</p>}</div>}
   {drag.dragged&&createPortal(<div ref={drag.ghost} className="kanban-drag-preview" aria-hidden="true">
    <span>{drag.dragged.key}</span><strong>{drag.dragged.title}</strong>
   </div>,document.body)}
   <fieldset className="planning-secondary" disabled={busy}>
 <h3>Portfolio</h3>{portfolio.map(v=><article key={v.id}>{v.name} · {v.status} · {v.done}/{v.total} completed · {v.blocked} blocked</article>)}
 {pid&&<><h3>Roadmap</h3><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void run(()=>api(p+"/milestones","POST",{name:f.get("name"),due_date:f.get("due")||null}))}}><input name="name" aria-label="Milestone name" required/><input name="due" type="date" aria-label="Milestone deadline"/><button>Add milestone</button></form>{milestones.map(m=><article key={m.id}><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void run(()=>api(p+"/milestones/"+m.id,"PUT",{name:f.get("name"),due_date:f.get("due")||null}))}}><input name="name" aria-label="Milestone name" defaultValue={m.name} required/><input name="due" type="date" aria-label="Milestone deadline" defaultValue={m.due_date||""}/><button>Update</button></form><button disabled={m.tasks.length>0} onClick={()=>void run(()=>api(p+"/milestones/"+m.id,"DELETE"))}>Delete milestone</button><progress aria-label={m.name+" completion"} max={Math.max(1,m.tasks.length)} value={m.tasks.filter(t=>t.status==="done").length}/>{m.tasks.map(t=><p key={t.id}>{t.title} · {t.status}</p>)}</article>)}</>}
 <h3>Template library</h3><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void run(()=>api(w+"/templates","POST",{name:f.get("name"),tasks:String(f.get("tasks")).split("\n").map(t=>t.trim()).filter(Boolean).map(title=>({title}))}))}}><input name="name" aria-label="Template name" required/><textarea name="tasks" aria-label="Task titles, one per line" required/><button>Create template</button></form>{templates.map(t=><article key={t.id}>{t.name} · {t.tasks.length} tasks <button onClick={()=>void run(()=>api(w+"/templates/"+t.id,"DELETE"))}>Delete template</button> {pid&&<button onClick={()=>void run(()=>api(p+"/templates/"+t.id+"/apply","POST"))}>Apply to selected project</button>}</article>)}
 {pid&&<section aria-label="Recurring templates">
  <h3>Recurring templates</h3>
  {templates.length>0&&<form onSubmit={event=>{
   event.preventDefault();
   const form=event.currentTarget, values=new FormData(form);
   void run(async()=>{
    await api(p+"/recurring","POST",{template_id:values.get("template"),interval_days:Number(values.get("interval")),next_due:values.get("date")});
    form.reset();
   });
  }}>
   <label>Recurring template <select name="template" required defaultValue=""><option value="">Select template</option>{templates.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
   <label>Interval in days <input name="interval" type="number" min={1} max={365} defaultValue={7} required/></label>
   <label>First run (UTC) <input name="date" type="date" max="9998-12-31" required/></label>
   <button>Schedule template</button>
  </form>}
  {schedules.map(schedule=><article key={schedule.id}>
   <strong>{templates.find(t=>t.id===schedule.template_id)?.name||"Template"}</strong>
   <p>Every {schedule.interval_days} days · Next run {schedule.next_due} (UTC)</p>
   <button onClick={()=>void run(()=>api(p+"/recurring/"+schedule.id,"DELETE"))}>Remove schedule</button>
  </article>)}
 </section>}
   </fieldset>
  </div>
 </section>
}
