#!/usr/bin/env python3
"""A fake premiere-connector MCP server (stdio, newline-delimited JSON-RPC) for tests. No Premiere, no network.

It keeps a small in-memory project (items, one sequence's tracks and clips) and reproduces the connector
behaviours the skill's builders must handle, as observed on Premiere 26.3:
  - overwrite_clip of a video with audio also places its linked audio on the same-index audio track;
  - overwrite_clip of audio from an item with video also places the linked VIDEO on a new top video track;
  - a linked half aimed at a LOCKED track is not blocked: it is redirected to the next unlocked track of its
    kind (a new one if none is free), so locking never replaces removing the unwanted half;
  - mutations answer with two JSON text blocks: the result, then a change report.

Behaviour from the environment:
  FAKE_PANEL      connected (default) | disconnected | late:N (connected from the Nth get_status on)
  FAKE_HANG       a tool name that never answers (simulates a modal dialog in Premiere)
  FAKE_EXPOSE     comma-separated extra tool names to list
  FAKE_LOG        file: every request is appended as one JSON line
  FAKE_CRASH      'init': exit before answering initialize, with a message on stderr
  FAKE_PROJECT    the open project's name (default Sandbox.prproj)
  FAKE_NO_PROJECT 'yes': get_status reports the panel connected but no active project
  FAKE_SHIFT      an item name whose placements land 0.5 s late (to test readback)
  FAKE_PROJECT_PATH  the open project's path (default /tmp/sandbox.prproj)
  FAKE_OTHER_OPEN  a second open project's name
  FAKE_DUPLICATE  an item name that exists twice (in two bins)
  FAKE_NO_ACTIVATE  'yes': set_active_sequence does nothing
  FAKE_TRACK_DB   starting volume of every audio track, dB
  FAKE_SEQUENCE   name of an existing sequence (4 audio tracks) for export/finish tests
  FAKE_STATE      file: the project state is loaded from it and saved to it after every call, so a second server
                  process (a re-run after an interruption) sees what the first one did
  FAKE_OFFLINE    an item name that find_project_items reports offline
  FAKE_HANG_AT    N: the Nth mutating call is applied (and saved), then never answered (a timeout that may have applied)
  FAKE_IMPORT_HANG_AT  N: the Nth import_media imports its files, then answers only after FAKE_HANG_SECS (default 3)
  FAKE_LEASE_FILE / FAKE_LEASE_LOSE_AFTER  N: after the Nth mutating call the fake writes "lost" into that file
                  (native_build --assume-lease FILE reads it as the lease check: a lease lost mid-build)
  FAKE_BASE_DB    export level offset in dB (default 0): export_sequence writes a 4 s 440 Hz tone with ffmpeg at
                  this level plus the mean track volume, so loudness passes can be measured for real
"""
import json
import os
import subprocess
import sys
import threading
import time

DENIED_SERVER_SIDE_HIDDEN = {"execute_extendscript", "elevenlabs_list_voices", "elevenlabs_generate_speech",
                             "elevenlabs_voice_lines"}
TOOLS = ["get_status", "get_project_info", "get_active_sequence", "get_timeline_clips", "get_sequences",
         "create_sequence", "find_project_items", "import_media", "move_project_item", "add_tracks", "rename_track",
         "get_project_item_info", "overwrite_clip", "unlink_clip", "remove_clip", "set_clip_transform",
         "set_keyframe_interpolation", "apply_effect", "set_effect_property", "set_clip_volume", "fade_clip_volume",
         "add_markers", "set_track_locked", "remove_empty_tracks", "save_project", "set_active_sequence",
         "export_sequence", "get_track_volume", "set_track_volume", "create_bin",
         "clone_sequence", "create_checkpoint", "save_project_as", "close_project", "create_proxy", "relink_media", "set_scratch_disks", "set_xmp_metadata"]
TOOLS += [t for t in os.environ.get("FAKE_EXPOSE", "").split(",") if t]

# name -> (has video, has audio, Video Info)
ITEMS = {
    "A001.mov": (True, True, "3840 x 2160 (1.0)"),
    "B002.mov": (True, True, "1920 x 1080 (1.0)"),
    "portrait.jpg": (True, False, "3024 x 4032 (1.0)"),   # ffprobe may report 4032 x 3024 (EXIF orientation)
    "song.wav": (False, True, ""),
    "interview.mov": (True, True, "1920 x 1080 (1.0)"),
}
state = {"status_calls": 0, "next": 0, "items": {n: {"nodeId": f"n{i}", "name": n, "type": "clip"}
                                                 for i, n in enumerate(ITEMS)},
         "sequences": [], "locked": set(), "volumes": {}, "bins": set(), "media": {}, "mutations": 0, "imports": 0}
if os.environ.get("FAKE_SEQUENCE"):
    state["sequences"].append({"id": "seq-1", "name": os.environ["FAKE_SEQUENCE"], "videoTracks": 3, "audioTracks": 4,
                               "clips": []})


def load_state():
    path = os.environ.get("FAKE_STATE")
    if path and os.path.exists(path):
        saved = json.load(open(path))
        saved["locked"] = {tuple(x) for x in saved["locked"]}
        saved["bins"] = set(saved["bins"])
        saved["volumes"] = {int(k): v for k, v in saved["volumes"].items()}
        state.update(saved)
        for n, info in state["media"].items():
            ITEMS[n] = tuple(info)


def save_state():
    path = os.environ.get("FAKE_STATE")
    if path:
        out = dict(state, locked=sorted(state["locked"]), bins=sorted(state["bins"]), media={})
        out["media"] = {n: list(ITEMS[n]) for n in state["media"]}
        json.dump(out, open(path + ".tmp", "w"))
        os.replace(path + ".tmp", path)


load_state()


def hang():
    """Never answer, but leave as soon as the client closes its end (so a test does not wait for a kill)."""
    def watch():
        sys.stdin.read()
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()
    time.sleep(3600)


def log(msg):
    path = os.environ.get("FAKE_LOG")
    if path:
        with open(path, "a") as f:
            f.write(json.dumps(msg) + "\n")


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def reply(rid, result):
    send({"jsonrpc": "2.0", "id": rid, "result": result})


def text(*objs, error=False):
    return {"content": [{"type": "text", "text": json.dumps(o, indent=2)} for o in objs], "isError": error}


def connected():
    panel = os.environ.get("FAKE_PANEL", "connected")
    if panel.startswith("late:"):
        return state["status_calls"] >= int(panel.split(":")[1])
    return panel == "connected"


def new_id():
    state["next"] += 1
    return f"c{state['next']}"


def seq():
    """The active sequence, else the newest."""
    active = next((q for q in state["sequences"] if q["name"] == state.get("active")), None)
    return active or state["sequences"][-1]


def seq_summary(q):
    return {"name": q["name"], "id": q["id"], "width": 1920, "height": 1080, "fps": 30, "duration": 0,
            "videoTracks": q["videoTracks"], "audioTracks": q["audioTracks"]}


def clips():
    return seq()["clips"]


def place(item, kind, track, start, dur):
    shift = 0.5 if item == os.environ.get("FAKE_SHIFT") else 0.0
    clip = {"clipId": new_id(), "trackType": kind, "trackIndex": track, "start": round(start + shift, 4),
            "end": round(start + shift + dur, 4), "name": item}
    clips().append(clip)
    return clip


def unlocked(kind, track):
    """Locked tracks redirect a linked half to the next unlocked track (adding one), as Premiere does."""
    key = "videoTracks" if kind == "video" else "audioTracks"
    while (kind, track) in state["locked"]:
        track += 1
    if track >= seq()[key]:
        seq()[key] = track + 1
    return track


def tool(name, args):
    if name == "get_status":
        state["status_calls"] += 1
        if not connected():
            return text({"connected": False, "port": 8095})
        if os.environ.get("FAKE_NO_PROJECT") == "yes":
            return text({"connected": True, "premiere": "26.3.0", "project": None})
        return text({"connected": True, "premiere": "26.3.0",
                     "project": {"name": os.environ.get("FAKE_PROJECT", "Sandbox.prproj")}})
    if name == "get_project_info":
        pname = os.environ.get("FAKE_PROJECT", "Sandbox.prproj")
        path = os.environ.get("FAKE_PROJECT_PATH", "/tmp/sandbox.prproj")
        open_ = [{"name": pname, "path": path}]
        if os.environ.get("FAKE_OTHER_OPEN"):
            open_.append({"name": os.environ["FAKE_OTHER_OPEN"], "path": "/elsewhere/" + os.environ["FAKE_OTHER_OPEN"]})
        return text({"name": pname, "path": path, "openProjects": open_,
                     "activeSequence": state.get("active")})
    if name == "set_active_sequence":
        if os.environ.get("FAKE_NO_ACTIVATE") != "yes":
            state["active"] = next(s["name"] for s in state["sequences"]
                                   if args["sequence"] in (s.get("id"), s["name"]))
        return text({"active": state.get("active")})
    if name == "get_active_sequence":
        s = next((s for s in state["sequences"] if s["name"] == state.get("active")), None)
        return text({"id": s.get("id"), "name": s["name"]} if s else {"name": None})
    if name == "get_sequences":
        return text([seq_summary(s) for s in state["sequences"]])
    if name == "create_sequence":
        state["sequences"].append({"id": f"seq-{len(state['sequences']) + 1}", "name": args["name"],
                                   "videoTracks": 3, "audioTracks": 4, "clips": []})
        state["items"][args["name"]] = {"nodeId": f"s{len(state['sequences'])}", "name": args["name"], "type": "sequence"}
        return text({"created": args["name"]}, {"changes": ["sequence"]})
    if name == "clone_sequence":
        src = next((q for q in state["sequences"] if args["sequence"] in (q.get("id"), q["name"])), None)
        if src is None or any(q["name"] == args.get("newName") for q in state["sequences"]):
            return text({"error": "no such sequence, or the new name exists"}, error=True)
        copy = dict(src, id=f"seq-{len(state['sequences']) + 1}", name=args["newName"],
                    clips=[dict(c, clipId=new_id()) for c in src["clips"]])
        state["sequences"].append(copy)
        state["items"][args["newName"]] = {"nodeId": f"s{len(state['sequences'])}", "name": args["newName"], "type": "sequence"}
        return text(seq_summary(copy), {"changes": ["sequence"]})
    if name == "find_project_items":
        q, t = args.get("query", ""), args.get("type")
        hits = [dict(v) for v in state["items"].values() if q.lower() in v["name"].lower()
                and (not t or t == "all" or v["type"] == t or (t == "clip" and v["type"] == "file"))]
        for h in hits:
            if h["name"] == os.environ.get("FAKE_OFFLINE"):
                h["offline"] = True
        hits += [dict(h, nodeId=h["nodeId"] + "-copy") for h in hits if h["name"] == os.environ.get("FAKE_DUPLICATE")]
        return text(hits)
    if name == "import_media":
        state["imports"] += 1
        imported = []
        for path in args["filePaths"]:
            n = os.path.basename(path)
            ITEMS.setdefault(n, (True, False, "1920 x 1080 (1.0)"))
            state["media"][n] = ITEMS[n]
            state["items"][n] = {"nodeId": f"n{len(state['items'])}", "name": n, "type": "file", "mediaPath": path,
                                 "bin": args.get("targetBinPath", "")}
            imported.append({"path": path, "name": n, "nodeId": state["items"][n]["nodeId"]})
        if state["imports"] == int(os.environ.get("FAKE_IMPORT_HANG_AT", "0")):
            save_state()
            time.sleep(float(os.environ.get("FAKE_HANG_SECS", "3")))
        return text({"imported": imported}, {"changes": ["import"]})
    if name == "get_project_item_info":
        n = [v["name"] for v in state["items"].values() if v["nodeId"] == args["nodeId"]][0]
        return text({"name": n, "Video Info": ITEMS[n][2]})
    if name == "add_tracks":
        seq()["videoTracks"] += args.get("videoTracks", 0)
        seq()["audioTracks"] += args.get("audioTracks", 0)
        return text({"ok": True}, {"changes": ["tracks"]})
    if name == "overwrite_clip":
        n = [v["name"] for v in state["items"].values() if v["nodeId"] == args["nodeId"]][0]
        has_v, has_a, _ = ITEMS[n]
        dur = args["sourceOut"] - args["sourceIn"]
        kind, track = args["trackType"], args["trackIndex"]
        if (kind, track) in state["locked"]:
            return text({"error": f"{kind} track {track} is locked"}, error=True)
        placed = [place(n, kind, track, args["time"], dur)]
        if kind == "video" and has_a:
            placed.append(place(n, "audio", unlocked("audio", track), args["time"], dur))
        if kind == "audio" and has_v:
            seq()["videoTracks"] += 1                     # linked video lands on a new top track
            placed.append(place(n, "video", unlocked("video", seq()["videoTracks"] - 1), args["time"], dur))
        return text({"placed": [{k: c[k] for k in ("clipId", "trackType", "trackIndex")} for c in placed]},
                    {"changes": [c["clipId"] for c in placed]})
    if name == "set_track_locked":
        key = (args["trackType"], args["trackIndex"])
        (state["locked"].add if args["locked"] else state["locked"].discard)(key)
        return text({"locked": args["locked"]}, {"changes": ["lock"]})
    if name == "create_bin":
        path = "/".join(x for x in (args.get("parentBinPath"), args["name"]) if x)
        if path in state["bins"]:
            return text({"error": f"bin {path} exists"}, error=True)
        state["bins"].add(path)
        state["items"]["bin:" + path] = {"nodeId": f"b{len(state['bins'])}", "name": args["name"], "type": "bin"}
        return text({"created": path}, {"changes": ["bin"]})
    if name == "remove_clip":
        seq()["clips"] = [c for c in clips() if c["clipId"] != args["clipId"]]
        return text({"removed": args["clipId"]}, {"changes": [args["clipId"]]})
    if name == "get_timeline_clips":
        q = seq()
        out = [dict(c, clipIndex=i, sourceIn=0, sourceOut=round(c["end"] - c["start"], 4), duration=round(c["end"] - c["start"], 4))
               for i, c in enumerate(clips())]
        return text({"sequence": q["name"], "duration": max([c["end"] for c in clips()] or [0]), "clips": out})
    if name == "get_track_volume":
        start = float(os.environ.get("FAKE_TRACK_DB", "0"))
        return text({"trackIndex": args["trackIndex"], "volumeDb": state["volumes"].get(args["trackIndex"], start)})
    if name == "set_track_volume":
        state["volumes"][args["trackIndex"]] = args["volumeDb"]
        return text({"trackIndex": args["trackIndex"], "volumeDb": args["volumeDb"]}, {"changes": ["volume"]})
    if name == "export_sequence":
        n = seq()["audioTracks"]
        start = float(os.environ.get("FAKE_TRACK_DB", "0"))
        level = float(os.environ.get("FAKE_BASE_DB", "0")) + sum(state["volumes"].get(i, start) - start
                                                                  for i in range(n)) / n
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-af", f"volume={level}dB", args["outputPath"]], check=True)
        return text({"exported": args["outputPath"], "exists": True}, {"changes": []})
    if name == "set_keyframe_interpolation":
        return text({"interpolation": "bezier" if args.get("interpolation") == "ease" else args.get("interpolation")})
    if name in TOOLS:
        return text({"ok": True, "tool": name}, {"changes": []})
    return text({"error": f"unknown tool {name}"}, error=True)


for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    log(msg)
    method, rid = msg.get("method"), msg.get("id")
    if method == "initialize":
        if os.environ.get("FAKE_CRASH") == "init":
            sys.stderr.write("Error: Cannot find module 'ws'\n")
            sys.exit(1)
        send({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info"}})
        reply(rid, {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                    "serverInfo": {"name": "premiere-connector", "version": "0-fake"}})
    elif method == "tools/list":
        reply(rid, {"tools": [{"name": t, "inputSchema": {"type": "object"}} for t in TOOLS]})
    elif method == "tools/call":
        name = msg["params"]["name"]
        if name == os.environ.get("FAKE_HANG"):
            time.sleep(3600)
        mutating = not name.startswith(("get_", "find_"))
        try:
            answer = tool(name, msg["params"].get("arguments") or {})
        except (KeyError, IndexError, StopIteration) as e:
            answer = text({"error": f"{name}: {e!r}"}, error=True)
        if mutating:
            state["mutations"] += 1
            if state["mutations"] == int(os.environ.get("FAKE_LEASE_LOSE_AFTER", "0")) and os.environ.get("FAKE_LEASE_FILE"):
                with open(os.environ["FAKE_LEASE_FILE"], "w") as f:
                    f.write("lost")
        save_state()
        if mutating and state["mutations"] == int(os.environ.get("FAKE_HANG_AT", "0")):
            hang()                          # applied and saved, never answered: the director sees a timeout
        reply(rid, answer)
    elif rid is not None:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "not found"}})
