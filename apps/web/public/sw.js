self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
// Never cache authenticated API responses, tokens or private workspace content.
self.addEventListener("fetch",event=>{
 const url=new URL(event.request.url);
 if(event.request.method!=="GET"||url.origin!==self.location.origin||!["/icon.svg","/manifest.webmanifest"].includes(url.pathname))return;
 event.respondWith(fetch(event.request));
});
