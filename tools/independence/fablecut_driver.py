#!/usr/bin/env python3
"""Helpers for driving a local FableCut (127.0.0.1 only) during Benchmark 001. stdlib + node (for CDP).

  fablecut_driver.py measure  --edit E.json --chrome CHROME -o metrics.json   text widths for the paper plates
  fablecut_driver.py ui       --url URL --chrome CHROME --out DIR [--save-marker]   load the editor in headless Chrome over CDP,
                                                       report project state, screenshot, optionally save through the editor
  fablecut_driver.py compare  GENERATED.json SAVED.json                       semantic compare (every generated key must survive)
  fablecut_driver.py api      METHOD PATH [--body FILE] [--base URL]          one REST call (counted in --log)
  fablecut_driver.py export   --base URL [--range in-out] [--name N] [--delivery JSON]   headless export job, polls to the end
  fablecut_driver.py roundtrip PROJECT.json --app DIR --out NEW_DIR [--title ID TEXT]  isolated save and reopen

Every REST and CDP call is appended to the call log (default $FC_CALLLOG or ./fablecut_calls.jsonl) so the run can be counted.
"""
import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager, suppress
from pathlib import Path

LOG = os.environ.get("FC_CALLLOG", "fablecut_calls.jsonl")


def log(kind, *, log_path=None, **kw):
    with open(log_path or LOG, "a") as f: f.write(json.dumps({"t": round(time.time(), 2), "kind": kind, **kw}) + "\n")


def rest(method, url, body=None, headers=None, *, timeout=600, log_path=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read(); st = r.status
    except urllib.error.HTTPError as e:
        txt = e.read(); st = e.code
    log("rest", log_path=log_path, method=method, url=url.split("127.0.0.1:")[-1], status=st)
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
    with open(a.generated) as generated, open(a.saved) as saved:
        g, s = json.load(generated), json.load(saved)
    bad = compare_projects(g, s, allow_extra_markers=a.allow_extra_markers)
    cg = {c["id"] for c in g.get("clips", [])}
    cs = {c["id"] for c in s.get("clips", [])}
    print(json.dumps({"generated_clips": len(cg), "saved_clips": len(cs), "ids_equal": cg == cs,
                      "extra_ids": sorted(cs - cg), "revision": [g.get("revision"), s.get("revision")],
                      "tracks_saved": [t["id"] for t in s.get("tracks", [])], "semantic_diffs": len(bad)}))
    for mismatch in bad[:40]:
        print("  DIFF", *mismatch)
    return 1 if bad else 0


def compare_projects(expected, actual, *, allow_extra_markers=False):
    """Compare persisted FableCut objects while allowing extra editor fields."""
    bad = []
    for field in ("media", "tracks", "clips"):
        want = expected.get(field, [])
        have = actual.get(field, [])
        want_by_id = {entry["id"]: entry for entry in want}
        have_by_id = {entry["id"]: entry for entry in have}
        if len(want_by_id) != len(want) or len(have_by_id) != len(have):
            bad.append((field, "unique IDs", "duplicate ID"))
        subset(sorted(want_by_id), sorted(have_by_id), f"{field}.ids", bad)
        # FableCut sorts track arrays on load. The native track IDs encode stack order.
        for key in sorted(want_by_id.keys() & have_by_id.keys()):
            subset(want_by_id[key], have_by_id[key], f"{field}.{key}", bad)
    for field in ("width", "height", "fps", "name", "background", "delivery", "master"):
        if field in expected:
            subset(expected[field], actual.get(field), field, bad)
    markers = expected.get("markers", [])
    saved = actual.get("markers", [])
    if allow_extra_markers:
        saved = saved[:len(markers)]
    subset(markers, saved, "markers", bad)
    return bad


def cmd_api(a):
    body = json.load(open(a.body)) if a.body else None
    st, r = rest(a.method, a.base + a.path, body)
    print(st, json.dumps(r)[:2000] if not isinstance(r, str) else r[:2000])


class ExportError(RuntimeError):
    pass


def export_job(base, options, *, timeout=1500):
    """Request once, then poll a bounded interval for the exact job."""
    deadline = time.monotonic() + timeout
    status, job = rest("POST", base + "/api/export/request", options, timeout=min(timeout, 60))
    if status != 200 or not isinstance(job, dict) or not job.get("id"):
        raise ExportError(f"export request failed ({status}): {job}")
    job_id = job["id"]
    endpoint = base + "/api/export/job?" + urllib.parse.urlencode({"id": job_id})
    while True:
        if job.get("status") == "done":
            if not (job.get("src") or job.get("result")):
                raise ExportError(f"export {job_id} finished without an output")
            return job
        if job.get("status") in ("failed", "cancelled"):
            raise ExportError(f"export {job_id} {job['status']}: {job.get('error') or 'no error reported'}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ExportError(f"export {job_id} timed out; inspect this job before retrying")
        time.sleep(min(2, remaining))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            continue
        status, job = rest("GET", endpoint, timeout=min(remaining, 60))
        if status != 200 or not isinstance(job, dict) or job.get("id") != job_id:
            raise ExportError(f"could not read back export {job_id} ({status})")


class ProjectError(RuntimeError):
    pass


@contextmanager
def local_server(app, data, log_path, timeout=15):
    """Run the pinned local app against a disposable data folder and own its process group."""
    app, data = Path(app).resolve(), Path(data).resolve()
    if not (app / "server.js").is_file() or data.is_relative_to(app):
        raise ProjectError("set a FableCut app directory and a separate data directory")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "FABLECUT_DATA_DIR": str(data),
           "FABLECUT_ALLOWED_HOSTS": ""}
    with Path(log_path).open("wb") as stream:
        process = subprocess.Popen(["node", str(app / "server.js")], cwd=app, env=env,
                                   stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            ready = f"http://localhost:{port}".encode()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and process.poll() is None:
                # Check this child's startup log instead of trusting an already-listening service.
                if ready in Path(log_path).read_bytes():
                    yield f"http://127.0.0.1:{port}"
                    return
                time.sleep(0.05)
            raise ProjectError(f"FableCut failed to start (exit {process.poll()}); see {log_path}")
        finally:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def roundtrip(app, out, document, title=None):
    """Save a project to a new folder and verify it after restarting the server."""
    out = Path(out)
    if out.resolve().is_relative_to(Path(app).resolve()):
        raise ProjectError("choose a new output directory outside the FableCut app directory")
    out.mkdir()
    data = out / "editor"
    options = {"timeout": 15, "log_path": out / "calls.jsonl"}
    expected = document
    revision = None
    with local_server(app, data, out / "save.log") as base:
        status, imported = rest("POST", base + "/api/projects",
                                {"action": "import", "project": document, "open": True}, **options)
        if status != 200 or not isinstance(imported, dict) or not imported.get("id"):
            raise ProjectError(f"FableCut import failed ({status}): {imported}")
        project = imported["id"]
        if title:
            status, expected = rest("GET", base + "/api/project", **options)
            if status != 200 or not isinstance(expected, dict) or compare_projects(document, expected):
                raise ProjectError("the imported project differs from the intended project")
            clip = next((clip for clip in expected["clips"] if clip["id"] == title[0] and clip["kind"] == "text"), None)
            if clip is None:
                raise ProjectError(f"{title[0]} is not an editable text clip")
            clip["props"]["text"] = title[1]
            revision = expected["revision"] + 1
            expected["revision"] = revision
            status, saved = rest("PUT", base + "/api/project", expected, {"X-FableCut-Project": project}, **options)
            if status != 200 or not isinstance(saved, dict) or saved.get("revision") != revision:
                raise ProjectError(f"FableCut title save failed ({status}): {saved}")
    with local_server(app, data, out / "reopen.log") as base:
        status, reopened = rest("POST", base + "/api/projects",
                                {"action": "open", "id": project}, **options)
        if status != 200 or not isinstance(reopened, dict) or reopened.get("id") != project:
            raise ProjectError(f"FableCut reopen failed ({status}): {reopened}")
        status, actual = rest("GET", base + "/api/project", **options)
        if status != 200 or not isinstance(actual, dict) or (revision is not None and actual.get("revision") != revision):
            raise ProjectError(f"FableCut readback failed ({status})")
    (out / "reopened.json").write_text(json.dumps(actual, indent=2) + "\n")
    mismatches = compare_projects(expected, actual)
    if mismatches:
        raise ProjectError(f"FableCut reopened project drift: {mismatches[:5]}")
    return {"project": project, "clips": len(actual.get("clips", [])), "revision": actual.get("revision")}


def cmd_roundtrip(a):
    try:
        result = roundtrip(a.app, a.out, json.loads(Path(a.project).read_text()), a.title)
    except (OSError, ValueError, ProjectError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps(result))


def cmd_export(a):
    body = {"where": "headless"}
    if a.range: body["range"] = a.range
    if a.name: body["name"] = a.name
    if a.delivery: body["delivery"] = json.loads(a.delivery)
    if a.profile: body["profile"] = a.profile
    started = time.monotonic()
    try:
        job = export_job(a.base, body)
    except (ExportError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps({"job": job["id"], "wall_s": round(time.monotonic() - started, 1),
                      **{key: job.get(key) for key in ("status", "src", "error", "result", "report")}}, indent=1))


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
    rt = sp.add_parser("roundtrip")
    rt.add_argument("project")
    rt.add_argument("--app", required=True)
    rt.add_argument("--out", required=True)
    rt.add_argument("--title", nargs=2, metavar=("ID", "TEXT"))
    rt.set_defaults(f=cmd_roundtrip)
    a = ap.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
