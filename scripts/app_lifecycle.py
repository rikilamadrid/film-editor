#!/usr/bin/env python3
"""Adobe application lifecycle for SPLICE 87: discover, launch, wait for real readiness, connect the Premiere
Connector, create or open the production's own project, verify identity, and quit only what this session owns.

Standard library only. Reuses premiere_client.py (connector, deny list) and session.py (leases). It never sends
keystrokes, never signals an Adobe process and never closes, switches or quits a project it cannot prove is its
own: an unknown state is refused and escalated (regression: 2026-12-02, a quit sent while an unrelated personal
project was open). See references/app-lifecycle.md.

  app_lifecycle.py discover                       installed Adobe apps, versions, executables, running state
  app_lifecycle.py status   --project ROOT        Premiere running? connector? open projects? agent installed?
  app_lifecycle.py ensure   --project ROOT --expect-project "Film.prproj" [--no-create] [--wait 180]
  app_lifecycle.py agent    status | install --zxp PATH      the connector's auto-start agent (Premiere closed)
  app_lifecycle.py quit     --project ROOT        quit Premiere only when every open project is this session's own

Exit codes: 0 ok · 2 refused (unrelated or unknown state, lease) · 3 connector not configured · 4 timeout ·
5 connector/agent failure (escalate) · 6 identity mismatch after open/create.
"""
import argparse, json, os, plistlib, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import premiere_client as pc  # noqa: E402

APPS = {"premiere": "Adobe Premiere Pro", "after-effects": "Adobe After Effects",
        "photoshop": "Adobe Photoshop", "media-encoder": "Adobe Media Encoder"}
APPLICATIONS = Path(os.environ.get("SPLICE87_APPLICATIONS", "/Applications"))
CEP_EXT = Path.home() / "Library/Application Support/Adobe/CEP/extensions/com.premiereconnector"
AGENT_ID = "com.premiereconnector.agent"
OWN_LOG = "app-lifecycle.json"          # projects this production created or opened, in <root>/.film-editor/


def fake_boundary():
    """True in unit tests (SPLICE87_APP_BOUNDARY=fake, set by the test kit) or when the configured connector is a fake
    server: nothing may launch, quit or drive a real application. Native tests live in tests/native/ (SPLICE87_NATIVE=1)."""
    if os.environ.get("SPLICE87_APP_BOUNDARY") == "fake":
        return True
    server = os.environ.get("FILM_EDITOR_CONNECTOR_SERVER", "")
    return Path(server).name.startswith("fake")


class Refused(Exception):
    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------- discovery and process state

def discover(apps_dir=APPLICATIONS):
    """{key: {name, version, bundle, executable}} for the newest install of each Adobe app."""
    found = {}
    for key, prefix in APPS.items():
        best = None
        for d in sorted(apps_dir.glob(f"{prefix}*")):
            for app in [d] if d.suffix == ".app" else d.glob(f"{prefix}*.app"):
                if "Render Engine" in app.stem or "Uninstall" in app.stem:
                    continue
                info = app / "Contents" / "Info.plist"
                if not info.is_file():
                    continue
                try:
                    pl = plistlib.loads(info.read_bytes())
                except Exception:
                    continue
                exe = app / "Contents" / "MacOS" / pl.get("CFBundleExecutable", app.stem)
                rec = {"name": app.stem, "app": str(app), "version": pl.get("CFBundleShortVersionString", "?"),
                       "bundle": pl.get("CFBundleIdentifier", ""), "executable": str(exe)}
                if best is None or _ver(rec["version"]) > _ver(best["version"]):
                    best = rec
        if best:
            found[key] = best
    return found


def _ver(v):
    out = []
    for part in str(v).split("."):
        try:
            out.append(int("".join(ch for ch in part if ch.isdigit()) or 0))
        except ValueError:
            out.append(0)
    return out


def running(rec):
    r = subprocess.run(["pgrep", "-f", rec["executable"]], capture_output=True, text=True)
    return [int(p) for p in r.stdout.split()]


def launch(rec, document=None):
    """Launch through LaunchServices (the supported route). A .prproj document opens straight into it."""
    if fake_boundary():
        raise Refused("test boundary: refusing to launch a real application", 2)
    cmd = ["open", "-a", rec["app"]] + ([str(document)] if document else [])
    subprocess.run(cmd, check=True, capture_output=True)


def wait_until(pred, timeout, first=0.5, cap=5.0):
    """Poll pred() with backoff until truthy or timeout; returns the last value. No fixed sleeps elsewhere."""
    deadline, delay, val = time.monotonic() + timeout, first, None
    while True:
        val = pred()
        if val or time.monotonic() >= deadline:
            return val
        time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
        delay = min(cap, delay * 1.6)


# ---------------------------------------------------------------- connector and agent

def agent_installed(ext=CEP_EXT):
    m = ext / "CSXS" / "manifest.xml"
    return m.is_file() and AGENT_ID in m.read_text(errors="replace")


class Connector:
    """Thin wrapper over premiere_client for lifecycle calls (tests replace it with a fake)."""

    def __init__(self, project=None, timeout=60.0):
        self.project, self.timeout = project, timeout

    def state(self, wait=0.0):
        """(connected, info) — info is get_project_info's dict when connected."""
        with pc.open_client(self.project, timeout=self.timeout) as c:
            connected, text = c.status(wait=wait)
            if not connected:
                return False, None
            try:                              # get_status carries the project block; null at the Home screen
                proj = json.loads(text).get("project")
            except (ValueError, AttributeError):
                proj = None
            return True, proj if isinstance(proj, dict) else {"openProjects": []}

    def call(self, tool, **args):
        with pc.open_client(self.project, timeout=self.timeout) as c:
            connected, text = c.status(wait=45.0)   # each server is new: let the agent's reconnect loop find it
            if not connected:
                raise Refused(f"connector not connected for {tool}: {text.strip()[:160]}", 5)
            return c.call_json(tool, **args)


def open_paths(info):
    projs = (info or {}).get("openProjects") or []
    return [os.path.realpath(p.get("path", "")) for p in projs if p.get("path")]


# ---------------------------------------------------------------- leases (session.py owns them)

def lease_gate(state_fn=None):
    """Refuse when another live harness holds the machine's Premiere lease. free/stale/mine pass (startup claims)."""
    if state_fn is None:
        import session
        state_fn = lambda: session.lease_state(session.PREMIERE_LEASE, session.environment(None))
    state, lease = state_fn()
    if state == "held":
        h = (lease or {}).get("holder", {})
        raise Refused(f"another harness holds Premiere (pid {h.get('pid')}, {h.get('harness', '?')}): "
                      "wait for its release in the coordination log; never take it over")
    return state


# ---------------------------------------------------------------- ownership

def own_file(root):
    return Path(root) / ".film-editor" / OWN_LOG


def own_projects(root):
    try:
        return set(json.loads(own_file(root).read_text()).get("own", []))
    except (OSError, ValueError):
        return set()


def record_own(root, path):
    f = own_file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    own = own_projects(root) | {os.path.realpath(path)}
    f.write_text(json.dumps({"own": sorted(own)}, indent=1))


def resolve_project(root, expect):
    """The production's .prproj named `expect`: an existing one under ROOT (3 levels), else ROOT/expect."""
    root = Path(root)
    for depth in ("", "*/", "*/*/"):
        hits = [p for p in root.glob(depth + expect) if "Auto-Save" not in str(p) and "backups" not in str(p)]
        if hits:
            return hits[0]
    return root / expect


# ---------------------------------------------------------------- the operations

def ensure_project(root, expect, conn, rec, create=True, wait=180.0, is_running=None, do_launch=None):
    """Bring Premiere up with the production's own project active, never disturbing anything else.

    Rules: launch if needed (opening the project document directly when it exists); wait for the connector by
    polling (no fixed delays); when the expected project is already active, nothing else happens; when NO project
    is open (Home screen), open it, or create it inside ROOT when missing; when ANY other project is open, refuse
    (an unrelated project and its unsaved changes are never closed, switched or saved). Identity is re-read after
    every open/create."""
    is_running = is_running or (lambda: bool(running(rec)))
    do_launch = do_launch or (lambda doc: launch(rec, doc))
    target = resolve_project(root, expect)
    real = os.path.realpath(target)
    if not is_running():
        do_launch(target if target.exists() else None)
        if not wait_until(is_running, 60):
            raise Refused("Premiere did not start (licence or first-run dialog?): ask the director", 4)
    st = conn.state(wait=wait)            # one server held open while the agent's reconnect loop finds it
    if not st[0]:
        hint = ("the connector's auto-start agent is not installed: run `app_lifecycle.py agent status`"
                if not agent_installed() else "a modal dialog, licence prompt or crash report is likely open in Premiere")
        raise Refused(f"connector not connected after {wait:.0f} s: {hint}", 5)
    _, info = st
    opened = open_paths(info)
    active = os.path.realpath((info or {}).get("path", "")) if (info or {}).get("path") else None
    if active == real:
        return {"action": "already-active", "project": real}
    others = [p for p in opened if p != real]
    if others:
        raise Refused("another project is open in Premiere (" + ", ".join(Path(p).name for p in others) +
                      "): it is never closed, switched or saved by an agent. Ask the director to close it.")
    if real in opened:
        raise Refused("the production project is open but not active: make it active in Premiere (no switch tool)")
    if target.exists():
        conn.call("open_project", path=str(target))
        action = "opened"
    else:
        if not create:
            raise Refused(f"{target} does not exist and --no-create was given")
        if not str(real).startswith(os.path.realpath(root) + os.sep):
            raise Refused("refusing to create a project outside the production root")
        target.parent.mkdir(parents=True, exist_ok=True)
        conn.call("new_project", path=str(target))
        action = "created"
    st = wait_until(lambda: (lambda s: s if s[0] and os.path.realpath((s[1] or {}).get("path", "") or "x") == real else None)(conn.state(wait=10.0)), 60)
    if not st:
        raise Refused(f"after {action}, the active project is not {target.name}: stop before any mutation", 6)
    record_own(root, real)
    return {"action": action, "project": real}


def quit_premiere(root, conn, rec, is_running=None, send_quit=None):
    """Quit only when Premiere is provably holding nothing but this production's own projects. Without a working
    connector the open documents are unknown, so the quit is refused (never inferred). No keystrokes, no signals."""
    is_running = is_running or (lambda: bool(running(rec)))
    send_quit = send_quit or (lambda: subprocess.run(
        ["osascript", "-e", "with timeout of 20 seconds", "-e", f'tell application "{rec["name"]}" to quit',
         "-e", "end timeout"], capture_output=True, text=True).returncode == 0)
    if not is_running():
        return {"action": "not-running"}
    try:
        connected, info = conn.state(wait=3.0)
    except pc.ClientError as e:
        raise Refused(f"open documents unknown (connector error: {e}); refusing to quit")
    if not connected:
        raise Refused("open documents unknown (connector not connected); refusing to quit — ask the director")
    mine = own_projects(root)
    foreign = [p for p in open_paths(info) if p not in mine]
    if foreign:
        raise Refused("refusing to quit: unrelated project(s) open: " + ", ".join(Path(p).name for p in foreign))
    if open_paths(info):
        conn.call("save_project")
    try:                                      # supported route: ExtendScript app.quit() behind an allow-list
        conn.call("quit_app", allowedPaths=sorted(mine))
    except Exception:                         # older connector (no quit_app) or the expected drop as Premiere exits
        pass
    if wait_until(lambda: not is_running(), 45):
        return {"action": "quit"}
    if not send_quit() or not wait_until(lambda: not is_running(), 30):
        raise Refused("Premiere did not quit through its supported quit request; ask the director (no force)", 4)
    return {"action": "quit"}


def agent_install(zxp, kit=Path.home() / "Developer/prmcp-install", ext=CEP_EXT, is_running=None):
    """Install a signed connector bundle that contains the auto-start agent. Premiere must be closed. The current
    install is kept as a dated backup; the signature is verified with the install kit's ZXPSignCmd (offline)."""
    rec = discover().get("premiere")
    is_running = is_running or (lambda: bool(rec and running(rec)))
    if is_running():
        raise Refused("Premiere is running: the extension can only be replaced while it is closed")
    sign = next(iter(sorted((kit / "zxpsign").glob("ZXPSignCmd-*"))), None)
    sandbox = kit / "zxpsign" / "no-network.sb"
    if not sign:
        raise Refused(f"no ZXPSignCmd in {kit}/zxpsign: cannot verify the bundle", 5)
    tmp = Path(tempfile.mkdtemp(prefix="pc-agent-"))
    subprocess.run(["unzip", "-q", str(zxp), "-d", str(tmp)], check=True)
    if not agent_installed(tmp):
        raise Refused("this bundle has no auto-start agent", 5)
    verify = (["sandbox-exec", "-f", str(sandbox)] if sandbox.is_file() else []) + [str(sign), "-verify", str(tmp)]
    if subprocess.run(verify, capture_output=True).returncode:
        raise Refused("bundle signature does not verify", 5)
    if ext.exists():
        backup = kit / "backups" / f"extension-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copytree(ext, backup, symlinks=True)
        shutil.rmtree(ext)
    shutil.copytree(tmp, ext, symlinks=True)
    shutil.rmtree(tmp)
    return {"action": "installed", "extension": str(ext), "agent": agent_installed(ext)}


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover")
    s = sub.add_parser("status"); s.add_argument("--project", required=True)
    e = sub.add_parser("ensure"); e.add_argument("--project", required=True); e.add_argument("--expect-project", required=True)
    e.add_argument("--no-create", action="store_true"); e.add_argument("--wait", type=float, default=180.0)
    g = sub.add_parser("agent"); g.add_argument("action", choices=["status", "install"]); g.add_argument("--zxp")
    q = sub.add_parser("quit"); q.add_argument("--project", required=True)
    a = ap.parse_args(argv)
    apps = discover()
    try:
        if a.cmd == "discover":
            out = {k: dict(v, running=bool(running(v))) for k, v in apps.items()}
        elif a.cmd == "agent":
            out = agent_install(Path(a.zxp)) if a.action == "install" else {"agent_installed": agent_installed()}
        else:
            rec = apps.get("premiere")
            if not rec:
                raise Refused("Premiere Pro is not installed", 5)
            conn = Connector(a.project)
            if a.cmd in ("ensure", "quit"):
                lease_gate()
            if a.cmd == "status":
                up = bool(running(rec))
                connected, info = conn.state(wait=15.0) if up else (False, None)
                out = {"premiere": rec["version"], "running": up, "connected": connected, "agent": agent_installed(),
                       "active": (info or {}).get("path"), "open": open_paths(info)}
            elif a.cmd == "ensure":
                out = ensure_project(a.project, a.expect_project, conn, rec, create=not a.no_create, wait=a.wait)
            else:
                out = quit_premiere(a.project, conn, rec)
    except Refused as r:
        print(json.dumps({"refused": str(r)}))
        return r.code
    except pc.ClientError as c:
        print(json.dumps({"refused": str(c)}))
        return c.code
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
