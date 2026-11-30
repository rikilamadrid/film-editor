#!/usr/bin/env python3
"""Multi-clip composition layouts for edit_build stacks (film-editor skill). Standard library.

Helpers that return edit_build items, so compositions are chosen for a story reason and built consistently:

  diptych(a, b, length)           two complementary moments side by side; the second enters a beat later
  triptych([a, b, c], length)     three panels revealed left to right (three views of one event)
  sequence(clip, length, peak)    anticipation -> action -> reaction from ONE clip: three windows around an
                                  event peak (laughter/cheer onset from action_events.py), revealed per beat
  quad([a, b, c, d], length)      four panels, one per beat (e.g. four seasons)
  offset(clip, length, side)      a vertical frame off-centre on a ground, leaving negative space for type
  bands([a, b, ...], length)      full-width strips stacked vertically (vertical films: 2 x 960, 3 x 640 ...)
  tiles([a, b, c, d], length)     a 2 x 2 grid of 9:16 tiles (vertical films)

A clip argument is an id or (id, in_point). Panel sizes are fractions of the frame height (fit_h); a 9:16 source at
fit_h f is f*H tall and f*H*9/16 wide. check() verifies that panels stay inside the frame and do not overlap,
given each source's display aspect (h/w). Pair compositions with frame_track.py: a band whose subject leaves the
strip is "recompose", and frame_track --search proposes a better window in the same clip.

Usage (validation of an intent's stacks):
  layouts.py check INTENT.json [--aspect A=1.7778 ...]   # aspects default from ffprobe of the intent's media paths
"""
import json, subprocess, sys

PORTRAIT = 16 / 9          # display aspect h/w of a 9:16 source


def _clip(c):
    return (c[0], c[1]) if isinstance(c, (tuple, list)) else (c, None)


def _sub(c, track, **kw):
    cid, at = _clip(c)
    d = {'clip': cid, 'track': track, **kw}
    if at is not None:
        d['at'] = round(at, 3)
    return d


def diptych(a, b, length, beat=0.5, fit_h=0.86, x=(0.34, 0.66), voice=0, note=''):
    return {'len': length, 'note': note, 'stack': [
        _sub(c, 2 + i, fit_h=fit_h, x=x[i], y=0.5, delay=0.0 if i == 0 else beat,
             audio='sync' if i == voice else 'mute') for i, c in enumerate((a, b))]}


def triptych(clips, length, beat=0.5, fit_h=0.82, voice=0, note=''):
    return {'len': length, 'note': note, 'stack': [
        _sub(c, 2 + i, fit_h=fit_h, x=(0.22, 0.5, 0.78)[i], y=0.5, delay=round(i * beat, 3),
             audio='sync' if i == voice else 'mute') for i, c in enumerate(clips)]}


def sequence(clip, length, peak, duration, beat=0.5, spacing=1.6, lead=3.0, note=''):
    """Three windows of one clip around an event peak: before (anticipation), at (action), after (reaction).
    The middle panel carries the sound. Windows are clamped inside the clip."""
    ats = [max(0.25, min(duration - length - 0.4, peak - lead + k * spacing)) for k in range(3)]
    return triptych([(clip, a) for a in ats], length, beat=beat, voice=1, note=note or 'anticipation · action · reaction')


def quad(clips, length, beat=0.5, fit_h=0.74, y=0.47, note=''):
    return {'len': length, 'note': note, 'stack': [
        _sub(c, 2 + i, fit_h=fit_h, x=0.125 + 0.25 * i, y=y, delay=round(i * beat, 3), audio='mute')
        for i, c in enumerate(clips)]}


def offset(clip, length, side='right', scale=0.9, **kw):
    cid, at = _clip(clip)
    d = {'clip': cid, 'len': length, 'frame': 'paper', 'paper_scale': scale, 'x': 0.62 if side == 'right' else 0.38, **kw}
    if at is not None:
        d['at'] = at
    return d


def bands(clips, length, H=1920, beat=0.25, voice=None, note=''):
    n = len(clips); h = H // n
    return {'len': length, 'note': note, 'stack': [
        _sub(c, 2 + i, y=h * i + h // 2, band_h=h, delay=round(i * beat, 3), audio='sync' if i == voice else 'mute')
        for i, c in enumerate(clips)]}


def tiles(clips, length, beat=0.25, note=''):
    pos = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]
    return {'len': length, 'note': note, 'stack': [
        _sub(c, 2 + i, fit_h=0.5, x=x, y=y, delay=round(i * beat, 3), audio='mute') for i, (c, (x, y)) in enumerate(zip(clips, pos))]}


def _id(s):
    return s.get('clip', s.get('path'))          # edit_build accepts a media id or a direct path per panel


def rects(stack, W, H, aspects):
    """Screen rectangles (x0, y0, x1, y1) of a stack's panels; aspects: clip -> display h/w."""
    out = []
    for s in stack:
        a = aspects.get(_id(s), PORTRAIT)
        if 'fit_h' in s:
            h = s['fit_h'] * H; w = h / a
            cx, cy = s['x'] * W, (s['y'] * H if s['y'] <= 1 else s['y'])
        else:                                   # band: full width, cropped to band_h
            w = W; h = min(s.get('band_h', 608), W * a)
            cx, cy = W / 2, (s['y'] * H if s['y'] <= 1 else s['y'])
        out.append((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    return out


def check(stack, W, H, aspects, tol=1.0):
    """Problems with a composition: panels outside the frame, overlapping panels, more than one audible panel."""
    probs = []
    R = rects(stack, W, H, aspects)
    for s, (x0, y0, x1, y1) in zip(stack, R):
        if x0 < -tol or y0 < -tol or x1 > W + tol or y1 > H + tol:
            probs.append(f"{_id(s)}: panel leaves the frame ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})")
    for i in range(len(R)):
        for j in range(i + 1, len(R)):
            a, b = R[i], R[j]
            if min(a[2], b[2]) - max(a[0], b[0]) > tol and min(a[3], b[3]) - max(a[1], b[1]) > tol:
                probs.append(f"{_id(stack[i])} / {_id(stack[j])}: panels overlap")
    if sum(1 for s in stack if s.get('audio') == 'sync') > 1:
        probs.append('more than one audible panel')
    return probs


def _aspect(path):
    j = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                   'stream=width,height:stream_side_data=rotation:stream_tags=rotate', '-of', 'json', path],
                                  capture_output=True, text=True).stdout or '{}')
    st = (j.get('streams') or [{}])[0]
    w, h = st.get('width', 9), st.get('height', 16)
    rot = int((st.get('tags') or {}).get('rotate', 0) or 0)
    for sd in st.get('side_data_list', []) or []:
        rot = int(sd.get('rotation', rot))
    return (w / h) if abs(rot) in (90, 270) else (h / w)


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help'):
        print(__doc__); sys.exit(0)
    if len(sys.argv) < 3 or sys.argv[1] != 'check':
        print(__doc__); sys.exit(2)
    intent = json.load(open(sys.argv[2])); W, H = intent['size']
    aspects = {}
    for i, a in enumerate(sys.argv):
        if a == '--aspect':
            k, v = sys.argv[i + 1].split('='); aspects[k] = float(v)
    media = intent.get('media', {})
    n = bad = 0
    for ch in intent['chapters']:
        for it in ch['items']:
            if 'stack' not in it:
                continue
            for s in it['stack']:
                cid = _id(s)
                if cid not in aspects and (cid in media or 'path' in s):
                    aspects[cid] = _aspect(media.get(cid, s.get('path')))
            n += 1
            for p in check(it['stack'], W, H, aspects):
                bad += 1; print(f"{ch.get('name', '?')}: {p}")
    print(f'{n} compositions checked, {bad} problems')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
