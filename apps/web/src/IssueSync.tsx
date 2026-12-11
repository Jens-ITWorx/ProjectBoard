import {useEffect,useState} from "react";
type Repo={id:string;full_name:string;provider:string};
type Status={enabled:boolean;repository_id?:string;repository?:string;synced_at?:string|null;last_error?:string|null;links?:Record<string,number>;errors?:{key:string;error:string}[]};
export function IssueSync({pid,token,linked}:{pid:string;token:string;linked:Repo[]}){
 const [status,setStatus]=useState<Status>({enabled:false}),[choice,setChoice]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const url="/api/v1/projects/"+pid+"/issue-sync";
 const gitea=linked.filter(r=>r.provider==="gitea");
 async function call(method="GET",body?:unknown){const r=await fetch(url,{method,headers:{Authorization:"Bearer "+token,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined});if(!r.ok)throw new Error(await r.text());if(r.status!==204)setStatus(await r.json());else setStatus({enabled:false})}
 async function run(fn:()=>Promise<void>){setBusy(true);setError("");try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 useEffect(()=>{void run(()=>call())},[pid,token]);
 const selected=choice||gitea[0]?.id||"";
 return <section aria-label="Issue sync"><h3>Gitea issue sync</h3>{error&&<p role="alert">{error}</p>}
  {status.enabled?<><p>Tasks sync with issues in <strong>{status.repository}</strong>. Last pass: {status.synced_at??"pending"}.{status.links&&" "+Object.entries(status.links).map(([k,v])=>v+" "+k).join(", ")}</p>{status.last_error&&<p>{status.last_error}</p>}{status.errors?.map(e=><p key={e.key}>{e.key}: {e.error}</p>)}<button disabled={busy} onClick={()=>void run(()=>call())}>Refresh</button><button disabled={busy} onClick={()=>void run(()=>call("DELETE"))}>Stop issue sync</button></>
  :gitea.length?<><select aria-label="Issue sync repository" value={selected} onChange={e=>setChoice(e.target.value)}>{gitea.map(r=><option key={r.id} value={r.id}>{r.full_name}</option>)}</select><button disabled={busy||!selected} onClick={()=>void run(()=>call("PUT",{repository_id:selected}))}>Sync tasks with issues</button></>
  :<p>Link a Gitea repository to sync tasks with its issues.</p>}
 </section>
}
