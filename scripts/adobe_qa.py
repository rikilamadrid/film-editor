#!/usr/bin/env python3
"""Frame-content QA for rendered designed recipes: measures what is on screen, never approves taste.

Decodes a few frames of the rendered transparent MOV at reduced size (ffmpeg, raw RGBA) and checks the
claimed behaviour: a mask reveal that widens then closes, depth layers that move by different amounts,
words that arrive one after another. Results are measurements; a person still judges the result.
"""
import argparse
import json
import subprocess
from pathlib import Path

import adobe_ae
from adobe_common import AdobeError, atomic_json

SCALE_W = 320


def frames(movie, config, indices):
    w = SCALE_W
    h = round(config['height'] * w / config['width'])
    select = '+'.join('eq(n\\,%d)' % i for i in sorted(set(indices)))
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(movie), '-vf', "select='%s',scale=%d:%d" % (select, w, h),
           '-vsync', '0', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-']
    data = subprocess.run(cmd, capture_output=True, timeout=120, check=True).stdout
    size = w * h * 4
    ordered = sorted(set(indices))
    if len(data) != size * len(ordered):
        raise AdobeError('Could not decode the requested frames')
    return w, h, {i: data[k * size:(k + 1) * size] for k, i in enumerate(ordered)}


def alpha_extent(frame, w, h, y0, y1, threshold=96, colour=None, tol=48):
    """Left and right visible extent in rows y0..y1; with a colour, only pixels near it count (ignores a plate)."""
    left, right = None, None
    for y in range(max(0, y0), min(h, y1)):
        row = frame[y * w * 4:(y + 1) * w * 4]
        for x in range(w):
            o = x * 4
            if row[o + 3] > threshold and (colour is None or all(abs(row[o + k] - colour[k]) <= tol for k in range(3))):
                left = x if left is None else min(left, x)
                right = x if right is None else max(right, x)
    return None if left is None else (left, right)


def lower_third(movie, config):
    layout = adobe_ae.craft.layout(config)
    fps = config['fps']
    scale = SCALE_W / config['width']
    band = (int((layout['title_base'] - layout['title_size'] * 1.05) * scale), int((layout['title_base'] + layout['title_size'] * .3) * scale))
    t = layout['t']
    marks = [t['title_in'][0], t['title_in'][0] + (t['title_in'][1] - t['title_in'][0]) * .55, t['title_in'][1] + .05, t['exit'][0] - .1,
             t['exit'][0] + (t['exit'][1] - t['exit'][0]) * .4, t['exit'][1] - .02]
    idx = [round(m * fps) for m in marks]
    w, h, fr = frames(movie, config, idx)
    ink = tuple(round(v * 255) for v in config['foreground'])  # count text pixels only, never the plate
    extents = [alpha_extent(fr[i], w, h, band[0], band[1], 24, ink, 90) for i in idx]
    widths = [0 if e is None else e[1] - e[0] for e in extents]
    lefts = [None if e is None else e[0] for e in extents]
    ok = (widths[1] > widths[0] + 2 and widths[2] >= widths[1] and widths[3] >= widths[2] - 2
          and lefts[4] is not None and lefts[3] is not None and lefts[4] > lefts[3] + 2)
    return {'check': 'mask reveal opens left-to-right and closes left-to-right', 'frames': idx,
            'title_band_width_px_at_320': widths, 'left_edge_px_at_320': lefts, 'passed': bool(ok)}


def top_profile(frame, w, h, colour, tol=14):
    profile = []
    for x in range(w):
        top = h
        for y in range(h):
            o = (y * w + x) * 4
            if frame[o + 3] > 200 and all(abs(frame[o + k] - colour[k]) <= tol for k in range(3)):
                top = y
                break
        profile.append(top)
    return profile


def best_shift(a, b, limit=24):
    """Horizontal shift of a ridge: the move of its highest point (well conditioned, unlike correlation of smooth curves)."""
    def peak(profile):
        lo, hi = int(len(profile) * .15), int(len(profile) * .85)
        window = profile[lo:hi]
        return lo + window.index(min(window))
    return peak(b) - peak(a)


def centroid_x(frame, w, h, colour, tol=10, region=None, edge=None):
    xs = []
    x0, x1, y0, y1 = region or (0, w, 0, h)
    for y in range(y0, y1):
        for x in range(x0, x1):
            o = (y * w + x) * 4
            if frame[o + 3] > 200 and all(abs(frame[o + k] - colour[k]) <= tol for k in range(3)):
                xs.append(x)
    if not xs:
        return None
    return max(xs) if edge == 'right' else sum(xs) / len(xs)


def parallax(movie, config):
    last = round(config['duration'] * config['fps']) - 2
    w, h, fr = frames(movie, config, [1, last])
    a, b = fr[1], fr[last]
    layers = {}
    for name, colour in (('far ridge', (0x5C, 0x7F, 0x7C)), ('mid ridge', (0x2F, 0x54, 0x56)), ('near ridge', (0x16, 0x28, 0x2A))):
        layers[name] = best_shift(top_profile(a, w, h, colour), top_profile(b, w, h, colour))
    sun_region = (int(w * .6), w, 0, int(h * .5))  # right side only: the title uses the same paper colour
    sun0, sun1 = centroid_x(a, w, h, (0xF1, 0xEC, 0xE1), 10, sun_region), centroid_x(b, w, h, (0xF1, 0xEC, 0xE1), 10, sun_region)
    layers['sun'] = None if sun0 is None or sun1 is None else round(sun1 - sun0, 1)
    bar = (0, int(w * .45), int(h * .3), int(h * .41))  # the bracket's top arm; the title starts lower
    accent = tuple(round(v * 255) for v in config['accent'])  # the bracket takes the film's accent colour
    fg0 = centroid_x(a, w, h, accent, 16, bar, 'right')
    fg1 = centroid_x(b, w, h, accent, 16, bar, 'right')
    layers['foreground bracket'] = None if fg0 is None or fg1 is None else round(fg1 - fg0, 1)
    values = [layers['far ridge'], layers['mid ridge'], layers['near ridge']]
    fg = layers['foreground bracket']
    # Ridge peaks mix truck and dolly (dolly expands from the centre), so they are informational.
    # Depth is judged by the extremes: the foreground bracket must move clearly more than the sun.
    sun = layers['sun']
    ok = fg is not None and sun is not None and abs(fg) >= 3 * max(abs(sun), 1) and abs(fg) >= 10
    return {'check': 'nearer layers move farther than distant layers', 'frames': [1, last],
            'horizontal_shift_px_at_320': layers, 'ridge_values_informational': True, 'passed': bool(ok)}


def type_stagger(movie, config):
    layout = adobe_ae.craft.layout(config)
    fps, scale = config['fps'], SCALE_W / config['width']
    t = layout['t']
    start, end = t['lead_in'][0], t['lead_in'][1] + .15
    idx = [round((start + (end - start) * k / 9) * fps) for k in range(10)]
    w, h, fr = frames(movie, config, idx)
    y0, y1 = int((layout['lead_base'] - layout['lead_size'] * 1.0) * scale), int((layout['lead_base'] + layout['lead_size'] * .3) * scale)
    ink = tuple(round(v * 255) for v in config['foreground'])
    extents = [alpha_extent(fr[i], w, h, y0, y1, 128, ink, 70) for i in idx]
    seen = [e for e in extents if e]
    rights = [e[1] for e in seen]
    lefts = [e[0] for e in seen]
    steps = sum(1 for p, q in zip(rights, rights[1:]) if q > p + 3)
    words = len(config['title'].split()) - 1
    ok = (len(seen) >= 3 and steps >= min(2, max(1, words - 1)) and max(lefts) - min(lefts) <= 4
          and rights[-1] > rights[0] * 1.5)
    return {'check': 'lead words arrive one after another: right edge advances in steps, left edge fixed', 'frames': idx,
            'right_edge_px_at_320': [None if e is None else e[1] for e in extents],
            'left_edge_px_at_320': [None if e is None else e[0] for e in extents], 'steps': steps, 'passed': bool(ok)}


CHECKS = {'lower_third_reveal': lower_third, 'parallax_depth': parallax, 'type_stagger': type_stagger}


def run(package):
    out = Path(package).resolve()
    request = json.loads((out / 'request.json').read_text())
    config = adobe_ae.validate(request['recipe'], request['content'], request['style'])
    if config['recipe'] not in CHECKS:
        raise AdobeError('No frame-content check for this recipe')
    render = json.loads((out / 'render-evidence.json').read_text())
    movie = out / 'composition.mov'
    if render.get('state') != 'rendered-and-decoded' or movie.is_symlink() or not movie.is_file():
        raise AdobeError('Render evidence missing; render natively first')
    import hashlib
    actual = hashlib.sha256(movie.read_bytes()).hexdigest()
    if actual != render.get('output_sha256'):
        raise AdobeError('The movie differs from the rendered and decoded one; render again')
    previous = out / 'content-qa.json'
    if previous.is_symlink() or (previous.exists() and json.loads(previous.read_text()).get('output_sha256') != actual):
        raise AdobeError('content-qa.json belongs to a different render; use a fresh package')
    result = CHECKS[config['recipe']](movie, config)
    result.update({'schema': 1, 'recipe': config['recipe'], 'output_sha256': render['output_sha256'],
                   'scope': 'measurements of decoded frames at 320 px wide; creative judgement is separate'})
    atomic_json(out / 'content-qa.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', required=True)
    args = parser.parse_args()
    try:
        result = run(args.package)
    except (AdobeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(2, str(exc) + '\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
