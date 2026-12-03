"""Test helper: sign a package's transport.json the way a real, leased run does (never touches the real key)."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_common as A

REAL_KEY_FUNCTION = A._attestation_key
A._attestation_key = lambda: b'test-only-attestation-key-0123456'   # never the installation's real key


KNOWN_OUTPUTS = ('composition.aep', 'ae-evidence.json', 'poster.png', 'subject.psd', 'subject.png', 'subject-report.json',
                 'layout.psd', 'layout.png', 'layout-report.json', 'cover.psd', 'cover.png', 'editorial-report.json')


def sign_transport(out, app, script_sha256=None, generation='test-generation', seal=True):
    """Write transport.json as a real leased run does, and (unless seal=False) seal the outputs present right now."""
    out = Path(out)
    if script_sha256 is None and not (out / 'build.jsx').is_file():
        return None          # a fixture with no generated script has nothing a transport could have run
    sha = script_sha256 or hashlib.sha256((out / 'build.jsx').read_bytes()).hexdigest()
    record = {'app': app, 'state': 'returned', 'script_sha256': sha, 'stdout': '', 'readiness': {},
              'attestation': A.transport_attestation(app, sha, generation)}
    if seal:
        names = [n for n in KNOWN_OUTPUTS if (out / n).is_file()]
        if names:
            record['artifacts'] = A._file_hashes(out, names)
            record['seal'] = A._sign({'payload': record['attestation']['payload'], 'artifacts': record['artifacts']})
    (out / 'transport.json').write_text(json.dumps(record))
    return record
