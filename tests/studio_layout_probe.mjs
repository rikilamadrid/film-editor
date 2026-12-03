// Renders the Studio at phone widths through the Chrome DevTools Protocol (real device emulation) and prints, per width,
// the document scroll width and any element that overflows the viewport outside a scrolling container.
// Usage: node tests/studio_layout_probe.mjs file:///…/index.html  (CHROME env var: the Chrome binary)
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const url = process.argv[2];
const prof = mkdtempSync(join(tmpdir(), "studio-probe-"));
const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn(process.env.CHROME, ["--headless=new", "--disable-gpu", "--no-first-run", `--remote-debugging-port=${port}`,
  `--user-data-dir=${prof}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets;
// Chrome can take a while to expose its page target on a busy runner: wait for a page target, not just for the port.
let page;
for (let i = 0; i < 300 && !page; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); page = targets.find((t) => t.type === "page"); } catch { /* not up yet */ }
  if (!page) await sleep(200);
}
if (!page) { console.error("Chrome did not expose a page target within 60 s"); chrome.kill(); process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending[d.id]) { pending[d.id](d); delete pending[d.id]; } };
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })); });
const probe = `(() => { const W = document.documentElement.clientWidth, out = [];
  document.querySelectorAll("body *").forEach((e) => { const b = e.getBoundingClientRect(); if (!b.width) return;
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if (o !== "visible") return; }
    if (b.right > W + 0.5) out.push(e.tagName + "." + (e.className || "") + " " + Math.round(b.right)); });
  return JSON.stringify({ W, scrollWidth: document.documentElement.scrollWidth, offenders: out.slice(0, 20) }); })()`;
const res = {};
for (const w of [360, 390]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: 800, deviceScaleFactor: 1, mobile: true });
  await send("Page.navigate", { url });
  await sleep(2000);
  res[w] = JSON.parse((await send("Runtime.evaluate", { expression: probe })).result.result.value);
}
console.log(JSON.stringify(res));
ws.close(); chrome.kill(); await sleep(300);
try { rmSync(prof, { recursive: true, force: true }); } catch {}
