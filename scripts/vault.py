#!/usr/bin/env python3
"""Copy-first offline Film Vault storage. No originals are removed or overwritten.

Commands: register VAULT; status; archive SOURCE --destination RELATIVE;
verify RELATIVE; restore RELATIVE --destination PATH; dependencies SOURCE --output JSON.
Use --config FILE after the command (default FILM_EDITOR_HOME/vault.json).
A mounted volume UUID and vault sentinel must match before every vault operation.
Archives are versioned by the destination name chosen by the caller; conflicting
content is refused rather than replaced. Premiere dependency scans are read-only.
"""
import argparse
import contextlib
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import uuid
import xml.etree.ElementTree as ET

SCHEMA = 1
MARKER = '.film-editor-vault.json'


class VaultError(ValueError):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda: f.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def volume_identity(path):
    """Inspect a real OS mount. Unknown UUIDs are blocked, never approximated by disk names."""
    path = Path(path).resolve(strict=True)
    try:
        if sys.platform == 'darwin':
            p = subprocess.run(['diskutil', 'info', '-plist', str(path)], capture_output=True, timeout=30)
            if p.returncode:
                raise VaultError('diskutil could not inspect the volume')
            data = plistlib.loads(p.stdout)
            mount, ident = data.get('MountPoint'), data.get('VolumeUUID')
        elif sys.platform.startswith('linux'):
            p = subprocess.run(['findmnt', '--json', '--target', str(path), '--output', 'TARGET,UUID'],
                               capture_output=True, text=True, timeout=30)
            if p.returncode:
                raise VaultError('findmnt could not inspect the volume')
            data = json.loads(p.stdout)['filesystems'][0]
            mount, ident = data.get('target'), data.get('uuid')
        else:
            raise VaultError('volume identity inspection supports macOS and Linux only')
        if not mount or not ident:
            raise VaultError('volume UUID or mount point unavailable; refusing vault access')
        mounted = Path(mount).resolve(strict=True)
        if not os.path.ismount(mounted) or not path.is_relative_to(mounted):
            raise VaultError('volume is not mounted at its reported mount point')
        return {'mount_point': str(mounted), 'volume_uuid': str(ident).lower()}
    except (OSError, KeyError, IndexError, ValueError, subprocess.TimeoutExpired) as e:
        if isinstance(e, VaultError):
            raise
        raise VaultError(f'cannot establish volume identity: {e}') from e


def safe_relative(value):
    s = str(value)
    p = PurePosixPath(s)
    if (not s or s in ('.', '..') or p.is_absolute() or '..' in p.parts or '\\' in s
            or re.match(r'^[A-Za-z]:', s) or any(ord(c) < 32 for c in s)):
        raise VaultError(f'expected a safe relative path: {s!r}')
    return p


def safe_under(root, relative):
    p = root / safe_relative(relative)
    if not p.resolve().is_relative_to(root):
        raise VaultError(f'path escapes root: {relative}')
    cursor = p
    while cursor != root:
        if cursor.is_symlink():
            raise VaultError(f'symlink path is not accepted: {cursor}')
        cursor = cursor.parent
    return p


def write_json(path, doc, exclusive=False):
    path = Path(path)
    if path.is_symlink():
        raise VaultError('refusing a symlink JSON destination')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.vault-json-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(doc, out, indent=2, ensure_ascii=False)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path):
    if Path(path).is_symlink():
        raise VaultError('refusing a symlink JSON source')
    return json.loads(Path(path).read_text())


def walk_error(error):
    raise VaultError(f'unreadable directory during traversal: {error}')


def inventory(source, exclude=()):
    source = Path(source).expanduser()
    if source.is_symlink():
        raise VaultError('source symlinks are not accepted')
    source = source.resolve(strict=True)
    if not source.is_file() and not source.is_dir():
        raise VaultError('source must be a regular file or directory')
    base = source if source.is_dir() else source.parent
    exclusions = {str(safe_relative(e)) for e in exclude}
    paths, directories, links, skipped = [], [], [], []
    if source.is_file():
        paths = [source]
    else:
        for folder, dirs, files in os.walk(source, followlinks=False, onerror=walk_error):
            for name in list(dirs) + list(files):
                p = Path(folder) / name
                rel = str(p.relative_to(base))
                if rel in exclusions:
                    skipped.append({'path': rel, 'reason': 'explicit exclusion',
                                    'type': 'symlink' if p.is_symlink() else 'directory' if p.is_dir() else 'file',
                                    'target': os.readlink(p) if p.is_symlink() else None})
                    if name in dirs:
                        dirs.remove(name)
                    if name in files:
                        files.remove(name)
                    continue
                if p.is_symlink():
                    target = os.readlink(p)
                    try:
                        resolved_target = p.resolve(strict=True)
                    except (OSError, RuntimeError) as e:
                        raise VaultError(f'dangling or cyclic source symlink: {rel}') from e
                    if resolved_target.is_dir() and (p.parent == resolved_target or p.parent.is_relative_to(resolved_target)):
                        raise VaultError(f'cyclic directory source symlink: {rel}')
                    if Path(target).is_absolute() or not resolved_target.is_relative_to(base):
                        raise VaultError(f'external source symlink requires explicit --exclude: {rel}')
                    links.append({'path': rel, 'target': target})
                    if name in dirs:
                        dirs.remove(name)
                    if name in files:
                        files.remove(name)
                    continue
                if not p.is_dir() and not p.is_file():
                    raise VaultError(f'source contains non-regular file: {rel}')
            directories.extend(str((Path(folder) / d).relative_to(base)) for d in dirs)
            paths.extend(Path(folder) / f for f in files)
        unmatched = exclusions - {e['path'] for e in skipped}
        if unmatched:
            raise VaultError(f'explicit exclusion not found: {sorted(unmatched)}')
    # Retained links must remain valid after explicit exclusions are applied. Check
    # both the literal link path (including intermediate link names) and final target.
    for link in links:
        literal = Path(os.path.normpath(str(base / link['path'] / '..' / link['target'])))
        resolved = (base / link['path']).resolve(strict=True)
        for target in (literal, resolved):
            if not target.is_relative_to(base):
                raise VaultError(f'link target escapes source: {link["path"]}')
            relative = str(target.relative_to(base))
            if any(relative == ex or relative.startswith(ex + '/') for ex in exclusions):
                raise VaultError(f'retained symlink has an excluded target: {link["path"]}')
    entries = []
    for path in sorted(paths):
        before = path.stat()
        checksum = sha256(path)
        after = path.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise VaultError(f'source changed while hashing: {path}')
        entries.append({'path': str(path.relative_to(base)), 'size': before.st_size,
                        'sha256': checksum, 'mtime_ns': before.st_mtime_ns,
                        'mode': stat.S_IMODE(before.st_mode)})
    return source, base, entries, sorted(directories), links, skipped


def validate_manifest(doc):
    if doc.get('schema_version') != SCHEMA or not isinstance(doc.get('entries'), list):
        raise VaultError('unsupported or invalid archive manifest')
    names = set()
    for e in doc['entries']:
        name = str(safe_relative(e['path']))
        if name in names or not re.fullmatch(r'[a-f0-9]{64}', e.get('sha256', '')) or not isinstance(e.get('size'), int) or e['size'] < 0:
            raise VaultError('invalid or duplicate archive entry')
        names.add(name)
    for link in doc.get('symlinks', []):
        name = str(safe_relative(link['path']))
        if name in names or Path(link['target']).is_absolute():
            raise VaultError('invalid or overlapping symlink entry')
        names.add(name)
    for d in doc.get('directories', []):
        safe_relative(d)
    if doc.get('file_count') != len(doc['entries']) or doc.get('total_bytes') != sum(e['size'] for e in doc['entries']):
        raise VaultError('archive manifest totals do not match entries')


class Vault:
    def __init__(self, config, inspector=None):
        self.config_path = Path(config).expanduser()
        self.inspector = inspector or volume_identity
        self._active_identity = None

    def register(self, root):
        root = Path(root).expanduser()
        if not root.is_dir() or root.is_symlink():
            raise VaultError('vault directory must already exist on a mounted volume; no mount path is created')
        root = root.resolve(strict=True)
        ident = self.inspector(root)
        self._validate_identity(root, ident)
        marker = safe_under(root, MARKER)
        if marker.exists():
            sentinel = read_json(marker)
            if sentinel.get('volume_uuid') != ident['volume_uuid'] or not sentinel.get('vault_id'):
                raise VaultError('existing vault marker does not match this volume')
        else:
            sentinel = {'schema_version': SCHEMA, 'vault_id': str(uuid.uuid4()),
                        'volume_uuid': ident['volume_uuid'], 'created_at': now()}
        config = {'schema_version': SCHEMA, 'root': str(root), **ident, 'vault_id': sentinel['vault_id']}
        if self.config_path.exists() and read_json(self.config_path) != config:
            raise VaultError('configuration already registers another vault; use a distinct config file')
        if not marker.exists():
            write_json(marker, sentinel, exclusive=True)
        if not self.config_path.exists():
            write_json(self.config_path, config, exclusive=True)
        return {'status': 'registered', **config}

    @staticmethod
    def _validate_identity(root, ident):
        if not ident.get('volume_uuid') or not ident.get('mount_point'):
            raise VaultError('volume identity is incomplete')
        mount = Path(ident['mount_point'])
        if not mount.is_absolute() or not root.is_relative_to(mount):
            raise VaultError('vault is outside the reported mount point')

    def connected(self, force=False):
        config = read_json(self.config_path)
        if config.get('schema_version') != SCHEMA:
            raise VaultError('unsupported vault configuration')
        root = Path(config['root'])
        if not root.is_dir() or root.is_symlink():
            raise VaultError('vault disconnected: registered directory is absent or a symlink')
        if self._active_identity and not force:
            remembered, device = self._active_identity
            mount = Path(remembered['mount_point'])
            if not os.path.ismount(mount) or root.stat().st_dev != device or mount.stat().st_dev != device:
                raise VaultError('vault disconnected or device changed during operation')
            current = {k: remembered[k] for k in ('mount_point', 'volume_uuid')}
        else:
            current = self.inspector(root)
        self._validate_identity(root, current)
        if any(current.get(k) != config.get(k) for k in ('volume_uuid', 'mount_point')):
            raise VaultError('vault disconnected or swapped: volume identity differs')
        sentinel = read_json(safe_under(root, MARKER))
        if sentinel.get('vault_id') != config.get('vault_id') or sentinel.get('volume_uuid') != config.get('volume_uuid'):
            raise VaultError('vault marker does not match registration')
        return root, config

    @contextlib.contextmanager
    def locked(self):
        import fcntl
        root, _ = self.connected()
        lock = safe_under(root, '.vault-operation.lock')
        with lock.open('a') as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise VaultError('another vault operation holds the lock') from e
            _, checked = self.connected(force=True)
            self._active_identity = (checked, root.stat().st_dev)
            try:
                yield root
            except BaseException:
                raise
            else:
                self.connected(force=True)
            finally:
                self._active_identity = None

    def status(self):
        root, config = self.connected()
        usage = shutil.disk_usage(root)
        return {'status': 'connected', **config, 'free_bytes': usage.free, 'total_bytes': usage.total}

    def archive_path(self, root, relative):
        return safe_under(root, relative)

    def load_manifest(self, root, relative):
        folder = self.archive_path(root, relative)
        doc = read_json(safe_under(folder, 'manifest.json'))
        validate_manifest(doc)
        return folder, doc

    @staticmethod
    def link_path(root, relative):
        rel = safe_relative(relative)
        parent = root if str(rel.parent) == '.' else safe_under(root, str(rel.parent))
        return parent / rel.name

    @staticmethod
    def valid_link_target(link, root):
        try:
            target = link.resolve(strict=True)
            return target.is_relative_to(root) and not (target.is_dir() and link.parent.is_relative_to(target))
        except (OSError, RuntimeError):
            return False

    def verify_files(self, folder, doc, check_identity=True):
        data = safe_under(folder, 'data')
        expected = {e['path'] for e in doc['entries']}
        links = {e['path']: e['target'] for e in doc.get('symlinks', [])}
        actual, actual_dirs = set(), set()
        if not data.is_dir():
            raise VaultError('archive data directory is missing')
        for d, dirs, files in os.walk(data, followlinks=False, onerror=walk_error):
            actual_dirs.update(str((Path(d) / n).relative_to(data)) for n in dirs if not (Path(d) / n).is_symlink())
            for name in dirs + files:
                p = Path(d) / name
                if p.is_symlink():
                    rel = str(p.relative_to(data))
                    if rel not in links or os.readlink(p) != links[rel] or not self.valid_link_target(p, data):
                        raise VaultError('archive contains an unrecorded or escaping symlink')
            actual.update(str((Path(d) / n).relative_to(data)) for n in files if not (Path(d) / n).is_symlink())
        for relative, target in links.items():
            link = self.link_path(data, relative)
            if not link.is_symlink() or os.readlink(link) != target or not self.valid_link_target(link, data):
                raise VaultError('archive symlink differs from manifest')
        if actual_dirs != set(doc.get('directories', [])):
            raise VaultError('archive directory layout differs from manifest')
        if actual != expected:
            raise VaultError('archive file count or paths differ from manifest')
        for e in doc['entries']:
            if check_identity:
                self.connected()
            p = safe_under(data, e['path'])
            if not p.is_file() or p.stat().st_size != e['size'] or sha256(p) != e['sha256']:
                raise VaultError(f'archive integrity failed: {e["path"]}')
        return {'status': 'verified', 'file_count': doc['file_count'], 'total_bytes': doc['total_bytes']}

    def verify(self, relative):
        with self.locked() as root:
            folder, doc = self.load_manifest(root, relative)
            return self.verify_files(folder, doc)

    def copy_entries(self, source, destination, entries, directories, symlinks=()):
        # Preflight all conflicts before adding any data. Equal bytes are a valid resume.
        for link in symlinks:
            target = self.link_path(destination, link['path'])
            if Path(link['target']).is_absolute() or not (target.parent / link['target']).resolve().is_relative_to(destination):
                raise VaultError('symlink target escapes destination')
            if target.exists() or target.is_symlink():
                if not target.is_symlink() or os.readlink(target) != link['target']:
                    raise VaultError(f'destination symlink conflict: {link["path"]}')
        needed = 0
        for e in entries:
            target = safe_under(destination, e['path'])
            if target.exists():
                if not target.is_file() or target.stat().st_size != e['size'] or sha256(target) != e['sha256']:
                    raise VaultError(f'destination conflict; refusing overwrite: {e["path"]}')
            else:
                needed += e['size']
        existing_parent = destination
        while not existing_parent.exists():
            existing_parent = existing_parent.parent
        usage = shutil.disk_usage(existing_parent)
        if needed + 64 * 1024 ** 2 > usage.free:
            raise VaultError('insufficient destination space, including safety reserve')
        self.connected()
        destination.mkdir(parents=True, exist_ok=True)
        for d in directories:
            safe_under(destination, d).mkdir(parents=True, exist_ok=True)
        for e in entries:
            self.connected()
            original = safe_under(source, e['path'])
            target = safe_under(destination, e['path'])
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix='.vault-copy-', dir=destination.parent)
            try:
                h = hashlib.sha256()
                with os.fdopen(fd, 'wb') as out, original.open('rb') as inp:
                    for data in iter(lambda: inp.read(1024 * 1024), b''):
                        h.update(data)
                        out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                if h.hexdigest() != e['sha256'] or Path(temporary).stat().st_size != e['size']:
                    raise VaultError(f'source changed during copy: {e["path"]}')
                if sha256(temporary) != e['sha256']:
                    raise VaultError(f'copied bytes failed verification: {e["path"]}')
                self.connected()
                os.chmod(temporary, e.get('mode', 0o644) & 0o777)
                os.link(temporary, target)  # exclusive publication, never replace an existing file
                os.utime(target, ns=(e.get('mtime_ns', 0), e.get('mtime_ns', 0)))
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)

        for link in symlinks:
            self.connected()
            target = self.link_path(destination, link['path'])
            if not target.is_symlink():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(link['target'], target)

    def archive(self, source, relative, exclude=()):
        with self.locked() as root:
            given = Path(source).expanduser().resolve(strict=True)
            if given.is_relative_to(root) or root.is_relative_to(given):
                raise VaultError('source and vault must not overlap')
            original, base, entries, dirs, links, skipped = inventory(source, exclude)
            folder = self.archive_path(root, relative)
            manifest = safe_under(folder, 'manifest.json')
            doc = {'schema_version': SCHEMA, 'source_root': str(original), 'source_kind': 'directory' if original.is_dir() else 'file',
                   'entries': entries, 'directories': dirs, 'symlinks': links, 'exclusions': skipped,
                   'symlink_count': len(links), 'file_count': len(entries),
                   'total_bytes': sum(e['size'] for e in entries), 'status': 'copying', 'created_at': now()}
            if manifest.exists():
                old = read_json(manifest)
                validate_manifest(old)
                if any(old.get(k) != doc.get(k) for k in ('source_root', 'source_kind', 'entries', 'directories', 'symlinks', 'exclusions')):
                    raise VaultError('archive destination belongs to different or changed source; choose a new name')
                doc = old
            elif folder.exists() and any(folder.iterdir()):
                raise VaultError('archive destination is nonempty without a manifest; refusing unrelated data')
            else:
                self.connected()
                write_json(manifest, doc, exclusive=True)
            data = safe_under(folder, 'data')
            self.copy_entries(base, data, entries, dirs, links)
            self.verify_files(folder, doc)
            self.connected()
            doc['status'], doc['verified_at'] = 'verified', now()
            write_json(manifest, doc)
            return {'status': 'archived', 'archive': relative, 'manifest': str(manifest),
                    'file_count': doc['file_count'], 'total_bytes': doc['total_bytes'], 'originals_retained': True}

    def restore(self, relative, destination):
        with self.locked() as root:
            folder, doc = self.load_manifest(root, relative)
            self.verify_files(folder, doc)
            destination = Path(destination).expanduser()
            if destination.is_symlink():
                raise VaultError('restore destination must not be a symlink')
            destination = destination.resolve()
            if destination.is_relative_to(root) or root.is_relative_to(destination):
                raise VaultError('restore destination and vault must not overlap')
            self.copy_entries(safe_under(folder, 'data'), destination, doc['entries'], doc.get('directories', []), doc.get('symlinks', []))
            for e in doc['entries']:
                if sha256(safe_under(destination, e['path'])) != e['sha256']:
                    raise VaultError(f'restored bytes failed verification: {e["path"]}')
            return {'status': 'restored', 'destination': str(destination), 'file_count': doc['file_count'],
                    'total_bytes': doc['total_bytes'], 'vault_copy_retained': True}


def dependencies(source):
    """Read Premiere's gzip/XML paths without opening Premiere or modifying projects."""
    source = Path(source).expanduser().resolve(strict=True)
    projects = [source] if source.is_file() else sorted(source.rglob('*.prproj'))
    report = {'schema_version': SCHEMA, 'scanned_at': now(), 'source': str(source), 'projects': [],
              'limitations': ['Offline path references only; dynamic links, plugins, fonts and generated media may require manual review.',
                              'No relinking or project modification is performed.']}
    for project in projects:
        item = {'project': str(project), 'dependencies': [], 'errors': []}
        try:
            with project.open('rb') as f:
                signature = f.read(2)
            opener = gzip.open if signature == b'\x1f\x8b' else open
            with opener(project, 'rb') as f:
                tree = ET.parse(f)
            paths = {}
            for node in tree.iter():
                tag = node.tag.split('}')[-1].lower()
                if tag not in {'filepath', 'actualmediafilepath', 'relativepath', 'proxyfilepath', 'pathurl', 'mediafilepath'} or not node.text:
                    continue
                raw = node.text.strip()
                if raw.lower().startswith('file:'):
                    u = urllib.parse.urlsplit(raw)
                    decoded = urllib.parse.unquote(u.path)
                    if u.netloc and u.netloc != 'localhost':
                        decoded = '//' + u.netloc + decoded
                else:
                    decoded = raw
                windows = bool(re.match(r'^[A-Za-z]:[\\/]', decoded)) or decoded.startswith('\\\\')
                resolved = None if windows and os.name != 'nt' else (Path(decoded) if Path(decoded).is_absolute() else project.parent / decoded).resolve()
                paths.setdefault(raw, {'stored_path': raw, 'resolved_path': str(resolved) if resolved else None,
                                       'exists': resolved.is_file() if resolved else False,
                                       'status': 'found' if resolved and resolved.is_file() else 'missing', 'field': tag})
            item['dependencies'] = list(paths.values())
        except (OSError, ET.ParseError, EOFError) as e:
            item['errors'].append(str(e))
        report['projects'].append(item)
    report['dependency_count'] = sum(len(p['dependencies']) for p in report['projects'])
    report['missing_count'] = sum(d['status'] == 'missing' for p in report['projects'] for d in p['dependencies'])
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    default = Path(os.environ.get('FILM_EDITOR_HOME', Path.home() / '.film-editor')) / 'vault.json'
    for cmd in ('register', 'status', 'archive', 'verify', 'restore', 'dependencies'):
        c = sub.add_parser(cmd)
        c.add_argument('--config', type=Path, default=default)
        if cmd in ('register', 'archive', 'verify', 'restore', 'dependencies'):
            c.add_argument('source')
        if cmd in ('archive', 'restore'):
            c.add_argument('--destination', required=True)
        if cmd == 'archive':
            c.add_argument('--exclude', action='append', default=[], help='explicit source-relative exclusion, logged in manifest')
        if cmd == 'dependencies':
            c.add_argument('--output', required=True, type=Path)
    args = p.parse_args(argv)
    try:
        vault = Vault(args.config)
        if args.command == 'dependencies':
            result = dependencies(args.source)
            output = args.output.expanduser().resolve()
            source = Path(args.source).expanduser().resolve()
            if output == source or output.suffix.lower() == '.prproj':
                raise VaultError('dependency report must not overwrite a Premiere project')
            if output.exists():
                raise VaultError('dependency report already exists; use a new output filename')
            write_json(output, result, exclusive=True)
        elif args.command == 'register':
            result = vault.register(args.source)
        elif args.command == 'status':
            result = vault.status()
        elif args.command == 'archive':
            result = vault.archive(args.source, args.destination, args.exclude)
        elif args.command == 'verify':
            result = vault.verify(args.source)
        else:
            result = vault.restore(args.source, args.destination)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (VaultError, OSError, ValueError, KeyError) as e:
        print(f'BLOCKED: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
