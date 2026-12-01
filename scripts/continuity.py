#!/usr/bin/env python3
"""Editorial continuity advisory for concert and event films. Standard library only.

Reads a native-builder plan and what each picture shows, and reports, as advice (never a refusal):

- long stretches with neither the stage (performer) nor the crowd (audience) on screen;
- personal moments (reaction: a selfie, a friend singing along) that run too long, or follow one another without
  returning to the performer or the audience;
- how often the cut follows the personal reaction -> performer -> audience movement that keeps a concert film
  anchored in the show;
- picture time nobody labelled.

  continuity.py PLAN.json [--labels LABELS.json] [--max-gap 20] [--max-reaction 8] [--json] [--strict]

Labels come from the plan's picture items (`content`: reaction | performer | audience) or from LABELS.json:
{"clips": {"<src>": [{"src_in": 0, "src_out": 12.5, "label": "performer"}, ...]}}. Synonyms: band, stage, singer
-> performer; crowd, fans -> audience; selfie, personal, friend -> reaction.

Exit codes: 0 (advice only), 2 with --strict when there are advisories, 1 usage or input error.
"""
import argparse
import json
import sys
from pathlib import Path

SYNONYMS = {"performer": "performer", "band": "performer", "stage": "performer", "singer": "performer",
            "audience": "audience", "crowd": "audience", "fans": "audience",
            "reaction": "reaction", "selfie": "reaction", "personal": "reaction", "friend": "reaction"}
PICTURE_ROLES = (None, "picture", "panel")
ANCHORS = ("performer", "audience")


def label_of(text):
    return SYNONYMS.get(str(text or "").strip().lower())


def timeline(plan, labels=None):
    """[(t0, t1, label or None, src)] of picture time, in sequence order, split where the label changes."""
    clips = (labels or {}).get("clips", {})
    out = []
    for v in plan.get("video") or []:
        if v.get("role") not in PICTURE_ROLES or v.get("kind") in ("mov", "img", "photo") or v.get("song"):
            continue
        t0, t1 = float(v["t0"]), float(v["t1"])
        own = label_of(v.get("content"))
        ranges = clips.get(v.get("src")) or clips.get(Path(str(v.get("src"))).name) or []
        if own or not ranges:
            out.append((t0, t1, own, v.get("src")))
            continue
        s_in = float(v.get("sourceIn") or 0)
        cursor = t0
        for r in sorted(ranges, key=lambda r: r["src_in"]):
            a = max(t0, t0 + float(r["src_in"]) - s_in)
            b = min(t1, t0 + float(r["src_out"]) - s_in)
            if b <= a:
                continue
            if a > cursor:
                out.append((cursor, a, None, v.get("src")))
            out.append((a, b, label_of(r.get("label")), v.get("src")))
            cursor = b
        if cursor < t1:
            out.append((cursor, t1, None, v.get("src")))
    return sorted(out)                 # one entry per shot (or labelled range): two reactions stay two


def advise(plan, labels=None, max_gap=20.0, max_reaction=8.0):
    tl = timeline(plan, labels)
    adv = []
    # 1. stretches with neither performer nor audience
    gap_start = None
    end = max((t1 for _, t1, _, _ in tl), default=0.0)     # the timeline's end closes a trailing stretch
    for t0, t1, lab, _ in tl + [(end, end, "performer", None)]:
        if lab in ANCHORS:
            if gap_start is not None and t0 - gap_start > max_gap:
                adv.append({"kind": "no-anchor", "t0": round(gap_start, 3), "t1": round(t0, 3),
                            "say": f"{t0 - gap_start:.1f} s ({gap_start:.1f}-{t0:.1f}) without the stage or the crowd: "
                                   "cut back to the band or the audience"})
            gap_start = None
        elif gap_start is None:
            gap_start = t0
    # 2. reactions: too long, or back to back
    run_start, prev = None, None
    for t0, t1, lab, src in tl:
        if lab == "reaction":
            if run_start is None:
                run_start = t0
            elif prev and prev[2] == "reaction":
                adv.append({"kind": "reaction-after-reaction", "t0": round(prev[0], 3), "t1": round(t1, 3),
                            "say": f"two personal moments in a row at {t0:.1f} s: put the stage or the crowd between them"})
            if t1 - run_start > max_reaction:
                adv.append({"kind": "long-reaction", "t0": round(run_start, 3), "t1": round(t1, 3),
                            "say": f"personal moment of {t1 - run_start:.1f} s ({run_start:.1f}-{t1:.1f}), over {max_reaction:g} s: "
                                   "return to the performer, then the audience"})
                run_start = t1                       # report each long run once
        else:
            run_start = None
        prev = (t0, t1, lab, src)
    # 3. the movement reaction -> performer -> audience
    labs = [s[2] for s in tl if s[2]]
    after_reaction = [labs[i + 1] for i in range(len(labs) - 1) if labs[i] == "reaction"]
    triads = sum(1 for i in range(len(labs) - 2) if labs[i:i + 3] == ["reaction", "performer", "audience"])
    unlabelled = round(sum(t1 - t0 for t0, t1, lab, _ in tl if lab is None), 3)
    if unlabelled:
        adv.append({"kind": "unlabelled", "seconds": unlabelled,
                    "say": f"{unlabelled:.1f} s of picture is not labelled (performer, audience or reaction): label it to check it"})
    total = sum(t1 - t0 for t0, t1, _, _ in tl)
    share = {k: round(sum(t1 - t0 for t0, t1, lab, _ in tl if lab == k) / total, 3) if total else 0.0
             for k in ("performer", "audience", "reaction")}
    return {"advisories": adv, "share": share, "reactions": len([l for l in labs if l == "reaction"]),
            "reaction_then_anchor": sum(1 for x in after_reaction if x in ANCHORS),
            "reaction_performer_audience": triads, "timeline": [list(s) for s in tl]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan")
    ap.add_argument("--labels")
    ap.add_argument("--max-gap", type=float, default=20.0, help="seconds without performer or audience")
    ap.add_argument("--max-reaction", type=float, default=8.0, help="seconds of continuous personal reaction")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 2 when there is any advisory")
    a = ap.parse_args(argv)
    try:
        plan = json.loads(Path(a.plan).read_text())
        labels = json.loads(Path(a.labels).read_text()) if a.labels else None
    except (OSError, ValueError) as e:
        print(f"continuity: {e}", file=sys.stderr)
        return 1
    r = advise(plan, labels, a.max_gap, a.max_reaction)
    if a.json:
        print(json.dumps(r, indent=1))
    else:
        s = r["share"]
        print(f"on screen   : performer {s['performer']:.0%} · audience {s['audience']:.0%} · reaction {s['reaction']:.0%}")
        print(f"movement    : {r['reaction_then_anchor']} of {r['reactions']} reactions return to the stage or crowd; "
              f"{r['reaction_performer_audience']} full reaction -> performer -> audience movements")
        for x in r["advisories"]:
            print(f"ADVICE: {x['say']}")
        print("continuity  : " + ("no advisories" if not r["advisories"] else f"{len(r['advisories'])} advisories (advice, not rules)"))
    return 2 if a.strict and r["advisories"] else 0


if __name__ == "__main__":
    sys.exit(main())
