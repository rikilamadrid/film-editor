#!/usr/bin/env python3
"""Durable, offline Adobe delivery records. Never drives Adobe or retries a job.

prepare records one intended export; record-submission records an externally observed
AME job ID; verify measures a completed file; reconcile makes interrupted ownership
explicit. Application submission is intentionally unavailable until a compatible,
independently reviewed asynchronous adapter can retain its application lease.
"""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import math
import plistlib
import re
import subprocess
import sys
import uuid
from pathlib import Path

from adobe_common import AdobeError, atomic_json, storage_check

KIND = 'splice87/adobe-delivery'
PLATFORMS = {'youtube': (1920, 1080), 'reel': (1080, 1920)}
ACTIVE = {'submitted', 'verifying'}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def inside(root, path):
    root, path = Path(root).resolve(), Path(path).resolve()
    if not path.is_relative_to(root):
        raise AdobeError('Output and journal paths must stay inside the project')
    return path


def job_path(project, job_id):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', job_id):
        raise AdobeError('Job ID must be a lowercase slug, at most 64 characters')
    return inside(project, Path(project) / '.film-editor' / 'adobe-delivery' / (job_id + '.json'))


@contextlib.contextmanager
def locked(project, job_id):
    path = job_path(project, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # One lock serializes reservations and transitions across every job in this project.
    with (path.parent / '.queue.lock').open('a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise AdobeError('Delivery record is busy') from e
        yield path


def load(path):
    data = json.loads(path.read_text())
    if data.get('kind') != KIND or data.get('schema') != 1:
        raise AdobeError('Unrecognized delivery record')
    return data


def transition(path, data, state, detail):
    data['state'] = state
    data['updated_at'] = now()
    data['events'].append({'at': data['updated_at'], 'state': state, 'detail': detail})
    atomic_json(path, data)
    return data


def compatible_versions(premiere_bundle, encoder_bundle):
    """Read-only guard for future adapters. Never equate presence with a live link."""
    versions = []
    for bundle in (premiere_bundle, encoder_bundle):
        with (Path(bundle) / 'Contents' / 'Info.plist').open('rb') as f:
            version = plistlib.load(f).get('CFBundleShortVersionString', '')
        if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+(?:\.\d+)*', version):
            raise AdobeError('Cannot establish Adobe application version')
        versions.append(version)
    if versions[0].split('.')[0] != versions[1].split('.')[0]:
        raise AdobeError('Premiere and Media Encoder major versions differ; automatic queueing unavailable')
    return {'premiere': versions[0], 'media_encoder': versions[1],
            'compatible_major': True, 'live_dynamic_link': 'unverified'}


def prepare(project, job_id, output, preset, sequence, platform, duration, fps=30):
    root = Path(project).resolve()
    if not root.is_dir():
        raise AdobeError('Project must exist')
    if platform not in PLATFORMS:
        raise AdobeError('Platform must be youtube or reel')
    for value, name in [(duration, 'duration'), (fps, 'fps')]:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise AdobeError(name + ' must be a positive finite number')
    if not isinstance(sequence, str) or not sequence.strip():
        raise AdobeError('Explicit sequence name or ID required')
    output = inside(root, root / output)
    if output.suffix.lower() != '.mp4':
        raise AdobeError('Platform delivery must use an .mp4 output')
    preset = Path(preset).resolve()
    if preset.suffix.lower() != '.epr' or not preset.is_file():
        raise AdobeError('An existing Adobe .epr preset is required')
    storage_check(root)
    with locked(root, job_id) as path:
        if path.exists() or output.exists():
            raise AdobeError('Journal or output already exists; choose a new version/job ID')
        # Reserve the same output across independently named jobs. No export is created.
        for other in path.parent.glob('*.json'):
            if load(other).get('output') == str(output.relative_to(root)):
                raise AdobeError('Output is already reserved by another delivery record')
        data = {'kind': KIND, 'schema': 1, 'id': job_id, 'state': 'prepared',
                'output': str(output.relative_to(root)), 'preset': str(preset),
                'preset_sha256': digest(preset), 'sequence': sequence, 'platform': platform,
                'expected': {'width': PLATFORMS[platform][0], 'height': PLATFORMS[platform][1],
                             'duration': duration, 'fps': fps},
                'progress': None, 'created_at': now(), 'events': []}
        return transition(path, data, 'prepared', 'Offline plan only; Adobe has not been called')


def ame_binding(folder, adobe_job_id):
    """Tie a recorded host job to the AME folder: the observation generation and job ID must match."""
    import adobe_ame
    state = adobe_ame.inspect(folder)
    root = Path(folder).resolve()
    request = json.loads((root / 'ame-request.json').read_text())
    authorization = json.loads((root / 'ame-authorization.json').read_text())
    ids = {event.get('job_id') for event in state['events'] if event.get('job_id')}
    if ids != {adobe_job_id}:
        raise AdobeError('Adobe job ID does not match the recorded AME observations: ' + str(sorted(ids)))
    return {'folder': str(root), 'generation': authorization['generation'], 'request_id': request['id'],
            'job_id': adobe_job_id, 'source': request['source'], 'source_sha256': request['source_sha256'],
            'preset': request['preset'], 'preset_sha256': request['preset_sha256'], 'output': request['output']}


def check_ame_inputs(binding):
    """Re-hash what the host read against what was authorised; a changed input voids the result."""
    import adobe_ame
    root = Path(binding['folder'])
    for key in ('source', 'preset'):
        path = root / binding[key]
        if path.is_symlink() or not path.is_file() or adobe_ame.digest(path) != binding[key + '_sha256']:
            raise AdobeError('AME ' + key + ' changed since authorization; the output cannot be attributed to it')


def record_submission(project, job_id, adobe_job_id, evidence, ame_folder=None):
    """Record an operator's observation, never claim an automated application call."""
    if not adobe_job_id.strip() or not evidence.strip():
        raise AdobeError('Observed Adobe job ID and evidence are required')
    binding = ame_binding(ame_folder, adobe_job_id) if ame_folder else None
    with locked(project, job_id) as path:
        data = load(path)
        if data['state'] != 'prepared':
            raise AdobeError('Only a prepared record can record an external submission; never retry implicitly')
        if digest(data['preset']) != data['preset_sha256']:
            raise AdobeError('Preset changed after preparation')
        data['adobe_job_id'] = adobe_job_id
        if binding:
            data['ame_binding'] = binding
        data['submission'] = 'operator-observed; not submitted by this tool'
        return transition(path, data, 'submitted', evidence)


def archive_verification(data):
    if 'verification' in data:
        data.setdefault('previous_verifications', []).append(data.pop('verification'))


def inspect(project, job_id):
    data = load(job_path(project, job_id))
    output = inside(project, Path(project) / data['output'])
    exists = output.is_file()
    current, note = False, 'No current verified output is recorded'
    if data['state'] == 'verified':
        saved = data.get('verification') or {}
        try:
            if not exists:
                note = 'Verified output is missing; previous QA no longer establishes a current result'
            else:
                before = (output.stat().st_size, output.stat().st_mtime_ns)
                current = (before[0] == saved.get('size_bytes') and digest(output) == saved.get('sha256')
                           and (output.stat().st_size, output.stat().st_mtime_ns) == before)
                note = ('Output matches the recorded verified SHA-256' if current else
                        'Output changed since verification; previous QA no longer establishes a current result')
        except OSError as e:
            note = 'Cannot establish output freshness: ' + str(e)
        if not current:
            data['recorded_state'] = data['state']
            data['state'] = 'unverified'
            archive_verification(data)  # Read-only view: retain historical evidence without claiming current QA.
    return {**data, 'output_exists': exists, 'verification_current': current,
            'freshness_note': note, 'progress': None,
            'progress_note': 'Unknown; file size and job ID do not prove host progress or completion'}


def reconcile(project, job_id):
    with locked(project, job_id) as path:
        data = load(path)
        if data['state'] in ACTIVE:
            return transition(path, data, 'uncertain',
                              'Host state unavailable after interruption. Inspect AME; never resubmit automatically')
        return data


def verify(project, job_id):
    with locked(project, job_id) as path:
        data = load(path)
        if data['state'] not in {'submitted', 'uncertain', 'qa_failed', 'verified'}:
            raise AdobeError('Verification requires a recorded external submission')
        output = inside(project, Path(project) / data['output'])
        if data.get('ame_binding'):
            check_ame_inputs(data['ame_binding'])
        if not output.is_file():
            archive_verification(data)
            transition(path, data, 'qa_failed', 'Output is missing; previous verification invalidated')
            raise AdobeError('Output is missing; no completion claim')
        storage_check(path.parent, reserve=32 * 1024**2)
        qa = path.parent / (job_id + '-qa-' + uuid.uuid4().hex[:8])
        qa.mkdir()
        original = (output.stat().st_size, output.stat().st_mtime_ns)
        before = digest(output)
        archive_verification(data)
        transition(path, data, 'verifying', 'Independent ffprobe, full video decode and delivery QA started')
        try:
            p = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(output)],
                               capture_output=True, text=True, timeout=60)
            if p.returncode:
                raise AdobeError('ffprobe failed: ' + p.stderr[-500:])
            probe = json.loads(p.stdout)
            if not any(s.get('codec_type') == 'video' for s in probe.get('streams', [])):
                raise AdobeError('Output has no video stream')
            decode = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(output),
                                     '-map', '0:v:0', '-f', 'null', '-'], capture_output=True, text=True, timeout=600)
            if decode.returncode:
                raise AdobeError('Output full decode failed: ' + decode.stderr[-500:])
            expected = data['expected']
            command = [sys.executable, str(Path(__file__).with_name('verify_export.py')), str(output), str(qa),
                       '--platform', data['platform']]
            for key, value in expected.items():
                command.extend(['--' + key, str(value)])
            result = subprocess.run(command, capture_output=True, text=True, timeout=600)
            (qa / 'runner.log').write_text(result.stdout + '\n' + result.stderr)
            if result.returncode:
                raise AdobeError('Existing delivery QA failed; inspect ' + str(qa))
            report_path = qa / (output.stem + '.qa.json')
            if not report_path.is_file():
                raise AdobeError('Delivery QA returned no report')
            report = json.loads(report_path.read_text())
            if report.get('verdict') not in ('PASS', 'PASS with warnings') or any(
                    item.get('level') == 'FAIL' for item in report.get('results', [])):
                raise AdobeError('Delivery QA report does not establish a passing verdict')
            if (output.stat().st_size, output.stat().st_mtime_ns) != original or digest(output) != before:
                raise AdobeError('Output changed during verification; wait for AME completion before measuring')
            data['verification'] = {'sha256': before, 'size_bytes': original[0],
                                    'qa': str(qa.relative_to(Path(project).resolve())), 'probe': probe,
                                    'qa_report': report, 'scope': 'Technical measurements only; editorial/audio review still required'}
            return transition(path, data, 'verified', 'Output independently measured; not proof of Adobe host success')
        except BaseException as e:
            transition(path, data, 'qa_failed' if isinstance(e, Exception) else 'uncertain', str(e))
            raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', required=True)
    sub = p.add_subparsers(dest='command', required=True)
    q = sub.add_parser('prepare')
    q.add_argument('id'); q.add_argument('--output', required=True); q.add_argument('--preset', required=True)
    q.add_argument('--sequence', required=True); q.add_argument('--platform', choices=PLATFORMS, required=True)
    q.add_argument('--duration', type=float, required=True); q.add_argument('--fps', type=float, default=30)
    q = sub.add_parser('record-submission')
    q.add_argument('id'); q.add_argument('--adobe-job-id', required=True); q.add_argument('--evidence', required=True)
    q.add_argument('--ame-folder', help='AME job folder: require its observations to carry this job ID and generation')
    for name in ['inspect', 'reconcile', 'verify']:
        sub.add_parser(name).add_argument('id')
    a = p.parse_args()
    try:
        if a.command == 'prepare':
            data = prepare(a.project, a.id, a.output, a.preset, a.sequence, a.platform, a.duration, a.fps)
        elif a.command == 'record-submission':
            data = record_submission(a.project, a.id, a.adobe_job_id, a.evidence, a.ame_folder)
        else:
            data = globals()[a.command](a.project, a.id)
        print(json.dumps(data, indent=2))
        return 0
    except (AdobeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print('BLOCKED: ' + str(e), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
