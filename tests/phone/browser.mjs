// A headless Chromium-family browser for the phone app's tests, driven over
// the DevTools protocol on the pipes `--remote-debugging-pipe` gives (the
// browser's fd 3 and 4), so the browser opens no port another process could
// drive.
//
//   node browser.mjs BROWSER PROFILE [FLAG...]
//
// starts BROWSER headless on the profile directory PROFILE, opens one tab and
// relays commands to it. Each stdin line is {"id", "method", "params"}; the
// answer is one stdout line, {"id", "result"} or {"id", "error"}. The method
// "raised" answers, and clears, the exceptions and console errors the page
// has raised; "traced" answers, and clears, the Tracing domain's events, a
// trace's data and its end. Closing stdin stops the browser and every process it started,
// which run in their own process group.

import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

const [browserPath, profile, ...flags] = process.argv.slice(2);

const browser = spawn(browserPath, [
  "--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-pipe", "--no-first-run",
  "--no-default-browser-check", "--hide-scrollbars", "--force-color-profile=srgb", ...flags,
  "about:blank",
], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"], detached: true });

const exited = new Promise((resolve) => browser.once("exit", resolve));
browser.on("error", (error) => {
  process.stderr.write(`browser: ${error.message}\n`);
  process.exit(1);
});

const [, , , toBrowser, fromBrowser] = browser.stdio;
const waiting = new Map();
let lastId = 0;
let pending = Buffer.alloc(0);
let session = null;
const raised = [];
const traced = [];

function onEvent(message) {
  if (message.sessionId !== session) return;
  if (message.method?.startsWith("Tracing.")) traced.push(message);
  if (message.method === "Runtime.exceptionThrown") {
    const details = message.params.exceptionDetails;
    raised.push(`exception: ${details.exception?.description ?? details.text}`);
  } else if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") {
    raised.push(`console: ${message.params.args.map((a) => a.value ?? a.description).join(" ")}`);
  }
}

fromBrowser.on("data", (chunk) => {
  pending = Buffer.concat([pending, chunk]);
  let at;
  while ((at = pending.indexOf(0)) >= 0) {
    const message = JSON.parse(pending.subarray(0, at).toString("utf8"));
    pending = pending.subarray(at + 1);
    if (message.id !== undefined) waiting.get(message.id)?.(message);
    else onEvent(message);
  }
});
fromBrowser.on("close", () => {
  for (const answer of waiting.values()) answer({ error: { message: "the browser closed its pipe" } });
  waiting.clear();
});
toBrowser.on("error", () => {});

function call(method, params = {}, sessionId = session) {
  return new Promise((resolve, reject) => {
    const id = ++lastId;
    waiting.set(id, (message) => {
      waiting.delete(id);
      if (message.error) reject(new Error(`${method}: ${message.error.message}`));
      else resolve(message.result);
    });
    toBrowser.write(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }) + "\0");
  });
}

async function stop() {
  try {
    process.kill(-browser.pid, "SIGTERM");
  } catch {
    // The group is gone already.
  }
  const timer = setTimeout(() => {
    try { process.kill(-browser.pid, "SIGKILL"); } catch { /* gone */ }
  }, 3000);
  await exited;
  clearTimeout(timer);
  process.exit(0);
}

const { targetId } = await call("Target.createTarget", { url: "about:blank" }, null);
({ sessionId: session } = await call("Target.attachToTarget", { targetId, flatten: true }, null));
await call("Page.enable");
await call("Runtime.enable");
process.stdout.write(JSON.stringify({ ready: true }) + "\n");

const lines = createInterface({ input: process.stdin });
lines.on("line", async (line) => {
  const { id, method, params } = JSON.parse(line);
  let answer;
  if (method === "raised") {
    answer = { id, result: raised.splice(0) };
  } else if (method === "traced") {
    answer = { id, result: traced.splice(0) };
  } else {
    try {
      answer = { id, result: await call(method, params) };
    } catch (error) {
      answer = { id, error: error.message };
    }
  }
  process.stdout.write(JSON.stringify(answer) + "\n");
});
lines.on("close", stop);
