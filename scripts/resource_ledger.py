#!/usr/bin/env python3
"""Per-agent scratch roots, shared space reservations, accounting and lease-aware, reversible sweeps.

Why: several sessions write large temporary files at once (mix simulations, test renders, scratchpads) with no
owner, no budget and no record, so nobody can tell whose files are disposable and one job can exhaust the disk
for all. This module gives every agent a scratch root with an owner marker, makes expensive work reserve its
space in one shared ledger before it starts, and plans cleanup only for roots whose owner is demonstrably gone.

Nothing here deletes. `sweep` plans; `sweep --hold` moves into a holding folder that can be restored.
A file referenced by an editable project (Premiere .prproj, After Effects .aep, Photoshop .psd) is protected.
"""
import argparse
import contextlib
import fcntl
import gzip
import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path

import storage_plan as sp

STALE_AFTER = 6 * 3600  # an owner that has not touched its marker for this long, and whose process is gone


def root():
    base = Path(sp.volumes().get('scratch') or (sp.home() / 'scratch'))
    base.mkdir(parents=True, exist_ok=True)
    return base


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True
    return True


def scratch_for(agent, production):
    """The scratch folder for one agent on one production; writes/refreshes its owner marker."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', agent) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}', production):
        raise ValueError('agent and production must be simple names')
    d = root() / production / agent
    d.mkdir(parents=True, exist_ok=True)
    (d / 'owner.json').write_text(json.dumps({'agent': agent, 'production': production, 'pid': os.getpid(),
                                              'touched': time.time(), 'disposable': True}) + '\n')
    return d


def owner_state(d):
    """('active'|'inactive'|'unowned', reason). Only 'inactive' may be swept."""
    marker = Path(d) / 'owner.json'
    if not marker.is_file() or marker.is_symlink():
        return 'unowned', 'no owner marker'
    try:
        data = json.loads(marker.read_text())
    except ValueError:
        return 'unowned', 'unreadable owner marker'
    if alive(data.get('pid')):
        return 'active', 'owner process %s is running' % data.get('pid')
    if time.time() - float(data.get('touched', 0)) < STALE_AFTER:
        return 'active', 'owner touched its marker within %d h' % (STALE_AFTER // 3600)
    return 'inactive', 'owner process gone and marker stale'


@contextlib.contextmanager
def _ledger():
    path = sp.home() / 'reservations.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + '.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else []
        live = [r for r in data if alive(r['pid']) and time.time() - r['at'] < 24 * 3600]
        box = {'rows': live}
        yield box
        tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        tmp.write_text(json.dumps(box['rows'], indent=2) + '\n')
        os.replace(tmp, path)


def reserve(agent, production, nbytes, volume='/'):
    """Claim space on a volume before an expensive job. Refuses when claims already made would exhaust it."""
    p = Path(volume).resolve()
    while not p.exists():
        p = p.parent
    with _ledger() as led:
        claimed = sum(r['bytes'] for r in led['rows'] if r['volume'] == str(p))
        free = shutil.disk_usage(p).free
        if free - claimed - nbytes < sp.HEADROOM:
            raise ValueError('Not enough room: %.1f GiB free, %.1f GiB already reserved by other jobs, %.1f GiB asked, %d GiB headroom kept'
                             % (free / sp.GiB, claimed / sp.GiB, nbytes / sp.GiB, sp.HEADROOM // sp.GiB))
        token = uuid.uuid4().hex
        led['rows'].append({'token': token, 'agent': agent, 'production': production, 'bytes': int(nbytes),
                            'volume': str(p), 'pid': os.getpid(), 'at': time.time()})
    return token


def release(token):
    with _ledger() as led:
        led['rows'] = [r for r in led['rows'] if r['token'] != token]


def referenced_names(production):
    """Lower-cased basenames mentioned by editable projects in a production (conservative substring evidence)."""
    blob = b''
    for pattern in ('*.prproj', '*.aep', '*.psd', '*.psb', '*.jsx'):
        for p in Path(production).rglob(pattern):
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 512 * sp.MiB:
                continue
            data = p.read_bytes()
            if data[:2] == b'\x1f\x8b':
                with contextlib.suppress(OSError, EOFError):
                    data = gzip.decompress(data)
            blob += data.lower() + b'\0'
    return blob


def protected(path, blob):
    return Path(path).name.lower().encode() in blob


def graphics_retention(production, keep=1):
    """Older versions of the same graphic (name_v01, name_v02 ...) beyond the newest `keep`, minus anything an
    editable project references. A plan: the bytes that could be held, and what protects the rest."""
    prod = Path(production)
    blob = referenced_names(prod)
    families = {}
    for d in (prod / 'graphics').rglob('*'):
        m = re.fullmatch(r'(.+)_v(\d+)', d.name) if d.is_dir() and not d.is_symlink() else None
        if m:
            families.setdefault((d.parent, m.group(1)), []).append((int(m.group(2)), d))
    plan, kept = [], []
    for (_parent, name), versions in sorted(families.items(), key=lambda kv: str(kv[0])):
        for _n, d in sorted(versions, key=lambda v: -v[0])[keep:]:
            movies = [f for f in d.glob('*.mov') if f.is_file() and not f.is_symlink()]
            used = [f.name for f in movies if protected(f, blob)]
            (kept if used else plan).append({'folder': str(d), 'bytes': sum(f.stat().st_size for f in movies),
                                             **({'referenced': used} if used else {})})
    return {'releasable_bytes': sum(x['bytes'] for x in plan), 'folders': len(plan), 'protected': kept, 'plan': plan}


def account():
    """Bytes by production and agent under the scratch root, with ownership state."""
    rows = []
    for prod in sorted(p for p in root().iterdir() if p.is_dir()):
        for agent in sorted(p for p in prod.iterdir() if p.is_dir()):
            state, why = owner_state(agent)
            rows.append({'production': prod.name, 'agent': agent.name, 'bytes': sp.size_of(agent), 'owner': state, 'why': why})
    return rows


def sweep(production_dir=None, hold_to=None):
    """Plan disposable bytes: only inactive-owner scratch roots, minus anything a project references."""
    blob = referenced_names(production_dir) if production_dir else b''
    plan, kept = [], []
    for row in account():
        d = root() / row['production'] / row['agent']
        if row['owner'] != 'inactive':
            kept.append({'root': str(d), 'reason': row['why'] if row['owner'] == 'active' else row['why'] + ' (never touched)'})
            continue
        for f in d.rglob('*'):
            if f.is_file() and not f.is_symlink() and f.name != 'owner.json':
                (kept if protected(f, blob) else plan).append({'path': str(f), 'bytes': f.stat().st_size} if not protected(f, blob)
                                                              else {'path': str(f), 'reason': 'referenced by an editable project'})
    held = sp.hold([x['path'] for x in plan], hold_to) if hold_to and plan else []
    return {'disposable_bytes': sum(x['bytes'] for x in plan), 'files': len(plan), 'kept': kept, 'held': len(held)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('account')
    p = sub.add_parser('graphics'); p.add_argument('production'); p.add_argument('--keep', type=int, default=1)
    p = sub.add_parser('sweep'); p.add_argument('--production-dir'); p.add_argument('--hold-to')
    p = sub.add_parser('reserve'); p.add_argument('--agent', required=True); p.add_argument('--production', required=True)
    p.add_argument('--gib', type=float, required=True); p.add_argument('--volume', default='/')
    p = sub.add_parser('release'); p.add_argument('token')
    a = parser.parse_args()
    try:
        out = {'account': lambda: account(),
               'graphics': lambda: graphics_retention(a.production, a.keep),
               'sweep': lambda: sweep(a.production_dir, a.hold_to),
               'reserve': lambda: {'token': reserve(a.agent, a.production, int(a.gib * sp.GiB), a.volume)},
               'release': lambda: release(a.token) or {'released': a.token}}[a.cmd]()
    except (ValueError, OSError) as exc:
        parser.exit(2, str(exc) + '\n')
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
