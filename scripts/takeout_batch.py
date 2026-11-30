#!/usr/bin/env python3
"""Observe and incrementally import a multipart Takeout export without touching active downloads.

scan/import INBOX --project ROOT --expected-parts N [--source ADDITIONAL_FOLDER]
Two unchanged observations at least 60 seconds apart are required before ZIP inspection.
Completeness means every expected numbered part has been verified and imported, never merely seen.
"""
import argparse
import json
from pathlib import Path
import re
import time
import fcntl
import takeout_import as T

PART = re.compile(r'^(takeout-.+)-(\d{3})\.zip$', re.I)


def observe(project, sources, expected, clock=None):
    root = Path(project).resolve(strict=True)
    state_path = T.safe_output(root, '.film-editor/archive/batch-state.json')
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    stamp = time.time() if clock is None else clock
    found, ignored = [], []
    for folder in sources:
        folder = Path(folder).expanduser().resolve(strict=True)
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.is_symlink():
                continue
            match = PART.fullmatch(p.name)
            if not match:
                ignored.append(p.name)
                continue
            s = p.stat()
            signature = [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
            prior = next((x for x in previous.get('files', []) if x['path'] == str(p)), {})
            same = prior.get('signature') == signature
            since = prior.get('stable_since', stamp) if same else stamp
            partial = any(x.name.startswith(p.name) and x.name != p.name for x in folder.iterdir())
            found.append({'path': str(p), 'name': p.name, 'batch': match[1], 'part': int(match[2]),
                          'signature': signature, 'stable_since': since,
                          'ready': bool(same and stamp - since >= 60 and not partial)})
    batches = sorted({f['batch'] for f in found})
    if len(batches) > 1:
        raise ValueError('Multiple Takeout batches detected; scan one export at a time.')
    numbers = [f['part'] for f in found]
    if len(numbers) != len(set(numbers)):
        raise ValueError('Duplicate numbered parts detected; reconcile copies explicitly before import.')
    if any(n < 1 or n > expected for n in numbers):
        raise ValueError('Numbered part outside expected export size.')
    manifest_path = root / '.film-editor/archive/manifest.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    archived = {(a.get('path'), a.get('bytes'), a.get('mtime_ns')) for a in manifest.get('archives', []) if a.get('integrity') == 'verified'}
    imported = sorted(f['part'] for f in found if (f['path'], f['signature'][2], f['signature'][3]) in archived)
    state = {'schema_version': 1, 'expected_parts': expected, 'batch': batches[0] if batches else None,
             'observed_at': stamp, 'files': found, 'ignored_names': ignored,
             'visible_parts': sorted(numbers), 'imported_parts': imported,
             'missing_parts': sorted(set(range(1, expected + 1)) - set(numbers)),
             'complete': set(imported) == set(range(1, expected + 1))}
    T.atomic_json(state_path, state)
    if manifest_path.exists():
        # Re-read under the importer's lock so a concurrent ingest checkpoint is never lost.
        with (manifest_path.parent / '.import.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = json.loads(manifest_path.read_text())
            if (current.get('archive_complete'), current.get('expected_takeout_parts')) != (state['complete'], expected):
                current['archive_complete'] = state['complete']
                current['expected_takeout_parts'] = expected
                T.atomic_json(manifest_path, current)
    return state


def run(command, sources, project, expected):
    root = Path(project).resolve(strict=True)
    directory = T.safe_output(root, '.film-editor/archive')
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.batch.lock').open('a') as batch_lock:
        fcntl.flock(batch_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = observe(root, sources, expected)
        if command == 'scan':
            return state, 0
        ready = [f for f in state['files'] if f['ready']]
        if not ready:
            return dict(state, import_status='waiting_for_stable_completed_parts'), 2
        # CRC-inspect all stable parts together so metadata arriving in later ZIPs can
        # reconcile earlier imported films. All originals remain byte-preserved.
        reports = [T.inspect(Path(f['path']), root) for f in ready]
        if any(r['status'] != 'ready' for r in reports):
            return {'import_status': 'blocked', 'reports': reports, 'complete': False}, 1
        report = reports[0]
        for other in reports[1:]:
            report['archives'].extend(other['archives'])
            for key in ('compressed_bytes', 'uncompressed_bytes', 'media_bytes', 'media_members'):
                report[key] += other[key]
        # Existing originals need no extra space; the importer still verifies them.
        manifest_path = directory / 'manifest.json'
        old = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        known = {(s['archive_sha256'], s['member']) for f in old.get('films', []) for s in f.get('source_members', [])}
        needed = sum(m['bytes'] for a in report['archives'] for m in a['members']
                     if Path(m['name']).suffix.lower() in T.MEDIA and (a['sha256'], m['name']) not in known)
        free = report['storage']['free_bytes']
        if needed + report['storage']['reserve_bytes'] + 64 * 1024 ** 2 > free:
            raise ValueError('Insufficient storage for the complete stable batch; no extraction started.')
        with (directory / '.import.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _, code = T.ingest(report, root, thumbnails=True)
        state = observe(root, sources, expected)
        return dict(state, import_status='imported_with_unresolved_metadata' if code == 2 else 'imported'), code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['scan', 'import'])
    parser.add_argument('inbox', type=Path)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--expected-parts', required=True, type=int)
    parser.add_argument('--source', action='append', default=[], type=Path)
    args = parser.parse_args()
    if not 1 <= args.expected_parts <= 999:
        parser.error('expected parts must be between 1 and 999')
    try:
        result, code = run(args.command, [args.inbox, *args.source], args.project, args.expected_parts)
        print(json.dumps(result, indent=2))
        return code
    except (OSError, ValueError, KeyError) as error:
        print('BLOCKED:', error)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
