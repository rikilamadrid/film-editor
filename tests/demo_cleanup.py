#!/usr/bin/env python3
"""Demo of the cleanup cycle on a synthetic production, in a temporary folder (nothing real is touched: its own
FILM_EDITOR_HOME and storage policy, files parked in a quarantine folder instead of the Trash).

    python3 tests/demo_cleanup.py [--keep]

inventory -> approve-version v04 (plan) -> apply -> verify -> recover one file -> lifecycle Approved ->
final-products archive (local folder, copy-first, verified) -> closeout with the default final-products profile
(plan) -> apply refused without --remove-editable-project -> apply with it -> verify, printing the inventory before
and after.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TMP = None
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
import lifecycle as L  # noqa: E402
import storage as S  # noqa: E402
from test_cleanup import build_production, enrich_delivery  # noqa: E402

CLI = [sys.executable, str(SKILL / "scripts" / "cleanup.py")]


def step(title):
    print(f"\n=== {title} " + "=" * max(0, 74 - len(title)))


def run(*args, show=True, expect=0):
    r = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True)
    if show:
        print(r.stdout.rstrip())
    if r.stderr.strip():
        print(r.stderr.rstrip())
    if r.returncode != expect:
        raise SystemExit(f"unexpected exit {r.returncode} from {' '.join(map(str, args[:1]))}")
    return r.stdout


def main():
    global TMP
    TMP = Path(tempfile.mkdtemp(prefix="cleanup-demo-")).resolve()
    os.environ["FILM_EDITOR_HOME"] = str(TMP / "home")            # never the real one
    os.environ["FILM_EDITOR_STORAGE_POLICY"] = str(TMP / "storage-policy.json")
    keep = "--keep" in sys.argv
    prod, roots, _ = build_production(TMP)
    Path(os.environ["FILM_EDITOR_STORAGE_POLICY"]).write_text(json.dumps({"production_roots": [str(roots)]}))
    quarantine = TMP / "quarantine"
    quarantine.mkdir()
    print(f"synthetic production: {prod}")
    try:
        step("1. Inventory before (read-only)")
        run("space", "--project", prod)

        step("2. Director approves v04: version cleanup plan")
        plan = json.loads(run("approve-version", "--project", prod, "--version", "v04", "--by", "director",
                              "--json", show=False))
        print(Path(plan["summary"]).read_text())

        step("3. Apply (approved), parked in a quarantine folder on the same volume")
        out = json.loads(run("apply", "--project", prod, "--plan", plan["plan_id"], "--confirm", plan["token"],
                             "--quarantine", quarantine, show=False))
        print(f"moved {out['moved']} files ({out['logical_bytes_moved']} bytes) into {out['bucket']}")
        print(f"estimate: {out['estimate']['recoverable_estimate_bytes']} bytes recoverable once emptied; "
              f"measured free-space change now: {out['measured_free_change_bytes']} bytes (nothing is freed until "
              "the quarantine or Trash is emptied)")

        step("4. Verify")
        v = json.loads(run("verify", "--project", prod, "--plan", plan["plan_id"], show=False))
        print(f"ok={v['ok']} deliverables checked={v['deliverables_checked']} projects checked={v['projects_checked']} "
              f"in quarantine={v['logical_bytes_in_trash']} bytes; recovery manifest: {v['recovery_manifest']}")

        step("5. Recover one file")
        r = json.loads(run("recover", "--project", prod, "--plan", plan["plan_id"], "--path", "audio/stem_v03.wav",
                           show=False))
        print(f"recovered: {r['recovered']}  refused: {r['refused']}")

        step("6. Final cut approved (lifecycle; the delivery check is stubbed in this demo)")
        pol = S.load_policy()
        stub = lambda p: {"ok": True, "problems": [], "verified": ["demo stub"], "package": "demo"}  # noqa: E731
        for to in ("editing", "review"):
            L.transition(prod, to, "demo", pol)
        L.transition(prod, "approved", "demo", pol, approved_by="director", deliverables=["TRIP YT fine v04"],
                     delivery=stub)
        enrich_delivery(prod)
        print("lifecycle: Approved, deliverable TRIP YT fine v04 (delivery package: YouTube, Instagram, cover, "
              "thumbnail, credits, licence, one approved extra)")

        step("7. Final-products archive into a local folder (no vault needed)")
        films = TMP / "Films"
        films.mkdir()
        out = json.loads(run("archive-products", "--project", prod, "--to", films, "--apply", show=False))
        print(f"{out['status']}: {out['destination']} ({out['file_count']} files, "
              f"{len(out['duplicates_collapsed'])} duplicate collapsed by checksum)")
        for d, _, names in sorted(os.walk(films)):
            for n in sorted(names):
                print("   ", os.path.relpath(os.path.join(d, n), films))

        step("8. Closeout, default final-products profile: plan")
        plan2 = json.loads(run("closeout", "--project", prod, "--json", show=False))
        print(Path(plan2["summary"]).read_text())

        step("9. Apply without the editability confirmation: refused, nothing moves")
        run("apply", "--project", prod, "--plan", plan2["plan_id"], "--confirm", plan2["token"],
            "--quarantine", quarantine, show=False, expect=2)

        step("10. Apply with --remove-editable-project (the director said: this ends re-editing, go ahead)")
        out = json.loads(run("apply", "--project", prod, "--plan", plan2["plan_id"], "--confirm", plan2["token"],
                             "--quarantine", quarantine, "--remove-editable-project", show=False))
        print(f"moved {out['moved']} files; contributions copied: {out['contributions_copied']} "
              f"(to {Path(os.environ['FILM_EDITOR_HOME']) / 'contributions'})")

        step("11. Verify the closeout")
        v = json.loads(run("verify", "--project", prod, "--plan", plan2["plan_id"], show=False))
        print(f"ok={v['ok']} problems={v['problems']} notes={v['notes']}")

        step("12. Inventory after")
        run("space", "--project", prod)
        step("Plans")
        for p in json.loads(run("list", "--project", prod, show=False)):
            print(f"{p['plan_id']}  {p['operation']:16} {str(p['profile'] or ''):10} {p['state']}  moved {p['moved']}")
    finally:
        if keep:
            print(f"\nkept: {TMP}")
        else:
            shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
