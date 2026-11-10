// The service worker of the builds that keep the shell in tray-shell-6,
// answering each file from that cache and refreshing it in the background:
// tests/phone/test_update.py crosses from it to the app's own worker.

// The service worker: the app shell offline, and uploads through Background
// Sync.
//
// Shell files are answered from the cache at once, so the app opens without
// waiting on the network, and fetched again REFRESH_DELAY later, once the
// page's own requests have gone, to refresh the cached copy: the service's
// ETag makes that a round trip with no body while the file is unchanged,
// and a changed file shows from the next open.
// A file not yet cached is fetched. A changed file needs no new cache name;
// VERSION changes only when SHELL does. Nothing else is intercepted or
// cached: /items, /items/<ID>, /blobs/<hex>, /settings, /readyz and the
// /events stream always go to the network.

import {drain} from "./upload.js";

const VERSION = 6;
const CACHE = `tray-shell-${VERSION}`;
const SHELL = [
  "/index.html", "/app.css", "/app.js", "/record.js", "/queue.js", "/upload.js", "/id.js",
  "/host.js", "/draw.js", "/paint.js", "/tree.js", "/state.js", "/photos.js", "/zoom.js", "/camera.js", "/encode.js",
  "/tray.wasm", "/cantarell.woff2",
  "/cantarell-OFL.txt", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
  "/icon-maskable-192.png", "/icon-maskable-512.png", "/icon-monochrome-192.png",
  "/icon-monochrome-512.png", "/favicon-16.png", "/favicon-32.png",
];
// The page's own addresses, all served by index.html.
const PAGES = new Set(["/", "/index.html", "/share"]);
const SYNC_TAG = "tray-upload";
const REFRESH_DELAY = 3000;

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

async function cacheFirst(event, key) {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(key);
  const refresh = async () => {
    const response = await fetch(event.request);
    if (response.ok) await cache.put(key, response.clone());
    return response;
  };
  if (cached === undefined) return refresh();
  const later = new Promise((resolve) => setTimeout(resolve, REFRESH_DELAY));
  event.waitUntil(later.then(refresh).catch(() => {}));
  return cached;
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  const key = PAGES.has(url.pathname) ? "/index.html" : url.pathname;
  if (SHELL.includes(key)) event.respondWith(cacheFirst(event, key));
});

self.addEventListener("sync", (event) => {
  if (event.tag !== SYNC_TAG) return;
  // A rejected sync is retried later by the browser.
  event.waitUntil(drain().then((waiting) => {
    if (waiting > 0) throw new Error(`${waiting} uploads are still waiting`);
  }));
});
