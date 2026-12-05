#!/usr/bin/env python3
"""Wave 04 measurement wrapper (stdlib only). One job at a time.

  measure_job.py --label L --out DIR -- CMD [ARGS...]

Gate: waits until `memory_pressure` free >= 50 % and no render process (melt, ffmpeg, node server.js) runs.
Records free %, swap used, free disk before; wraps CMD in `/usr/bin/time -l`; samples the RSS sum of CMD's whole process tree
(descendants, so server + headless Chrome for FableCut) every 0.5 s with `ps`; records peak RSS, swap delta, wall.
Writes DIR/L.measure.json and DIR/L.time.txt. Exit code = CMD's exit code.
"""
import argparse, json, os, re, shutil, subprocess, sys, time


def sh(c): return subprocess.run(c, shell=True, capture_output=True, text=True).stdout


def free_pct():
    m = re.search(r"free percentage:\s*(\d+)%", sh("memory_pressure"))
    return int(m.group(1)) if m else -1


def swap_mb():
    m = re.search(r"used = ([\d.]+)M", sh("sysctl -n vm.swapusage"))
    return float(m.group(1)) if m else -1


def render_procs():
    out = sh("ps -axo pid,command")
    return [l.strip()[:120] for l in out.splitlines()
            if re.search(r"(/melt\b|\bmelt |ffmpeg|node server\.js)", l) and "measure_job" not in l and "grep" not in l]


def tree_rss(root):
    rows = [l.split(None, 2) for l in sh("ps -axo pid=,ppid=,rss=").splitlines() if l.strip()]
    kids = {}
    rss = {}
    for p, pp, r in (r[:3] for r in rows if len(r) >= 3):
        kids.setdefault(int(pp), []).append(int(p)); rss[int(p)] = int(r)
    seen, st = set(), [root]
    while st:
        p = st.pop()
        if p in seen: continue
        seen.add(p); st += kids.get(p, [])
    return sum(rss.get(p, 0) for p in seen) / 1024.0, len(seen)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--label", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--disk", default="/Volumes/WORKPRINT87"); ap.add_argument("--min-free", type=int, default=50)
    ap.add_argument("cmd", nargs=argparse.REMAINDER); a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    t0 = time.time()
    while True:
        f, rp = free_pct(), render_procs()
        if f >= a.min_free and not rp: break
        if time.time() - t0 > 900: sys.exit(f"gate timeout free={f} procs={rp}")
        time.sleep(5)
    pre = {"free_pct": f, "swap_used_mb": swap_mb(), "disk_free_gb": round(shutil.disk_usage(a.disk).free / 1e9, 1)}
    tf = os.path.join(a.out, a.label + ".time.txt")
    t1 = time.time()
    p = subprocess.Popen(["/usr/bin/time", "-l", "-o", tf] + cmd)
    peak, nproc, n = 0.0, 0, 0
    while p.poll() is None:
        r, c = tree_rss(p.pid); n += 1
        if r > peak: peak, nproc = r, c
        time.sleep(0.5)
    wall = time.time() - t1
    post = {"swap_used_mb": swap_mb(), "free_pct": free_pct()}
    tt = open(tf).read()
    mm = re.search(r"(\d+)\s+maximum resident", tt); fp = re.search(r"(\d+)\s+peak memory footprint", tt)
    res = {"label": a.label, "cmd": cmd, "exit": p.returncode, "wall_s": round(wall, 2), "pre": pre, "post": post,
           "swap_delta_mb": round(post["swap_used_mb"] - pre["swap_used_mb"], 2),
           "tree_peak_rss_mb": round(peak, 1), "tree_procs_at_peak": nproc, "samples": n,
           "time_l_max_rss_mb": round(int(mm.group(1)) / 1e6, 1) if mm else None,
           "time_l_footprint_mb": round(int(fp.group(1)) / 1e6, 1) if fp else None}
    json.dump(res, open(os.path.join(a.out, a.label + ".measure.json"), "w"), indent=1)
    print(json.dumps(res)); sys.exit(p.returncode)


if __name__ == "__main__": main()
