// The service worker: the app shell offline, one build at a time, and
// uploads through Background Sync.
//
// Each worker belongs to one build, the version the service writes into
// VERSION as it serves this file, so the browser sees a new worker for
// every build. Installing it fetches every file of SHELL past the HTTP
// cache into a cache named for its version, and checks that each answer
// names that version in Tray-Version: a file of another build, as when a
// deploy lands during the download, fails the install, which the browser
// tries again later. A page is answered from its worker's cache alone, so
// the files a page runs are all of one build. A new worker waits once
// installed, until a page asks it to take over (APPLY) or no page runs the
// build before it; activating, it deletes every other build's cache.
// A shell file missing from the cache is fetched. Nothing else is
// intercepted or cached: /sw.js, /items, /items/<ID>, /blobs/<hex>,
// /settings, /readyz and the /events stream always go to the network.
// Its Background Sync uploads name VERSION as their build (upload.js).

import {drain, nameBuild} from "./upload.js";

const VERSION = "__TRAY_VERSION__";
nameBuild(VERSION);
const CACHE = `tray-shell-${VERSION}`;
const SHELL = [
  "/index.html", "/app.css", "/app.js", "/record.js", "/queue.js", "/upload.js", "/id.js",
  "/host.js", "/draw.js", "/paint.js", "/tree.js", "/state.js", "/photos.js", "/zoom.js", "/camera.js", "/encode.js",
  "/update.js", "/tray.wasm", "/cantarell.woff2",
  "/cantarell-OFL.txt", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
  "/icon-maskable-192.png", "/icon-maskable-512.png", "/icon-monochrome-192.png",
  "/icon-monochrome-512.png", "/favicon-16.png", "/favicon-32.png",
];
// The page's own addresses, all served by index.html.
const PAGES = new Set(["/", "/index.html", "/share"]);
const SYNC_TAG = "tray-upload";
// What a page posts to a waiting worker to have it take over.
const APPLY = "tray-apply";

async function fetchShell(cache) {
  await Promise.all(SHELL.map(async (path) => {
    const response = await fetch(path, {cache: "no-store"});
    const named = response.headers.get("Tray-Version");
    if (!response.ok || named !== VERSION) {
      throw new Error(`${path} answered ${response.status} for ${named ?? "no version"}, not ${VERSION}`);
    }
    await cache.put(path, response);
  }));
}

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then(fetchShell));
});

self.addEventListener("message", (event) => {
  if (event.data === APPLY) self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith("tray-shell-") && name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  const key = PAGES.has(url.pathname) ? "/index.html" : url.pathname;
  if (!SHELL.includes(key)) return;
  event.respondWith(caches.match(key, {cacheName: CACHE}).then((cached) => cached ?? fetch(event.request)));
});

self.addEventListener("sync", (event) => {
  if (event.tag !== SYNC_TAG) return;
  // A rejected sync is retried later by the browser.
  event.waitUntil(drain().then((waiting) => {
    if (waiting > 0) throw new Error(`${waiting} uploads are still waiting`);
  }));
});
