#!/usr/bin/env python3
"""NATIVE integration test for app_lifecycle.py: drives the real Premiere Pro. Never part of default discovery
(no test_ prefix, own folder). Run deliberately, with nothing personal open in Premiere:

    SPLICE87_NATIVE=1 python3 tests/native/native_app_lifecycle.py [--sandbox ~/Movies/_prmcp-sandbox/lifecycle-native]

Uses only disposable projects in the sandbox. Steps: (1) Premiere closed (else refuse); (2) ensure → launch,
auto-connect without a panel, create the project from the Home screen; (3) identity; (4) import + sequence + save;
(5) a second production is refused while this project is open; (6) quit from a non-owner is refused; (7) owner quit.
"""
import argparse, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
S = ROOT / "scripts"


def run(*args, **kw):
    r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, **kw)
    return r.returncode, r.stdout + r.stderr


def main():
    if os.environ.get("SPLICE87_NATIVE") != "1" or os.environ.get("SPLICE87_APP_BOUNDARY") == "fake":
        sys.exit("refused: set SPLICE87_NATIVE=1 (and no SPLICE87_APP_BOUNDARY=fake) to drive the real Premiere")
    ap = argparse.ArgumentParser(); ap.add_argument("--sandbox", default=str(Path.home() / "Movies/_prmcp-sandbox/lifecycle-native"))
    ap.add_argument("--media", default=str(Path.home() / "Movies/_prmcp-sandbox/media/land_A_30.mp4"))
    a = ap.parse_args()
    sb, other = Path(a.sandbox) / f"run-{time.strftime('%Y%m%d-%H%M%S')}", Path(a.sandbox) / "other"
    for d in (sb, other):
        d.mkdir(parents=True, exist_ok=True); (d / "CLAUDE.md").touch()
        (d / ".film-editor").mkdir(exist_ok=True); (d / ".film-editor" / "DISPOSABLE").touch()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import native_guard
    native_guard.require(sb)           # opt-in, disposable marker and exclusive ownership, before anything is launched
    results = []
    def check(name, ok, detail=""):
        results.append((name, ok)); print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
        if not ok:
            sys.exit(1)
    rc, out = run(S / "app_lifecycle.py", "discover")
    check("1 Premiere closed", '"running": false' in out.split('"after-effects"')[0], "close Premiere first")
    t0 = time.time()
    rc, out = run(S / "app_lifecycle.py", "ensure", "--project", sb, "--expect-project", "Native.prproj", "--wait", "240")
    check("2 launch + auto-connect + create from Home", rc == 0 and '"created"' in out, f"{time.time()-t0:.0f} s; {out.strip()[:160]}")
    rc, out = run(S / "premiere_client.py", "call", "get_project_info", "--project", sb)
    check("3 identity", str(sb / "Native.prproj") in out)
    rc, out = run(S / "premiere_client.py", "call", "import_media", json.dumps({"filePaths": [a.media]}), "--project", sb)
    node = json.loads(out.split("== import_media", 1)[1])["imported"][0]["nodeId"] if rc == 0 else None
    rc, out = run(S / "premiere_client.py", "call", "create_sequence_from_clips", json.dumps({"name": "native v01", "nodeIds": [node]}),
                  "get_timeline_clips", "save_project", "--project", sb)
    check("4 import + sequence + save", rc == 0 and "native v01" in out and (sb / "Native.prproj").stat().st_size > 4000)
    rc, out = run(S / "app_lifecycle.py", "ensure", "--project", other, "--expect-project", "Other.prproj", "--wait", "60")
    check("5 other production refused while a project is open", rc == 2 and not (other / "Other.prproj").exists())
    rc, out = run(S / "app_lifecycle.py", "quit", "--project", other)
    check("6 quit from a non-owner refused", rc == 2 and "refusing to quit" in out)
    rc, out = run(S / "app_lifecycle.py", "quit", "--project", sb)
    check("7 owner quit (save + quit_app)", rc == 0 and '"quit"' in out, out.strip()[:160])
    print(f"native lifecycle: {sum(ok for _, ok in results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
