import {useEffect,useState} from "react";
type Agent={id:string;subject:string;permission:string;project_ids:string[]|null};
type GrantProject={id:string;name:string;key:string};
type Event={id:string;action:string;agent_id:string;task_id:string;note:string;created_at:string};
export function Agents({wid,pid,token,projects}:{wid:string;pid:string;token:string;projects:GrantProject[]}){
 const [agents,setAgents]=useState<Agent[]>([]),[events,setEvents]=useState<Event[]>([]),[subject,setSubject]=useState(""),[permission,setPermission]=useState("read"),[error,setError]=useState("");
 const base="/api/v1/workspaces/"+wid+"/agents";
 const [grants,setGrants]=useState<string[]|null>([pid]);
 async function api<T>(url:string,method="GET",body?:unknown):Promise<T>{const r=await fetch(url,{method,headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok)throw Error("Request failed: "+r.status);return await r.json()}
 async function refresh(){setError("");try{setAgents(await api<Agent[]>(base))}catch(e){setError(String(e))}try{setEvents(await api<Event[]>("/api/v1/projects/"+pid+"/agent-events"))}catch(e){setError(String(e))}}
 useEffect(()=>{void refresh()},[wid,pid,token]);
 return <section><h3>Agents & audit trail</h3>{error&&<p role="alert">{error}</p>}
  <form onSubmit={e=>{e.preventDefault();void api(base,"PUT",{subject,permission,project_ids:grants}).then(refresh).catch(e=>setError(String(e)))}}>
   <label>OIDC subject<input required value={subject} onChange={e=>setSubject(e.target.value)}/></label>
   <label>Agent permission<select value={permission} onChange={e=>setPermission(e.target.value)}>{["read","claim","disabled"].map(p=><option key={p}>{p}</option>)}</select></label>
   <fieldset>
    <legend>Project access</legend>
    <label><input type="checkbox" checked={grants===null} onChange={e=>setGrants(e.target.checked?null:[pid])}/>Entire workspace</label>
    {grants!==null&&projects.map(project=><label key={project.id}>
     <input type="checkbox" checked={grants.includes(project.id)} onChange={e=>setGrants(e.target.checked?[...grants,project.id]:grants.filter(id=>id!==project.id))}/>
     {project.key} · {project.name}
    </label>)}
   </fieldset>
   <button>Save agent</button>
  </form>
  {agents.map(a=><article key={a.id}><span>{a.subject} · {a.project_ids===null?"Entire workspace":`${a.project_ids.length} ${a.project_ids.length===1?"project":"projects"}`}</span><button onClick={()=>{setSubject(a.subject);setPermission(a.permission);setGrants(a.project_ids)}}>{a.permission}</button></article>)}
  <button onClick={()=>void refresh()}>Refresh audit</button>
  {events.map(e=><article key={e.id}><strong>{e.action}</strong><span>{e.created_at} · {e.note}</span></article>)}
 </section>
}
