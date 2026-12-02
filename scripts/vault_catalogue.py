#!/usr/bin/env python3
"""Build a unified local Film Vault catalogue. No network or Premiere operations.

--config FILE builds 04 - Catalogue/index.html with relative paths to verified
production envelopes and historical films. --query WORD --json searches all
recorded asset names, including footage, without reopening projects.
"""
import argparse
import json
from pathlib import Path
import os
import vault as V
import archive_catalogue as C
import takeout_import as T
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from splice_home import data_home  # noqa: E402

VIDEO = {'.mp4', '.mov', '.m4v', '.webm', '.mkv'}
IMAGE = {'.jpg', '.jpeg', '.png'}


def in_payload(library, path):
    """True for a manifest inside an envelope's own 'data' payload (the envelope root holds a manifest.json).
    A folder named 'data' elsewhere in the library path does not hide an envelope."""
    folder = path.parent
    while folder != library:
        if folder.name == 'data' and (folder.parent / 'manifest.json').is_file():
            return True
        folder = folder.parent
    return False


def collect(root, stats=None):
    root = Path(root).resolve(strict=True)
    films, assets = [], []
    stats = stats if stats is not None else {}
    for key in ("archives", "duplicates", "unresolved_assets"):
        stats.setdefault(key, [])
    library = V.safe_under(root, '01 - Film Library')
    for path in sorted(library.rglob('manifest.json')):
        if in_payload(library, path) or path.is_symlink():
            continue
        doc = V.read_json(path)
        if doc.get('status') != 'verified' or doc.get('schema_version') != 1 or not isinstance(doc.get('entries'), list):
            continue
        V.validate_manifest(doc)
        envelope = path.parent
        relative = envelope.relative_to(root)
        for item in doc['entries']:
            assets.append({'archive': str(relative), 'path': str(relative / 'data' / item['path']),
                           'bytes': item['size'], 'sha256': item['sha256']})
        runtime = V.safe_under(envelope, '.film-editor/archive/manifest.json')
        if runtime.is_file():
            hist = V.read_json(runtime)
            for key in ('archives', 'duplicates', 'unresolved_assets'):
                stats[key].extend(hist.get(key, []))
            batch = runtime.parent / 'batch-state.json'
            if batch.is_file():
                b = V.read_json(batch)
                if not b.get('complete'):
                    stats['batch_notice'] = f"Takeout incomplete: {len(b.get('imported_parts', []))}/{b.get('expected_parts', '?')} parts imported; {len(b.get('visible_parts', []))} visible."
            for record in hist.get('films', []):
                f = dict(record)
                for key in ('local_path', 'thumbnail_path', 'preview_path'):
                    if f.get(key):
                        f[key] = str(relative / V.safe_relative(f[key]))
                f['categories'] = list(dict.fromkeys(['YouTube archive', *f.get('categories', [])]))
                films.append(f)
            continue
        exports = [e for e in doc['entries'] if e['path'].startswith('exports/') and Path(e['path']).suffix.lower() in VIDEO]
        if not exports:
            continue
        exports.sort(key=lambda e: (bool('yt' in Path(e['path']).name.lower() or 'youtube' in e['path'].lower()), e.get('mtime_ns', 0)), reverse=True)
        chosen = exports[0]
        thumbs = [e for e in doc['entries'] if e['path'].startswith('exports/') and Path(e['path']).suffix.lower() in IMAGE]
        thumbs.sort(key=lambda e: ('youtube' in e['path'].lower() or 'yt' in e['path'].lower(), e.get('mtime_ns', 0)), reverse=True)
        film = {'id': 'production-' + str(relative).replace('/', '-'), 'title': envelope.name,
                'local_path': str(relative / 'data' / chosen['path']), 'sha256': chosen['sha256'],
                'thumbnail_path': str(relative / 'data' / thumbs[0]['path']) if thumbs else None,
                'production_status': 'archived', 'categories': ['Completed productions', *relative.parts[1:-1]],
                'editions': [{'local_path': e['path']} for e in exports],
                'description': 'Archived editable production. Offline checks only; reopening in Premiere remains a separate verification.'}
        try:
            film.update({k: v for k, v in T.probe(V.safe_under(root, film["local_path"])).items() if k != "probe"})
        except (OSError, ValueError):
            film["description"] += " Technical preview probe unavailable."
        films.append(film)
    return films, assets


def build(config, query=None):
    handle = V.Vault(config)
    with handle.locked() as root:
        stats = {}
        films, assets = collect(root, stats)
        if query is not None:
            return [a for a in assets if query.casefold() in a['path'].casefold()]
        directory = V.safe_under(root, '04 - Catalogue')
        directory.mkdir(parents=True, exist_ok=True)
        output = directory / 'index.html'
        data = C.normalize({'films': films, **stats}, root, directory)
        data['batch_notice'] = stats.get('batch_notice', '')
        template = (C.ASSETS / 'index.html').read_text()
        css = (C.ASSETS / 'catalogue.css').read_text()
        js = (C.ASSETS / 'catalogue.js').read_text()
        import hashlib
        import base64
        payload = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
        checksum = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        page = template.replace('__STYLE__', css).replace('__SCRIPT_HASH__', checksum).replace('__DATA__', payload).replace('__SCRIPT__', js)
        page = page.replace('THE FILM LIBRARY', 'FILM VAULT').replace('The Film Library · Personal archive', 'Film Vault · The collection')
        if output.is_symlink():
            raise V.VaultError('catalogue output is a symlink')
        temp = output.with_name('.index.html.tmp')
        if temp.is_symlink():
            raise V.VaultError('catalogue temporary output is a symlink')
        temp.write_text(page)
        temp.replace(output)  # atomic: a reader never sees a half-written catalogue
        V.write_json(directory / 'asset-index.json', {'schema_version': 1, 'assets': assets})
        return {'catalogue': str(output), 'films': len(films), 'indexed_files': len(assets)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=data_home() / 'vault.json')
    parser.add_argument('--query')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.config, args.query), indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError) as error:
        print('BLOCKED:', error)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
