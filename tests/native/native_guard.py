"""Opt-in and exclusivity guard every native (real Adobe application) test must call first. Not a test module.

A native test runs only when ALL of these hold; otherwise it refuses before touching anything:
  * SPLICE87_NATIVE=1 (explicit opt-in) and no SPLICE87_APP_BOUNDARY=fake;
  * the project is a disposable one (marker `.film-editor/DISPOSABLE`), never a real production;
  * this session holds the project lease and the Premiere lease (`session.py check --premiere`, exit 0);
  * no other Claude Code or Codex session is open in the project, and nobody else owns the connector port.
The guard only reads; it launches, quits and writes nothing.
"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))


_UNSET = object()


def problems(project, run=None, others=_UNSET, port=_UNSET):
    """Why this native test may not run, as a list (empty: it may). `run`, `others`, `port` are injectable for tests."""
    out = []
    if os.environ.get("SPLICE87_NATIVE") != "1":
        out.append("SPLICE87_NATIVE=1 is not set: native tests are opt-in")
    if os.environ.get("SPLICE87_APP_BOUNDARY") == "fake":
        out.append("SPLICE87_APP_BOUNDARY=fake is set: that is the unit-test boundary, not a native run")
    if not (Path(project) / ".film-editor" / "DISPOSABLE").is_file():
        out.append(f"{project} has no .film-editor/DISPOSABLE marker: only a disposable project may be driven")
    run = run or (lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "session.py"), *a], capture_output=True, text=True))
    r = run("check", "--project", str(project), "--premiere")
    if r.returncode != 0:
        out.append("this session does not hold both the project and the Premiere lease: " + (r.stdout + r.stderr).strip()[-200:])
    if others is _UNSET or port is _UNSET:
        import session
        env = session.environment(None)
        others = session.other_sessions(project, env) if others is _UNSET else others    # None: cannot be inspected
        port = session.port_owner(env) if port is _UNSET else port
    if others is None:
        out.append("other sessions cannot be inspected from here, so exclusive ownership cannot be shown")
    elif others:
        out.append("another session is open in the project: " + ", ".join(f"pid {o['pid']}" for o in others))
    if port.get("state") in ("other", "unknown"):
        out.append(f"the connector port is owned by another session or cannot be checked ({port.get('state')})")
    return out


def require(project, **kw):
    """Exit with the reasons unless the native test may run (for a script-style native test's main())."""
    found = problems(project, **kw)
    if found:
        sys.exit("native test refused:\n  - " + "\n  - ".join(found))
