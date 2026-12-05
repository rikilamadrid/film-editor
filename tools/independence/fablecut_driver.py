#!/usr/bin/env python3
"""Helpers for driving a local FableCut (127.0.0.1 only) during Benchmark 001. stdlib + node (for CDP).

  fablecut_driver.py measure  --edit E.json --chrome CHROME -o metrics.json   text widths for the paper plates
  fablecut_driver.py ui       --url URL --chrome CHROME --out DIR [--save-marker]   load the editor in headless Chrome over CDP,
                                                       report project state, screenshot, optionally save through the editor
  fablecut_driver.py compare  GENERATED.json SAVED.json                       semantic compare (every generated key must survive)
  fablecut_driver.py api      METHOD PATH [--body FILE] [--base URL]          one REST call (counted in --log)
  fablecut_driver.py export   --base URL [--range in-out] [--name N] [--delivery JSON]   headless export job, polls to the end

Every REST and CDP call is appended to the call log (default $FC_CALLLOG or ./fablecut_calls.jsonl) so the run can be counted.
"""
import argparse, json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error

LOG = os.environ.get("FC_CALLLOG", "fablecut_calls.jsonl")


def log(kind, **kw):
    with open(LOG, "a") as f: f.write(json.dumps({"t": round(time.time(), 2), "kind": kind, **kw}) + "\n")


def rest(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            txt = r.read(); st = r.status
    except urllib.error.HTTPError as e:
        txt = e.read(); st = e.code
    log("rest", method=method, url=url.split("127.0.0.1:")[-1], status=st)
    try: return st, json.loads(txt)
    except Exception: return st, txt


CDP_JS = r"""
import { spawn } from "node:child_process"; import fs from "node:fs";
const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const port = job.port || 9333; let calls = 0;
const ch = spawn(job.chrome, ["--headless=new", `--user-data-dir=${job.profile}`, `--remote-debugging-port=${port}`,
  "--remote-debugging-address=127.0.0.1", "--no-first-run", "--window-size=1600,900", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let tabs; for (let i = 0; i < 60; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); break; } catch { await sleep(200); } }
const page = tabs.find(t => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map();
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } };
const send = (method, params = {}) => { calls++; return new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); }); };
const ev = async (expr) => { const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true }); return r.result?.result?.value ?? r.result; };
const out = { ok: true };
try {
  await send("Page.enable");
  if (job.mode === "measure") {
    out.widths = await ev(`(() => { const c = document.createElement("canvas").getContext("2d"); const r = {};
      for (const q of ${JSON.stringify(job.items)}) { c.font = q.font; c.letterSpacing = q.ls + "px";
        r[q.key] = { w: Math.max(...q.lines.map(l => c.measureText(l).width)), ok: document.fonts.check(q.font) }; } return r; })()`);
  } else {
    await send("Page.navigate", { url: job.url });
    await sleep(job.wait || 7000);
    await send("Emulation.setDeviceMetricsOverride", { width: 1600, height: 900, deviceScaleFactor: 1, mobile: false });
    out.state = await ev(`JSON.stringify({clips: project.clips.length, rev: project.revision, connected: state.connected, name: project.name,
      tracks: project.tracks.map(t => t.id), w: project.width, h: project.height,
      fontsOk: Object.fromEntries([...new Set(project.clips.filter(c => c.kind==="text").map(c => c.props.font))].map(f => [f, document.fonts.check("bold 40px \\"" + f + "\\"")]))})`);
    const shot = async (name) => { const s = await send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`${job.out}/${name}`, Buffer.from(s.result.data, "base64")); };
    await shot("ui_loaded.png");
    if (job.seek != null) { await ev(`(state.time = ${job.seek}, state.dirtyTimeline = true, 1)`); await sleep(1500); await shot("ui_seek.png"); }
    if (job.save) {
      await ev(`(project.markers = project.markers || [], project.markers.push({t: 44.5, label: "ui-edit"}), scheduleSave(), 1)`);
      await sleep(3000);
      out.after = await ev(`JSON.stringify({rev: project.revision, saveFailed: runtime.saveFailed, markers: project.markers.length})`);
      await shot("ui_edited.png");
    }
  }
} catch (e) { out.ok = false; out.error = String(e); }
out.cdpCalls = calls;
await send("Browser.close").catch(() => {}); ws.close(); await sleep(300); ch.kill();
console.log(JSON.stringify(out));
"""


def cdp(job):
    with tempfile.TemporaryDirectory() as d:
        jf, sf = os.path.join(d, "job.json"), os.path.join(d, "cdp.mjs")
        open(jf, "w").write(json.dumps(job)); open(sf, "w").write(CDP_JS)
        r = subprocess.run(["node", sf, jf], capture_output=True, text=True, timeout=300)
    if r.returncode: sys.exit(r.stderr)
    res = json.loads(r.stdout.strip().splitlines()[-1])
    log("cdp", mode=job["mode"], calls=res.get("cdpCalls"))
    return res


def cmd_measure(a):
    edit = json.load(open(a.edit))
    items, keys = [], {}
    sets = {"h16x9": edit["titles"], "v9x16": edit["variants"]["v9x16"]["titles"]}
    for var, titles in sets.items():
        for t in titles:
            txt = t["text"]
            if t.get("counter"): txt = f"{t['counter']['to']}{t['counter']['suffix']}"
            font = f"{'italic ' if t.get('font_style') == 'italic' else ''}{700 if t.get('font_weight') == 'bold' else 400} {t.get('size', 96)}px \"{t.get('font', 'Inter')}\""
            lines = txt.split("\n")
            ls = t.get("letter_spacing", 0)
            k = f"{var}|{t['id']}"
            items.append({"key": k, "font": font, "ls": ls, "lines": lines})
    r = cdp({"mode": "measure", "chrome": a.chrome, "profile": a.profile, "items": items})
    out = {"h16x9": {}, "v9x16": {}, "_font_check": {}}
    for k, v in r["widths"].items():
        var, i = k.split("|")
        out[var][i] = round(v["w"], 1)
        if not v["ok"]: out["_font_check"][k] = "font not available to document.fonts.check"
    json.dump(out, open(a.out, "w"), indent=1)
    print("measured", len(r["widths"]), "text items; font warnings:", out["_font_check"] or "none")


def subset(x, y, p, bad):
    """every key in x must exist in y with an equal value (y may have extras: editor defaults)"""
    if isinstance(x, dict):
        if not isinstance(y, dict): bad.append((p, x, y)); return
        for k in x:
            if k not in y: bad.append((p + "." + k, x[k], "<missing>"))
            else: subset(x[k], y[k], p + "." + k, bad)
    elif isinstance(x, list):
        if not isinstance(y, list) or len(x) != len(y): bad.append((p, f"list[{len(x)}]", f"{type(y).__name__}[{len(y) if isinstance(y, list) else '?'}]")); return
        for i, (u, v) in enumerate(zip(x, y)): subset(u, v, f"{p}[{i}]", bad)
    elif isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
        if abs(x - y) > 1e-3: bad.append((p, x, y))
    elif x != y: bad.append((p, x, y))


def cmd_compare(a):
    g, s = json.load(open(a.generated)), json.load(open(a.saved))
    cg, cs = {c["id"]: c for c in g["clips"]}, {c["id"]: c for c in s["clips"]}
    bad = []
    for i, c in cg.items():
        if i not in cs: bad.append((i, "clip", "<missing>")); continue
        subset(c, cs[i], i, bad)
    for k in ("width", "height", "fps", "name", "background", "delivery", "master"):
        if k in g: subset(g[k], s.get(k), k, bad)
    subset({m["id"]: {"src": m["src"]} for m in g["media"]}, {m["id"]: m for m in s["media"]}, "media", bad)
    subset(g["markers"], s.get("markers", [])[:len(g["markers"])] if a.allow_extra_markers else s.get("markers"), "markers", bad)
    extra = sorted(set(cs) - set(cg))
    print(json.dumps({"generated_clips": len(cg), "saved_clips": len(cs), "ids_equal": set(cg) == set(cs), "extra_ids": extra,
                      "revision": [g.get("revision"), s.get("revision")], "tracks_saved": [t["id"] for t in s.get("tracks", [])],
                      "semantic_diffs": len(bad)}))
    for b in bad[:40]: print("  DIFF", *b)
    sys.exit(1 if bad else 0)


def cmd_api(a):
    body = json.load(open(a.body)) if a.body else None
    st, r = rest(a.method, a.base + a.path, body)
    print(st, json.dumps(r)[:2000] if not isinstance(r, str) else r[:2000])


def cmd_export(a):
    body = {"where": "headless"}
    if a.range: body["range"] = a.range
    if a.name: body["name"] = a.name
    if a.delivery: body["delivery"] = json.loads(a.delivery)
    if a.profile: body["profile"] = a.profile
    st, r = rest("POST", a.base + "/api/export/request", body)
    if st != 200: sys.exit(f"export request {st}: {r}")
    jid = r["id"]; t0 = time.time()
    while True:
        time.sleep(2)
        st, j = rest("GET", f"{a.base}/api/export/job?id={jid}")
        if j.get("status") in ("done", "failed", "cancelled"): break
        if time.time() - t0 > 1500: sys.exit("export timeout")
    print(json.dumps({"job": jid, "wall_s": round(time.time() - t0, 1), **{k: j.get(k) for k in ("status", "src", "error", "result", "report")}}, indent=1)[:3000])


def main():
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("measure"); m.add_argument("--edit", required=True); m.add_argument("--chrome", required=True)
    m.add_argument("--profile", default=os.path.join(tempfile.gettempdir(), "fc-measure-prof")); m.add_argument("-o", "--out", required=True); m.set_defaults(f=cmd_measure)
    u = sp.add_parser("ui"); u.add_argument("--url", required=True); u.add_argument("--chrome", required=True); u.add_argument("--out", required=True)
    u.add_argument("--profile", default=os.path.join(tempfile.gettempdir(), "fc-ui-prof")); u.add_argument("--save-marker", action="store_true"); u.add_argument("--seek", type=float)
    u.set_defaults(f=lambda a: print(json.dumps(cdp({"mode": "ui", "chrome": a.chrome, "profile": a.profile, "url": a.url, "out": a.out, "save": a.save_marker, "seek": a.seek}))))
    c = sp.add_parser("compare"); c.add_argument("generated"); c.add_argument("saved"); c.add_argument("--allow-extra-markers", action="store_true"); c.set_defaults(f=cmd_compare)
    r = sp.add_parser("api"); r.add_argument("method"); r.add_argument("path"); r.add_argument("--body"); r.add_argument("--base", default="http://127.0.0.1:7788"); r.set_defaults(f=cmd_api)
    e = sp.add_parser("export"); e.add_argument("--base", default="http://127.0.0.1:7788"); e.add_argument("--range"); e.add_argument("--name"); e.add_argument("--delivery"); e.add_argument("--profile"); e.set_defaults(f=cmd_export)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
