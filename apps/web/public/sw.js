// PB-1204: cache the app shell so the app opens without a network; never cache API data, tokens or auth pages.
// Bump VERSION when this file's caching rules change; hashed /assets/ files are kept by name and cleaned per version.
const VERSION = "shell-v2";
const SHELL = ["/", "/manifest.webmanifest", "/icon.svg"];

self.addEventListener("install", event => {
  event.waitUntil(
    caches
      .open(VERSION)
      .then(async cache => {
        await cache.addAll(SHELL);
        // Also the scripts and styles the shell loads, so the very first visit already works offline later.
        const html = await (await cache.match("/")).text();
        const assets = [...new Set(html.match(/\/assets\/[^"'\s>]+/g) || [])];
        await cache.addAll(assets);
      })
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches
      .keys()
      .then(names => Promise.all(names.filter(name => name !== VERSION).map(name => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // private workspace data: always the network, never stored
  if (request.headers.has("authorization")) return;

  if (request.mode === "navigate") {
    // Network first, so a sign-in callback (?code=…) and new releases always reach the server; offline, the shell.
    event.respondWith(fetch(request).catch(() => caches.match("/", {cacheName: VERSION})));
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    // Immutable hashed files: cache first, store on first use.
    event.respondWith(
      caches.open(VERSION).then(cache =>
        cache.match(request).then(
          hit =>
            hit ||
            fetch(request).then(response => {
              if (response.ok) cache.put(request, response.clone());
              return response;
            }),
        ),
      ),
    );
    return;
  }
  if (SHELL.includes(url.pathname)) {
    event.respondWith(fetch(request).catch(() => caches.match(request, {cacheName: VERSION})));
  }
});
