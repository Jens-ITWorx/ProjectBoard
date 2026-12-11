import {useEffect,useRef,type ReactNode,type ButtonHTMLAttributes} from "react";
export function Button(props:ButtonHTMLAttributes<HTMLButtonElement>){return <button {...props} className={["pb-button",props.className].filter(Boolean).join(" ")}/>}
export function Modal({label,onClose,children}:{label:string;onClose:()=>void;children:ReactNode}){
 const ref=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const dialog=ref.current;const previous=document.activeElement as HTMLElement|null;dialog?.showModal();return()=>{dialog?.close();previous?.focus()}},[]);
 return <dialog ref={ref} aria-label={label} className="palette" onCancel={e=>{e.preventDefault();onClose()}}>{children}</dialog>
}
export function Panel({title,children}:{title:string;children:ReactNode}){return <section className="pb-panel"><h2>{title}</h2>{children}</section>}
