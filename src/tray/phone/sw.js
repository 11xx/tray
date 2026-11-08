// The service worker: the app shell offline, and uploads through Background
// Sync.
//
// Shell files are fetched from the network first and the cached copy is
// refreshed with each answer, so a changed file needs no new cache name;
// VERSION changes only when SHELL does. Nothing else is intercepted or
// cached: /items, /items/<ID>, /settings, /readyz and the /events stream
// always go to the network.

import {drain} from "./upload.js";

const VERSION = 2;
const CACHE = `tray-shell-${VERSION}`;
const SHELL = [
  "/index.html", "/app.css", "/app.js", "/record.js", "/queue.js", "/upload.js", "/id.js",
  "/host.js", "/draw.js", "/tree.js", "/state.js", "/tray.wasm", "/cantarell.woff2",
  "/cantarell-OFL.txt", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
  "/icon-maskable-192.png", "/icon-maskable-512.png",
];
// The page's own addresses, all served by index.html.
const PAGES = new Set(["/", "/index.html", "/share"]);
const SYNC_TAG = "tray-upload";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith("tray-shell-") && name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

async function networkFirst(request, key) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(request);
    if (response.ok) await cache.put(key, response.clone());
    return response;
  } catch (error) {
    const cached = await cache.match(key);
    if (cached) return cached;
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  const key = PAGES.has(url.pathname) ? "/index.html" : url.pathname;
  if (SHELL.includes(key)) event.respondWith(networkFirst(event.request, key));
});

self.addEventListener("sync", (event) => {
  if (event.tag !== SYNC_TAG) return;
  // A rejected sync is retried later by the browser.
  event.waitUntil(drain().then((waiting) => {
    if (waiting > 0) throw new Error(`${waiting} uploads are still waiting`);
  }));
});
