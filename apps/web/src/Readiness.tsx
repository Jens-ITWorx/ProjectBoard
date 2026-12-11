import {useEffect,useState} from "react";
type Summary={total:number;done:number;verified:number;blocked:number;ready:boolean};
export function Readiness({pid,token}:{pid:string;token:string}){
 const [data,setData]=useState<Summary|null>(null),[error,setError]=useState("");
 async function refresh(){try{setError("");const r=await fetch("/api/v1/projects/"+pid+"/release-readiness",{headers:{Authorization:"Bearer "+token}});if(!r.ok)throw Error("Readiness unavailable");setData(await r.json())}catch(e){setError(String(e))}}
 useEffect(()=>{void refresh()},[pid,token]);
 return <section><h3>Project release readiness</h3><button onClick={()=>void refresh()}>Refresh</button>{error&&<p role="alert">{error}</p>}{data&&<><p>{data.ready?"Ready":"Not ready"}</p><div className="metrics"><article>Completed {data.done}/{data.total}</article><article>Criteria satisfied {data.verified}/{data.total}</article><article>Blocked {data.blocked}</article></div></>}</section>
}
