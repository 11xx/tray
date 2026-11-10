// The app's updates. The service names the build it runs: in the page it
// serves (index.html's tray-version), on every file of the app and in each
// message of its event stream. The page asks the browser to look for a new
// service worker as it opens, as it comes back to the front, and as the
// stream names a build other than its own, never while the phone is
// offline. A new worker downloads its build whole and waits (sw.js); the
// update is then ready. Applying it asks the waiting worker to take over,
// and the page reloads once it has.

const APPLY = "tray-apply";
const workers = navigator.serviceWorker;

/** The build this page runs. */
export const running = document.querySelector('meta[name="tray-version"]')?.content ?? "";

let registration = null, asked = null, applying = false, ready = () => {};
// Whether another page applied an update, so this page's build is no
// longer the one its worker answers for, and it is to reload.
let stale = false;

// Calls READY once a worker waits to take over from the one in control.
function waiting() {
  if (registration?.waiting && workers.controller) ready();
}

/** Registers the service worker, and calls ONREADY each time an update
 *  is ready. */
export function watch(onReady) {
  if (!workers) return;
  ready = onReady;
  // A page that opened without a worker gains its first; that is no
  // update.
  const controlled = workers.controller !== null;
  workers.addEventListener("controllerchange", () => {
    if (applying) location.reload();
    else if (controlled) {
      stale = true;
      ready();
    }
  });
  workers.register("/sw.js", {type: "module", scope: "/", updateViaCache: "none"}).then((found) => {
    registration = found;
    found.addEventListener("updatefound", () => {
      const worker = found.installing;
      worker?.addEventListener("statechange", () => worker.state === "installed" && waiting());
    });
    waiting();
    check();
  }).catch(() => {});
}

/** Asks the browser to look for a new worker, unless the phone is
 *  offline. */
export function check() {
  if (registration === null || !navigator.onLine) return;
  registration.update().catch(() => {});
}

/** Looks for a new worker as the service names VERSION, unless this page
 *  runs that build or has looked for it already. */
export function named(version) {
  if (!version || version === running || version === asked) return;
  asked = version;
  check();
}

/** Applies the update ready: the page reloads once the new worker is in
 *  control. False when no update is ready. */
export function apply() {
  if (stale) {
    location.reload();
    return true;
  }
  const worker = registration?.waiting;
  if (!worker) return false;
  applying = true;
  worker.postMessage(APPLY);
  return true;
}
