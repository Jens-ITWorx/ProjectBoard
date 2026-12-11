import {Dashboard, type Project, type ProjectProgress, type WorkspaceSummary} from "./Dashboard";
import {DependencyView} from "./DependencyView";
import {ProjectTransfer} from "./ProjectTransfer";
import {TaskPlan} from "./TaskPlan";
import {Modal,Button} from "./Design";
import {ActivityPanel} from "./ActivityPanel";
import {Integrations} from "./Integrations";
import {Planning} from "./Planning";
import {Readiness} from "./Readiness";
import {Verification} from "./Verification";
import {Agents} from "./Agents";
import {Repositories} from "./Repositories";
import {useEffect,useRef,useState} from "react";
type Task={id:string;key:string;title:string;description:string;status:string;priority:string};
type Item={id:string;title:string;done:boolean};
type Details={parent_id:string|null;blocker:string|null;prerequisites:string[];checklist:Item[]};
const statuses=["inbox","backlog","ready","in_progress","verification","done","cancelled"];
const priorities=["critical","high","normal","low"];
export function Workspace({id,token,role}:{id:string;token:string;role:string}){
 const resumeKey="projectboard:current-project:"+id;
 const [lastProject,setLastProject]=useState(()=>sessionStorage.getItem(resumeKey)||"");
 const [projects,setProjects]=useState<Project[]>([]),[pid,setPid]=useState(""),[tasks,setTasks]=useState<Task[]>([]),[tid,setTid]=useState("");
 const [details,setDetails]=useState<Details|null>(null),[filter,setFilter]=useState(""),[query,setQuery]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const [summary,setSummary]=useState<WorkspaceSummary|null>(null);
 const [portfolio,setPortfolio]=useState<ProjectProgress[]>([]);
 const [priorityFilter,setPriorityFilter]=useState("");
 const [page,setPage]=useState("Overview"),[palette,setPalette]=useState(false),[search,setSearch]=useState("");
 const navigation=useRef<HTMLElement>(null);
 const [results,setResults]=useState<{kind:string;id:string;project_id:string|null;task_id?:string;title:string}[]>([]),[pendingTask,setPendingTask]=useState("");
 useEffect(()=>{if(!palette||search.trim().length<2){setResults([]);return}const c=new AbortController();const timer=setTimeout(()=>{fetch("/api/v1/workspaces/"+id+"/search?q="+encodeURIComponent(search.trim()),{signal:c.signal,headers:{Authorization:"Bearer "+token}}).then(r=>{if(!r.ok)throw Error("Search failed");return r.json()}).then(setResults).catch(e=>{if(!c.signal.aborted)setError(String(e))})},250);return()=>{clearTimeout(timer);c.abort()}},[search,palette,id,token]);
 useEffect(()=>{if(pendingTask&&tasks.some(t=>t.id===pendingTask)){setTid(pendingTask);setPendingTask("")}},[tasks,pendingTask]);
 const pages=["Overview","Projects","Planning","Verification","Repositories","Agents","Integrations","Activity"];
 const pageIcons:Record<string,string>={Overview:"▦",Projects:"◇",Planning:"▤",Verification:"✓",Repositories:"⌘",Agents:"◎",Integrations:"⤨",Activity:"≋"};
 function navigate(destination:string){setPage(destination)}
 function openProject(projectId:string){setPid(projectId);setPage("Projects")}
 function openTask(projectId:string,taskId:string){
  openProject(projectId);
  setPendingTask(taskId);
  if(pid===projectId)void run(refreshTasks);
 }
 useEffect(()=>{
  const nav=navigation.current;
  if(nav && nav.scrollWidth>nav.clientWidth)nav.querySelector('[aria-current="page"]')?.scrollIntoView({block:"nearest",inline:"nearest"});
 },[page]);

 useEffect(()=>{const key=(e:KeyboardEvent)=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){e.preventDefault();setPalette(v=>!v)}if(e.key==="Escape"){setPalette(false);setTid("")}};window.addEventListener("keydown",key);return()=>window.removeEventListener("keydown",key)},[]);
 const [name,setName]=useState(""),[key,setKey]=useState(""),[title,setTitle]=useState(""),[item,setItem]=useState("");
 async function api<T>(path:string,method="GET",body?:unknown,signal?:AbortSignal):Promise<T>{
  const r=await fetch("/api/v1"+path,{method,signal,headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)});
  if(!r.ok)throw new Error(await r.text());
  return (r.status===204?undefined:await r.json()) as T;
 }
 async function all<T>(path:string){const result:T[]=[];for(let offset=0;;offset+=100){const page=await api<T[]>(path+"?limit=100&offset="+offset);result.push(...page);if(page.length<100)return result;}}
 async function run(fn:()=>Promise<void>){setBusy(true);setError("");try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 const base="/projects/"+pid+"/tasks";
 async function refreshProjects(){setProjects(await all<Project>("/workspaces/"+id+"/projects"))}
 async function refreshTasks(){setTasks(await all<Task>(base))}
 async function refreshDetails(){setDetails(await api<Details>(base+"/"+tid+"/details"))}
 useEffect(()=>{setPid("");setProjects([]);void run(refreshProjects)},[id,token]);
 useEffect(()=>{
  if(page!=="Overview")return;
  const controller=new AbortController(), workspace="/workspaces/"+id;
  void Promise.all([
   api<WorkspaceSummary>(workspace+"/summary","GET",undefined,controller.signal),
   api<ProjectProgress[]>(workspace+"/portfolio","GET",undefined,controller.signal),
  ]).then(([nextSummary,nextPortfolio])=>{
   if(!controller.signal.aborted){setSummary(nextSummary);setPortfolio(nextPortfolio)}
  }).catch(e=>{if(!controller.signal.aborted)setError(String(e))});
  return ()=>controller.abort();
 },[id,token,page]);
 useEffect(()=>{setTid("");setTasks([]);setDetails(null);if(pid)void run(refreshTasks)},[pid]);
 useEffect(()=>{setDetails(null);if(tid)void run(refreshDetails)},[tid]);
 const [showDependencies,setShowDependencies]=useState(false);
 const [dependencyRevision,setDependencyRevision]=useState(0);
 useEffect(()=>{if(pid){setLastProject(pid);sessionStorage.setItem(resumeKey,pid)}},[pid,resumeKey]);
 const resumableProject=projects.find(project=>project.id===lastProject);
 const project=projects.find(p=>p.id===pid),task=tasks.find(t=>t.id===tid);
 const visible=tasks.filter(t=>(!filter||t.status===filter)&&(!priorityFilter||t.priority===priorityFilter)&& (t.title+" "+t.key).toLowerCase().includes(query.toLowerCase()));
 return <div className="workspace-shell">
  <nav ref={navigation} aria-label="Workspace navigation" className="sidebar">
   <Button className="sidebar-search" onClick={()=>setPalette(true)} aria-label="Search · Ctrl K"><span aria-hidden="true">⌕</span> Search <kbd aria-hidden="true">Ctrl K</kbd></Button>
   {pages.map(v=><button key={v} aria-current={page===v?"page":undefined} onClick={()=>navigate(v)}><span className="nav-mark" aria-hidden="true">{pageIcons[v]}</span>{v}</button>)}
  </nav>
  <section className="workspace-content">
   {palette&&<Modal label="Command palette" onClose={()=>setPalette(false)}><input autoFocus aria-label="Search projects and navigation" value={search} onChange={e=>setSearch(e.target.value)}/><button onClick={()=>setPalette(false)}>Close</button>{pages.filter(v=>v.toLowerCase().includes(search.toLowerCase())).map(v=><button key={v} onClick={()=>{navigate(v);setPalette(false)}}>{v}</button>)}{results.map(r=><button key={r.kind+r.id} onClick={()=>{if(r.project_id)setPid(r.project_id);if(r.kind==="task")setPendingTask(r.id);if(r.kind==="evidence"&&r.task_id)setPendingTask(r.task_id);setPage(r.kind==="repository"?"Repositories":"Projects");setPalette(false)}}>{r.kind} · {r.title}</button>)}</Modal>}
   {error&&<p role="alert">{error}</p>}
   {page==="Overview"
    ? <Dashboard summary={summary} projects={projects} portfolio={portfolio} resumable={resumableProject} onProject={openProject} onProjects={()=>navigate("Projects")} onPlanning={()=>navigate("Planning")}/>
    : <div className="page-heading workspace-page-heading"><h1>{page}</h1>
      <label className="project-context">Project<select aria-label="Project" value={pid} onChange={e=>setPid(e.target.value)}><option value="">Select project</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name} · {p.status}</option>)}</select></label>
     </div>}
 <fieldset disabled={busy}>{page==="Projects"&&<form className="project-create" onSubmit={e=>{e.preventDefault();void run(async()=>{await api("/workspaces/"+id+"/projects","POST",{name,key});setName("");setKey("");await refreshProjects()})}}><input aria-label="Project name" placeholder="Project name" required value={name} onChange={e=>setName(e.target.value)}/><input aria-label="Project key" placeholder="Key" required pattern="[A-Z][A-Z0-9]{1,11}" value={key} onChange={e=>setKey(e.target.value.toUpperCase())}/><button className="primary-action">Create project</button></form>}
 {project&&page==="Projects"&&<><h2>{project.name}</h2><p>{tasks.filter(t=>t.status==="done").length} / {tasks.filter(t=>t.status!=="cancelled").length} completed</p><button onClick={()=>void run(async()=>{await api("/projects/"+pid,"PUT",{...project,status:project.status==="archived"?"active":"archived"});await refreshProjects()})}>{project.status==="archived"?"Restore":"Archive"}</button>
 <form onSubmit={e=>{e.preventDefault();void run(async()=>{await api(base,"POST",{title});setTitle("");await refreshTasks()})}}><input aria-label="New task" required value={title} onChange={e=>setTitle(e.target.value)}/><button>Add task</button></form>
 <input aria-label="Search tasks" value={query} onChange={e=>setQuery(e.target.value)}/><select aria-label="Filter status" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">All statuses</option>{statuses.map(s=><option key={s}>{s}</option>)}</select>
 <select aria-label="Filter priority" value={priorityFilter} onChange={e=>setPriorityFilter(e.target.value)}><option value="">All priorities</option>{priorities.map(p=><option key={p}>{p}</option>)}</select>{visible.map(t=><article key={t.id}><button onClick={()=>setTid(t.id)}>{t.key} · {t.title}</button><span>{t.status} · {t.priority}</span></article>)}
 {task&&<aside className="task-drawer" aria-label="Task details"><button onClick={()=>setTid("")}>Close task</button><h3>{task.key} · {task.title}</h3><label>Status <select value={task.status} onChange={e=>void run(async()=>{await api(base+"/"+tid,"PUT",{...task,status:e.target.value});await refreshTasks()})}>{statuses.map(s=><option key={s}>{s}</option>)}</select></label><label>Priority <select value={task.priority} onChange={e=>void run(async()=>{await api(base+"/"+tid,"PUT",{...task,priority:e.target.value});await refreshTasks()})}>{priorities.map(s=><option key={s}>{s}</option>)}</select></label>
 {details&&<><h4>Checklist</h4>{details.checklist.map(i=><article key={i.id}><label><input type="checkbox" checked={i.done} onChange={e=>void run(async()=>{await api(base+"/"+tid+"/checklist/"+i.id,"PUT",{title:i.title,done:e.target.checked});await refreshDetails()})}/>{i.title}</label><button onClick={()=>void run(async()=>{await api(base+"/"+tid+"/checklist/"+i.id,"DELETE");await refreshDetails()})}>Remove</button></article>)}<form onSubmit={e=>{e.preventDefault();void run(async()=>{await api(base+"/"+tid+"/checklist","POST",{title:item});setItem("");await refreshDetails()})}}><input aria-label="Checklist item" required value={item} onChange={e=>setItem(e.target.value)}/><button>Add item</button></form>
 <form key={tid+JSON.stringify(details)} onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void run(async()=>{await api(base+"/"+tid+"/relations","PUT",{parent_id:f.get("parent")||null,blocker:f.get("blocker")||null,prerequisites:f.getAll("dependency")});setDependencyRevision(value=>value+1);await refreshDetails()})}}><label>Parent task <select name="parent" defaultValue={details.parent_id||""}><option value="">None</option>{tasks.filter(t=>t.id!==tid).map(t=><option key={t.id} value={t.id}>{t.key} {t.title}</option>)}</select></label><label>Blocker <input name="blocker" defaultValue={details.blocker||""}/></label><h4>Prerequisites</h4>{tasks.filter(t=>t.id!==tid).map(t=><label key={t.id}><input type="checkbox" name="dependency" value={t.id} defaultChecked={details.prerequisites.includes(t.id)}/>{t.key} {t.title}</label>)}<button>Save relations</button></form></>}
 <TaskPlan key={"plan-"+tid} wid={id} pid={pid} tid={tid} token={token}/><Verification key={"verification-"+tid} pid={pid} tid={tid} token={token}/></aside>}</>}
 </fieldset>{project&&page==="Projects"&&<><button aria-expanded={showDependencies} onClick={()=>setShowDependencies(value=>!value)}>Task dependencies</button>{showDependencies&&<DependencyView key={pid+":"+dependencyRevision} projectId={pid} token={token} onTask={setTid}/>}</>}{project&&page==="Projects"&&<ProjectTransfer key={pid} projectId={pid} token={token} canExportProject={role==="owner"||role==="admin"} onImported={()=>run(refreshTasks)}/>} {page==="Planning"&&<Planning key={id+pid} wid={id} pid={pid} token={token} onOpenTask={openTask}/>}{pid&&["Overview","Verification"].includes(page)&&<Readiness key={pid} pid={pid} token={token}/>}{pid&&tid&&page==="Verification"&&<Verification key={"verification-"+tid} pid={pid} tid={tid} token={token}/>}{pid&&page==="Repositories"&&<Repositories key={pid} wid={id} pid={pid} token={token}/>}{pid&&page==="Agents"&&<Agents key={pid} wid={id} pid={pid} token={token} projects={projects}/>}{pid&&page==="Activity"&&<ActivityPanel key={pid} pid={pid} token={token}/>}{pid&&page==="Integrations"&&<Integrations key={pid} pid={pid} token={token}/>}</section></div>
}
