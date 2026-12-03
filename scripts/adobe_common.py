"""Constrained Adobe operation transport. Root operator only; no arbitrary script CLI.

An operation lease survives timeouts/crashes. Never reclaim one by age or dead PID:
Adobe may still be executing the request after its client exits.
"""
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

from splice_home import data_home

APPS = {'after-effects': 'com.adobe.AfterEffects.application',
        'photoshop': 'com.adobe.Photoshop', 'media-encoder': 'com.adobe.ame.application.27'}
FLOOR = 60 * 1024**3          # the free-space floor of any job that declares no workload


class AdobeError(RuntimeError):
    pass


def storage_check(path, reserve=512 * 1024**2, need=None):
    """Refuse work that would leave the volume under its floor.

    A job that declares its workload passes a floor sized to it (storage_plan.required_free, never below the OS
    headroom). A job that declares none keeps 60 GiB. There is no environment override: the workload-sized
    requirement is the supported way to run on a smaller disk.
    """
    p = Path(path).resolve()
    while not p.exists():
        p = p.parent
    limit = FLOOR if need is None else need
    if shutil.disk_usage(p).free - reserve < limit:
        raise AdobeError('Adobe work refused: must retain %g GiB free after estimated output' % (limit / 1024**3))


def _attestation_key():
    """A per-installation secret (0600, in the data home, never printed). It signs what the transport really ran."""
    path = data_home() / 'attest.key'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(os.urandom(32))
        except FileExistsError:
            pass
    return path.read_bytes()


def _sign(payload):
    return hmac.new(_attestation_key(), json.dumps(payload, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def transport_attestation(app, script_sha256, generation):
    """Signed record that this script was dispatched to this application under this lease generation."""
    payload = {'app': app, 'script_sha256': script_sha256, 'generation': generation}
    return {'payload': payload, 'sig': _sign(payload)}


def attested(out, app, script_sha256):
    """True only when out/transport.json carries a valid signature for this app and script.

    A native-verified status needs this: a hand-written report, a copied folder or a file from another machine has
    no valid signature. It proves provenance, not correctness, and it is not a defence against someone who reads the
    installation key; Adobe's own readback fields still have to match.
    """
    try:
        t = json.loads((Path(out) / 'transport.json').read_text())
        a = t['attestation']
        p = a['payload']
        return (t.get('state') == 'returned' and t.get('app') == app and p == {'app': app, 'script_sha256': script_sha256,
                'generation': p['generation']} and t.get('script_sha256') == script_sha256
                and hmac.compare_digest(a['sig'], _sign(p)))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def native_status(out, app, script_sha256):
    """'native-verified' only with a valid transport attestation; otherwise the observation is only 'native-inspected'."""
    return 'native-verified' if attested(out, app, script_sha256) else 'native-inspected'


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    os.replace(tmp, path)


@contextlib.contextmanager
def application_operation(app, output_dir, reserve=512 * 1024**2, estimate=None):
    if app not in APPS:
        raise AdobeError('Unsupported Adobe application')
    if app == 'media-encoder':
        raise AdobeError('The Media Encoder lease is persistent and never auto-released; use adobe_ame.py arm')
    import session
    env = session.environment()
    if not session.require_authorised(env):
        raise AdobeError('Adobe operation requires the registered root harness')
    if estimate is None:
        storage_check(output_dir, reserve)
        storage_check('/', reserve)  # Internal Adobe scratch/cache also needs the floor.
    else:  # a declared workload: the requirement follows the estimate, never below the OS headroom
        import storage_plan
        storage_check(output_dir, reserve, storage_plan.required_free(estimate))
        scratch = storage_plan.volumes().get('scratch')
        # Configuring a scratch volume does not prove Adobe uses it, so the system volume keeps the scratch term.
        storage_check('/', reserve, storage_plan.HEADROOM + int(estimate['scratch_bytes'] * storage_plan.MARGIN))
        if scratch and Path(scratch).exists():
            storage_check(scratch, reserve, storage_plan.HEADROOM // 2 + int(estimate['scratch_bytes'] * storage_plan.MARGIN))
    root = data_home() / 'leases'
    root.mkdir(parents=True, exist_ok=True)
    lease = root / (app + '.json')
    with (root / (app + '.operation.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise AdobeError('Application busy; another operation holds its lock') from e
        if lease.exists():
            raise AdobeError('Application lease already exists. Inspect application and coordinate recovery; never retry blindly: ' + str(lease))
        token = uuid.uuid4().hex
        record = {'holder': env, 'project': str(Path(output_dir).resolve()), 'generation': token,
                  'claimed_at': session.now(), 'state': 'running', 'app': app}
        atomic_json(lease, record)
        try:
            yield record
        except BaseException:
            record['state'] = 'uncertain'
            atomic_json(lease, record)
            raise
        else:
            lease.unlink()


def readiness_probe(app, output_dir):
    """Fixed, read-only app probe. Caller must already hold its operation lease.

    Never launch a cold application or interpret osascript exit zero as JS success.
    For AE, a uniquely named marker must be written by the scripting engine itself.
    Photoshop currently checks running state only.
    """
    if app not in ('after-effects', 'photoshop'):
        raise AdobeError('No readiness probe for this application')
    out = Path(output_dir).resolve()
    marker = out / ('readiness-' + uuid.uuid4().hex + '.json')
    running_source = 'get running of application id "' + APPS[app] + '"'
    try:
        running = subprocess.run(['osascript', '-e', running_source], capture_output=True,
                                 text=True, timeout=15)
    except subprocess.TimeoutExpired as exc:
        raise AdobeError('Adobe running-state probe timed out; inspect app before retrying') from exc
    if running.returncode or running.stdout.strip().lower() != 'true':
        raise AdobeError('Adobe app is not already running; launch it manually and finish startup dialogs before a fresh operation')
    if marker.exists() or marker.is_symlink():
        raise AdobeError('Readiness marker collision; refuse stale evidence')
    if app == 'photoshop':
        return {'app': app, 'running': True, 'scope': 'running-state only'}
    # Path enters only as a JSON string literal. No project/document or settings mutations.
    code = '(function(){var f=new File(' + json.dumps(str(marker), ensure_ascii=True) + ');'
    code += 'if(f.exists)throw Error("Readiness marker already exists");'
    code += 'var v=String(app.version);if(!/^[0-9A-Za-z._ -]{1,80}$/.test(v))throw Error("Unexpected app version");'
    code += 'if(!app.project)throw Error("AE project interface unavailable");'
    code += 'var n=app.project.numItems,s=app.project.file!==null;'
    payload = '{"schema":1,"app":"after-effects","version":"' + "'+v+'" + '","items":' + "'+n+'" + ',"saved":' + "'+s+'" + '}'
    code += "f.encoding='UTF-8';if(!f.open('w'))throw Error('Readiness file write refused');f.write('" + payload + "');f.close();})();"
    probe_script = marker.with_suffix('.jsx')
    with probe_script.open('x', encoding='utf-8') as stream:
        stream.write(code)
    source = ('on run argv\nset scriptPath to item 1 of argv\ntell application id "' + APPS[app]
              + '"\nDoScriptFile (POSIX file scriptPath)\nend tell\nend run')
    try:
        result = subprocess.run(['osascript', '-e', source, str(probe_script)], capture_output=True,
                                text=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise AdobeError('Adobe readiness script timed out; inspect startup/dialog state before retrying') from exc
    if result.returncode:
        raise AdobeError('Adobe readiness script refused; inspect permissions/startup dialogs: ' + result.stderr.strip())
    try:
        if marker.is_symlink() or not marker.is_file():
            raise ValueError('scripting engine wrote no readiness marker')
        report = json.loads(marker.read_text())
        if report.get('schema') != 1 or report.get('app') != app or not isinstance(report.get('version'), str) or not report['version'].strip():
            raise ValueError('invalid readiness identity')
        key = 'items' if app == 'after-effects' else 'documents'
        if type(report.get(key)) is not int or report[key] < 0:
            raise ValueError('invalid readiness object count')
        if app == 'after-effects' and type(report.get('saved')) is not bool:
            raise ValueError('invalid readiness project state')
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise AdobeError('Adobe scripting engine is not ready: ' + str(exc) + '; no composition/document script was dispatched') from exc
    return report


def run_script(app, script_path, output_dir, verify=None, pre_dispatch=None, estimate=None):
    """Only called by typed recipe builders after regenerating/checking their package.

    AppleScript receives the script path as argv, never interpolated code. An OS
    permission error needs director action; the uncertain lease deliberately stays.
    """
    script = Path(script_path).resolve()
    out = Path(output_dir).resolve()
    if script.parent != out or script.suffix != '.jsx' or not script.is_file():
        raise AdobeError('Script must be a generated JSX directly in its package')
    if app not in ('after-effects', 'photoshop'):
        raise AdobeError('No script transport for this application')
    # Recipe runners verify their complete manifest before invoking this internal API.
    command = ('DoScriptFile (POSIX file scriptPath)' if app == 'after-effects'
               else 'do javascript scriptText')
    source = ('on run argv\nset scriptPath to item 1 of argv\nset scriptText to read (POSIX file scriptPath) as «class utf8»\ntell application id "' + APPS[app] +
              '"\n' + command + '\nend tell\nend run')
    if estimate is None:  # a generated script builds a project or still; it renders no movie
        import storage_plan
        estimate = storage_plan.estimate('script_light')
    with application_operation(app, out, estimate=estimate) as lease:
        readiness = readiness_probe(app, out)
        if pre_dispatch is not None:
            pre_dispatch()
        try:
            p = subprocess.run(['osascript', '-e', source, str(script)], capture_output=True,
                               text=True, timeout=120)
        except subprocess.TimeoutExpired as e:
            raise AdobeError('Adobe timed out; result uncertain. Inspect app/report; do not retry.') from e
        if p.returncode:
            raise AdobeError('Adobe refused/failed. Check macOS Automation permission or app dialog; do not retry: ' + p.stderr.strip())
        script_sha = hashlib.sha256(script.read_bytes()).hexdigest()
        atomic_json(out / 'transport.json', {'app': app, 'state': 'returned', 'script_sha256': script_sha,
                    'stdout': p.stdout.strip(), 'readiness': readiness,
                    'attestation': transport_attestation(app, script_sha, lease['generation'])})
        if verify is not None:
            verify()
    return p.stdout.strip()
