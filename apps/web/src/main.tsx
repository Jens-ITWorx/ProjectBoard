import {InstallApp} from "./InstallApp";
import React, {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {UserManager, WebStorageStateStore} from "oidc-client-ts";
import "./style.css";
import {Workspace as WorkspaceView} from "./Workspace";
const authority = import.meta.env.VITE_OIDC_ISSUER;
const clientId = import.meta.env.VITE_OIDC_CLIENT_ID;
const manager = authority && clientId ? new UserManager({authority, client_id:clientId, redirect_uri:location.origin+"/", response_type:"code", scope:"openid profile", userStore:new WebStorageStateStore({store:sessionStorage})}) : null;
type Workspace = {id:string;name:string;role:string};
function App(){
 const [rows,setRows]=useState<Workspace[]>([]);
 const [signed,setSigned]=useState(false);
 const [token,setToken]=useState("");
 const [selected,setSelected]=useState("");
 const [message,setMessage]=useState("Loading…");
 useEffect(()=>{async function load(){
  if(!manager){setMessage("OIDC is not configured.");return;}
  const user = new URLSearchParams(location.search).has("code") ? await manager.signinRedirectCallback() : await manager.getUser();
  if(location.search.includes("code=")) history.replaceState(null,"",location.pathname);
  if(!user || user.expired){setMessage("Sign in to view your workspaces.");return;}
  setSigned(true);setToken(user.access_token);
  const response=await fetch("/api/v1/workspaces",{headers:{Authorization:"Bearer "+user.access_token}});
  if(!response.ok) throw new Error("Workspace request failed ("+response.status+")");
  const workspaces:Workspace[]=await response.json();setRows(workspaces);if(workspaces.length===1)setSelected(workspaces[0].id);setMessage("");
 }load().catch(e=>setMessage(String(e)));},[]);
 return <main>
  <header className="app-bar">
   <div className="app-brand"><span className="brand-mark" aria-hidden="true"><i/><i/><i/></span><strong>ProjectBoard</strong></div>
   {signed&&rows.length>0&&<div className="workspace-picker" aria-label="Workspaces">
    {rows.map(workspace=><div key={workspace.id} className="workspace-option"><button aria-pressed={workspace.id===selected} onClick={()=>setSelected(workspace.id)}>{workspace.name}</button>{workspace.id===selected&&<span className="workspace-role">{workspace.role}</span>}</div>)}
   </div>}
   <div className="app-actions"><InstallApp/>{signed&&<button className="quiet-action" onClick={()=>manager?.removeUser().then(()=>{
 for(const key of Object.keys(sessionStorage)){
  if(key.startsWith("projectboard:current-project:"))sessionStorage.removeItem(key);
 }
 location.reload();
})}>Clear local session</button>}</div>
  </header>
  {(!signed||!selected||message)&&<section className="session-panel"><h1>Your workspaces</h1>{message&&<p role="status">{message}</p>}{manager&&!signed&&<button className="primary-action" onClick={()=>manager.signinRedirect().catch(e=>setMessage(String(e)))}>Sign in</button>}{signed&&!message&&rows.length===0&&<p>No workspace memberships yet.</p>}</section>}
  {selected&&token&&<WorkspaceView key={selected} id={selected} token={token} role={rows.find(w=>w.id===selected)?.role??""}/>}
 </main>;
}
createRoot(document.getElementById("root")!).render(<App/>);

if("serviceWorker" in navigator && import.meta.env.PROD) navigator.serviceWorker.register("/sw.js").catch(()=>{});
