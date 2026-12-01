#!/usr/bin/env python3
"""Observe and incrementally import a multipart Takeout export without touching active downloads.

scan/import INBOX (--project ROOT | --vault-envelope RELATIVE [--config FILE]) --expected-parts N
    [--source ADDITIONAL_FOLDER]
Two unchanged observations at least 60 seconds apart are required before ZIP inspection.
Completeness means every expected numbered part has been verified and imported, never merely seen.
A persistent per-part tracker (.film-editor/archive/takeout-tracker.json) survives interruptions;
rerun the same command to resume. Browser partials (.crdownload, .part ...) are counted by name only,
never opened, moved or renamed. A part holding one oversize file can arrive as a bare media file instead of
a ZIP: it is recognised by its download URL's `i=` index (part = i + 1; macOS records the URL in the file's
where-from metadata, or pass --bare-part FILE=N) and imported byte for byte as that part.
tidy INBOX [--apply] removes browser duplicates (`name (1).zip`) only after a full SHA-256 match with the original,
and `.crdownload`/`.part` leftovers only after a byte-prefix match with the completed file, never while open.
--vault-envelope imports beside the immutable data/ of a verified
Film Vault envelope, holding the vault lock and failing closed if the drive is disconnected.
"""
import argparse
import hashlib
import json
import os
import plistlib
import subprocess
from urllib.parse import parse_qs, urlparse
from pathlib import Path
import re
import time
import fcntl
import takeout_import as T
import vault as V
import storage  # noqa: E402

PART = re.compile(r'^(takeout-.+)-(\d{3})\.zip$', re.I)
PARTIAL = ('.crdownload', '.part', '.partial', '.download', '.tmp')
TRACKER = '.film-editor/archive/takeout-tracker.json'
BROWSER_COPY = re.compile(r'^(?P<base>.+) \((?P<n>\d+)\)(?P<ext>\.zip)$', re.I)


def origin_urls(path):
    """Download URLs macOS recorded for a file (com.apple.metadata:kMDItemWhereFroms), or []."""
    try:
        p = subprocess.run(['xattr', '-px', 'com.apple.metadata:kMDItemWhereFroms', str(path)],
                           capture_output=True, text=True, timeout=10)
        if p.returncode:
            return []
        data = plistlib.loads(bytes.fromhex(''.join(p.stdout.split())))
        return [u for u in data if isinstance(u, str)]
    except (OSError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return []


def bare_part_number(path, explicit=None, urls=None):
    """Part number of a bare media part: an explicit --bare-part, else the Takeout download URL's i= (part i + 1)."""
    if explicit and Path(path).name in explicit:
        return explicit[Path(path).name]
    for u in (origin_urls(path) if urls is None else urls):
        q = parse_qs(urlparse(u).query)
        if 'takeout' in u.lower() and q.get('i') and q['i'][0].isdigit():
            return int(q['i'][0]) + 1
    return None


def observe(project, sources, expected, clock=None, bare=None):
    root = Path(project).resolve(strict=True)
    state_path = T.safe_output(root, '.film-editor/archive/batch-state.json')
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    stamp = time.time() if clock is None else clock
    found, ignored, active = [], [], 0
    for folder in sources:
        folder = Path(folder).expanduser().resolve(strict=True)
        listing = sorted(folder.iterdir())
        active += sum(x.name.lower().endswith(PARTIAL) for x in listing)
        for p in listing:
            if not p.is_file() or p.is_symlink():
                continue
            match = PART.fullmatch(p.name)
            number = None
            if not match and p.suffix.lower() in T.MEDIA:
                number = bare_part_number(p, bare)
            if not match and number is None:
                ignored.append(p.name)
                continue
            s = p.stat()
            signature = [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
            prior = next((x for x in previous.get('files', []) if x['path'] == str(p)), {})
            same = prior.get('signature') == signature
            since = prior.get('stable_since', stamp) if same else stamp
            partial = any(x.name.startswith(p.name) and x.name != p.name for x in listing)
            found.append({'path': str(p), 'name': p.name, 'batch': match[1] if match else None,
                          'part': int(match[2]) if match else number, 'bare': not match,
                          'signature': signature, 'stable_since': since,
                          'ready': bool(same and stamp - since >= 60 and not partial)})
    batches = sorted({f['batch'] for f in found if f['batch']})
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
    visible_imported = {f['part'] for f in found if (f['path'], f['signature'][2], f['signature'][3]) in archived}
    # Parts imported earlier stay imported after their ZIP is moved: read them from the manifest by
    # part number and batch. A visible ZIP that changed is not counted as imported.
    batch = batches[0] if batches else previous.get('batch')
    recorded = set()
    for a in manifest.get('archives', []):
        m = PART.fullmatch(Path(str(a.get('name') or a.get('path') or '')).name)
        if a.get('integrity') == 'verified' and m and (batch is None or m[1] == batch):
            recorded.add(int(m[2]))
            batch = batch or m[1]
        elif (a.get('integrity') == 'verified' and a.get('kind') == 'bare-media' and a.get('part')
              and a.get('batch') == batch):            # a bare part of another export never completes this one
            recorded.add(int(a['part']))
    imported = sorted(visible_imported | {n for n in recorded if n not in set(numbers)})
    state = {'schema_version': 1, 'expected_parts': expected, 'batch': batch,
             'observed_at': stamp, 'files': found, 'ignored_names': ignored, 'active_downloads': active,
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
    track(root, state, manifest=manifest)
    return state


def track(root, state, reports=(), manifest=None):
    """Merge one observation into the persistent per-part tracker; earlier evidence is retained."""
    path = T.safe_output(root, TRACKER)
    old = json.loads(path.read_text()) if path.exists() else {}
    if old.get('batch') and state.get('batch') and old['batch'] != state['batch']:
        raise ValueError('Tracker belongs to a different Takeout export; use a separate project or envelope.')
    expected = state['expected_parts']
    stamp = T.now()
    parts = {p['part']: p for p in old.get('parts', [])}
    for n in range(1, expected + 1):
        parts.setdefault(n, {'part': n, 'state': 'missing', 'history': []})
    visible = {f['part']: f for f in state['files']}
    by_path = {r['path']: r for report in reports for r in report.get('archives', [])}
    for n, entry in parts.items():
        f = visible.get(n)
        if f:
            entry.update(name=f['name'], path=f['path'], bytes=f['signature'][2], visible=True, last_seen=stamp)
            entry.setdefault('first_seen', stamp)
            inspected = by_path.get(f['path'])
            if inspected:
                entry['integrity'] = inspected.get('integrity')
                if inspected.get('sha256'):
                    entry['sha256'] = inspected['sha256']
            if n in state['imported_parts']:
                new = 'imported'
            elif entry.get('integrity') == 'failed' and entry.get('state') == 'blocked' and entry.get('bytes') == f['signature'][2]:
                new = 'blocked'
            elif inspected and inspected.get('integrity') == 'failed':
                new = 'blocked'
            else:
                new = 'stable' if f['ready'] else 'downloaded_settling'
        else:
            entry['visible'] = False
            new = 'imported' if entry.get('state') == 'imported' or n in state['imported_parts'] else 'missing'
        if entry.get('state') != new or not entry['history']:
            entry['history'] = (entry.get('history', []) + [{'state': new, 'at': stamp}])[-20:]
        entry['state'] = new
    ordered = [parts[n] for n in sorted(parts) if n <= expected]
    summary = {}
    for p in ordered:
        summary[p['state']] = summary.get(p['state'], 0) + 1
    manifest = manifest if manifest is not None else {}
    doc = {'schema_version': 1, 'batch': state.get('batch') or old.get('batch'), 'expected_parts': expected,
           'updated_at': stamp, 'parts': ordered, 'summary': summary,
           'imported_parts': [p['part'] for p in ordered if p['state'] == 'imported'],
           'missing_parts': [p['part'] for p in ordered if p['state'] == 'missing'],
           'active_downloads': state.get('active_downloads', 0),
           'complete': all(p['state'] == 'imported' for p in ordered),
           'films': len(manifest.get('films', [])), 'duplicates': len(manifest.get('duplicates', [])),
           'unresolved': len(manifest.get('unresolved_assets', []))}
    T.atomic_json(path, doc)
    return doc


def _run(command, sources, root, expected, bare=None):
    directory = T.safe_output(root, '.film-editor/archive')
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.batch.lock').open('a') as batch_lock:
        fcntl.flock(batch_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = observe(root, sources, expected, bare=bare)
        if command == 'scan':
            return state, 0
        ready = [f for f in state['files'] if f['ready'] and not f.get('bare')]
        bare_ready = [f for f in state['files'] if f['ready'] and f.get('bare')
                      and f['part'] not in state['imported_parts']]
        if not ready and not bare_ready:
            return dict(state, import_status='waiting_for_stable_completed_parts'), 2
        if bare_ready:
            free = os.statvfs(root)
            need = sum(f['signature'][2] for f in bare_ready)
            if need + 64 * 1024 ** 2 > free.f_bavail * free.f_frsize:
                raise ValueError('Insufficient storage for the bare media parts; nothing imported.')
            with (directory / '.import.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                for f in bare_ready:
                    T.import_bare(root, f['path'], f['part'], state.get('batch'))
            if not ready:
                state = observe(root, sources, expected, bare=bare)
                return dict(state, import_status='imported'), 0
        # CRC-inspect all stable parts together so metadata arriving in later ZIPs can
        # reconcile earlier imported films. All originals remain byte-preserved.
        reports = [T.inspect(Path(f['path']), root) for f in ready]
        track(root, state, reports)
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
        state = observe(root, sources, expected, bare=bare)
        return dict(state, import_status='imported_with_unresolved_metadata' if code == 2 else 'imported'), code


def run(command, sources, project=None, expected=None, envelope=None, config=None, journal=None, vault=None, bare=None):
    """Scan or import against a project root, or against a verified vault envelope (vault locked)."""
    if envelope is not None:
        vault = vault or V.Vault(config or V.home_dir() / 'vault.json')
        journal = journal or vault.journal

        def work():
            with vault.locked() as vroot:
                root = V.safe_under(vroot, envelope)
                if not root.is_dir():
                    raise V.VaultError(f'vault envelope not found: {envelope}')
                vault.refuse_nested(vroot, root)
                _, doc = vault.load_manifest(vroot, envelope)
                if command == 'import' and doc.get('status') != 'verified':
                    raise V.VaultError('vault envelope is not verified; import only into a verified envelope')
                return _run(command, sources, root.resolve(strict=True), expected, bare)
    else:
        journal = journal or V.Journal(Path(config).expanduser().parent / V.JOURNAL if config else None)

        def work():
            return _run(command, sources, Path(project).resolve(strict=True), expected, bare)
    if command == 'scan':
        return work()
    args = {'inbox': [str(s) for s in sources], 'project': str(project) if project else None,
            'envelope': str(envelope) if envelope else None, 'expected_parts': expected}
    with journal.operation('takeout-import', args, resume='takeout_batch.py import (same arguments)') as op:
        result, code = work()
        op['result'] = {'code': code, 'import_status': result.get('import_status'),
                        'imported_parts': result.get('imported_parts'), 'complete': result.get('complete')}
        if code == 1:
            op['failed'] = 'Takeout import blocked: ' + '; '.join(
                e for r in result.get('reports', []) for e in r.get('errors', []))
        return result, code


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(8 << 20), b''):
            h.update(b)
    return h.hexdigest()


def is_prefix(partial, complete, chunk=8 << 20):
    """Every byte of `partial` equals the start of `complete`."""
    if partial.stat().st_size > complete.stat().st_size:
        return False
    with partial.open('rb') as a, complete.open('rb') as b:
        while True:
            x = a.read(chunk)
            if not x:
                return True
            if b.read(len(x)) != x:
                return False


def tidy(inbox, apply=False, open_files=None):
    """Browser leftovers in a Takeout inbox, each with its proof: `name (N).zip` equal to `name.zip` by full
    SHA-256; a `.crdownload`/`.part` partial that is a byte prefix of its completed file. Removed only with
    apply=True and only when no process holds either file open."""
    folder = Path(inbox).expanduser().resolve(strict=True)
    found = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.is_symlink():
            continue
        m = BROWSER_COPY.fullmatch(p.name)
        if m and (folder / (m['base'] + m['ext'])).is_file():
            orig = folder / (m['base'] + m['ext'])
            same = orig.stat().st_size == p.stat().st_size and sha256(orig) == sha256(p)
            found.append({'path': str(p), 'kind': 'duplicate-copy', 'of': str(orig), 'proof': 'sha256' if same else None})
        elif p.name.lower().endswith(PARTIAL):
            stem = p.name[:p.name.lower().rfind('.')]
            done = folder / stem
            if done.is_file():
                found.append({'path': str(p), 'kind': 'partial', 'of': str(done),
                              'proof': 'byte-prefix' if is_prefix(p, done) else None})
            else:
                found.append({'path': str(p), 'kind': 'partial', 'of': None, 'proof': None,
                              'why': 'no completed file: an active or abandoned download'})
    if not found:
        return found
    busy = (open_files or storage.open_paths)([x for f in found for x in (f['path'], f['of']) if x])
    for f in found:
        if busy is None:
            f['why'] = 'open files cannot be checked (lsof unavailable)'
        elif f['path'] in busy or (f['of'] and f['of'] in busy):
            f['why'] = 'open in a process'
        elif not f['proof']:
            f.setdefault('why', 'content differs: keep both and reconcile by hand')
        if apply and f['proof'] and not f.get('why'):
            os.unlink(f['path'])
            f['removed'] = True
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['scan', 'import', 'tidy'])
    parser.add_argument('inbox', type=Path)
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--project', type=Path)
    target.add_argument('--vault-envelope', help='vault-relative envelope, e.g. "01 - Film Library/YouTube Archive"')
    parser.add_argument('--config', type=Path, help='vault configuration (default FILM_EDITOR_HOME/vault.json)')
    parser.add_argument('--expected-parts', type=int)
    parser.add_argument('--bare-part', action='append', default=[], metavar='FILE=N',
                        help='a bare media part and its part number, when its download URL is not recorded')
    parser.add_argument('--apply', action='store_true', help='tidy: remove the proven leftovers')
    parser.add_argument('--source', action='append', default=[], type=Path)
    storage.add_override(parser)
    args = parser.parse_args()
    if args.command == 'tidy':
        found = tidy(args.inbox, args.apply)
        print(json.dumps(found, indent=2))
        return 0
    if not (args.project or args.vault_envelope) or args.expected_parts is None:
        parser.error('scan and import need --project or --vault-envelope, and --expected-parts')
    bare = {}
    for item in args.bare_part:
        name, _, n = item.rpartition('=')
        if not name or not n.isdigit():
            parser.error('--bare-part takes FILE=N')
        bare[Path(name).name] = int(n)
    if args.command == 'import' and args.project:   # into a project folder: vault-first placement and the tier gate
        storage.gate_or_exit(args.project.expanduser(), 'extract', override=args.storage_override)
    if not 1 <= args.expected_parts <= 999:
        parser.error('expected parts must be between 1 and 999')
    try:
        result, code = run(args.command, [args.inbox, *args.source], args.project, args.expected_parts,
                           envelope=args.vault_envelope, config=args.config, bare=bare)
        print(json.dumps(result, indent=2))
        return code
    except BlockingIOError:
        print('BLOCKED: another Takeout scan or import holds the lock; wait and retry.')
        return 1
    except (OSError, ValueError, KeyError) as error:
        print('BLOCKED:', error)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
