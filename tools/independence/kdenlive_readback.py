#!/usr/bin/env python3
"""Read frame-based tracks and effects from a persisted Kdenlive/MLT project."""

import argparse
import json
import xml.etree.ElementTree as ET


def properties(element):
    return {prop.get("name"): prop.text or "" for prop in element.findall("property")}


def describe_effects(element, tag):
    return [{**effect.attrib, "properties": properties(effect)} for effect in element.findall(tag)]


def frame_number(value):
    if value is None or not value.isascii() or not value.isdecimal():
        raise ValueError(f"expected a nonnegative MLT frame number, got {value!r}")
    return int(value)


def read_playlist(playlist, objects):
    at = 0
    result = []
    for row in playlist:
        if row.tag == "blank":
            at += frame_number(row.get("length"))
        elif row.tag == "entry":
            source_in = frame_number(row.get("in"))
            duration = frame_number(row.get("out")) - source_in + 1
            if duration < 1:
                raise ValueError(f"playlist {playlist.get('id')} has a reversed range")
            source_id = row.get("producer")
            source = objects[source_id]
            result.append({
                "producer": source_id,
                "start_frame": at,
                "source_in_frame": source_in,
                "duration_frames": duration,
                "properties": properties(source),
                "entry_properties": properties(row),
                "filters": describe_effects(source, "filter"),
                "entry_filters": describe_effects(row, "filter"),
                "transitions": describe_effects(source, "transition"),
            })
            at += duration
        elif row.tag not in ("property", "filter"):
            raise ValueError(f"unsupported MLT playlist element {row.tag!r}")
    return {"id": playlist.get("id"), "duration_frames": at, "entries": result,
            "filters": describe_effects(playlist, "filter")}


def readback(path):
    """Return saved native track order, source ranges, effects, and mix/composite transitions."""
    project = ET.parse(path).getroot()
    if project.tag != "mlt":
        raise ValueError("the file has no MLT project root")
    objects = {}
    for node in project:
        node_id = node.get("id")
        if node_id:
            if node_id in objects:
                raise ValueError(f"duplicate MLT object {node_id}")
            objects[node_id] = node
    profile = project.find("profile")
    if profile is None:
        raise ValueError("the project has no MLT profile")
    outer = objects[project.get("producer")]
    sequence = outer
    if properties(outer).get("kdenlive:projectTractor") == "1":
        target = outer.find("track")
        if target is None:
            raise ValueError("the Kdenlive project tractor has no active sequence")
        sequence = objects[target.get("producer")]
    if sequence.tag != "tractor":
        raise ValueError("the active MLT sequence is not stored as a tractor")
    tracks = []
    for position, ref in enumerate(sequence.findall("track")):
        node = objects[ref.get("producer")]
        if position == 0 and node.tag == "producer" and properties(node).get("resource") == "black":
            continue
        if node.tag not in ("tractor", "playlist"):
            raise ValueError(f"unsupported MLT track object {node.tag!r}")
        lanes = [node] if node.tag == "playlist" else [objects[r.get("producer")] for r in node.findall("track")]
        if any(lane.tag != "playlist" for lane in lanes):
            raise ValueError(f"track {node.get('id')} contains a non-playlist lane")
        props = properties(node)
        tracks.append({
            "id": node.get("id"),
            "name": props.get("kdenlive:track_name"),
            "kind": "audio" if props.get("kdenlive:audio_track") == "1" else "video",
            "position": position,
            "reference": ref.attrib,
            "filters": describe_effects(node, "filter"),
            "transitions": describe_effects(node, "transition"),
            "lanes": [read_playlist(lane, objects) for lane in lanes],
        })
    return {
        "width": frame_number(profile.get("width")),
        "height": frame_number(profile.get("height")),
        "rate": [frame_number(profile.get("frame_rate_num")), frame_number(profile.get("frame_rate_den"))],
        "duration_frames": frame_number(sequence.get("out")) - frame_number(sequence.get("in", "0")) + 1,
        "tracks": tracks,
        "transitions": describe_effects(sequence, "transition"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(readback(args.project), indent=2))
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        parser.exit(1, f"MLT readback failed: {error}\n")


if __name__ == "__main__":
    main()
