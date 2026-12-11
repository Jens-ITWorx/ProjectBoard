import {useEffect,useState} from "react";
type InstallEvent=Event&{prompt:()=>Promise<void>;userChoice:Promise<{outcome:string}>};
export function InstallApp(){
 const [event,setEvent]=useState<InstallEvent|null>(null),[installed,setInstalled]=useState(false);
 useEffect(()=>{const capture=(e:Event)=>{e.preventDefault();setEvent(e as InstallEvent)};const done=()=>{setInstalled(true);setEvent(null)};window.addEventListener("beforeinstallprompt",capture);window.addEventListener("appinstalled",done);setInstalled(matchMedia("(display-mode: standalone)").matches);return()=>{window.removeEventListener("beforeinstallprompt",capture);window.removeEventListener("appinstalled",done)}},[]);
 if(installed)return null;
 return event?<button onClick={()=>void event.prompt().then(()=>event.userChoice).then(()=>setEvent(null))}>Install ProjectBoard</button>:<details className="install-help"><summary>Install app</summary><small>Use your browser’s Add to Home Screen or Install menu when available.</small></details>
}
