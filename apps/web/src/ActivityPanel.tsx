import {useEffect,useState} from "react";
type Activity={seq:number;entity:string;operation:string;recorded_at:string|null};
export function ActivityPanel({pid,token}:{pid:string;token:string}){
 const [events,setEvents]=useState<Activity[]>([]),[unread,setUnread]=useState(0),[next,setNext]=useState<number|null>(null),[error,setError]=useState("");
 const base="/api/v1/projects/"+pid;
 async function api<T>(path:string,method="GET",signal?:AbortSignal):Promise<T>{const r=await fetch(base+path,{method,signal,headers:{Authorization:"Bearer "+token}});if(!r.ok)throw Error("Activity request failed");return r.json()}
 async function load(signal?:AbortSignal){const [a,n]=await Promise.all([api<{events:Activity[];next:number|null}>("/activity","GET",signal),api<{unread:number}>("/notifications","GET",signal)]);setEvents(a.events);setNext(a.next);setUnread(n.unread)}
 useEffect(()=>{const c=new AbortController();load(c.signal).catch(e=>{if(!c.signal.aborted)setError(String(e))});return()=>c.abort()},[pid,token]);
 return <section><h2>Activity & notifications</h2><p role="status">{unread} unread changes</p>{error&&<p role="alert">{error}</p>}<button onClick={()=>void api("/notifications/read","POST").then(()=>load()).catch(e=>setError(String(e)))}>Mark all read</button><button onClick={()=>void load().catch(e=>setError(String(e)))}>Refresh</button>{events.map(e=><article key={e.seq}>{e.entity.replaceAll("_"," ")} · {e.operation.toLowerCase()} <small>#{e.seq} · {e.recorded_at?new Date(e.recorded_at).toLocaleString():"Unknown time"}</small><button onClick={()=>void api("/notifications/"+e.seq+"/read","POST").then(()=>load()).catch(e=>setError(String(e)))}>Mark read</button></article>)}{next!==null&&<button onClick={()=>void api<{events:Activity[];next:number|null}>("/activity?before="+next).then(a=>{setEvents(v=>[...v,...a.events]);setNext(a.next)}).catch(e=>setError(String(e)))}>Load older activity</button>}</section>
}
