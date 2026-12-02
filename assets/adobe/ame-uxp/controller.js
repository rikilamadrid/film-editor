/* Bounded AME 27 adapter core. No browser globals, dynamic code or network.
 * Host API contracts: docs/adobe-ame-uxp.md. Tests inject file and AME doubles.
 * Folder access and shared root lease are cooperative boundaries, not a sandbox
 * around Adobe's native encoder. Remains experimental until a native host test.
 */
'use strict';
const {sha256} = require('./sha256.js');

const REQUEST_KEYS = ['kind', 'schema', 'id', 'source', 'preset', 'output', 'source_size',
    'source_mtime_ms', 'preset_size', 'preset_mtime_ms', 'source_sha256', 'preset_sha256'];
const SLUG = /^[a-z0-9][a-z0-9_-]{0,47}$/;
const FILE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;

function checkRequest(request) {
    if (!request || JSON.stringify(Object.keys(request).sort()) !== JSON.stringify(REQUEST_KEYS.slice().sort()) ||
            request.kind !== 'splice87/ame-file-job' || request.schema !== 1 || !SLUG.test(request.id)) {
        throw new Error('Unrecognized bounded file request');
    }
    for (const [field, extension] of [['source', '.mov'], ['preset', '.epr'], ['output', '.mp4']]) {
        const name = request[field];
        if (typeof name !== 'string' || !FILE.test(name) || name.includes('..') || !name.endsWith(extension)) {
            throw new Error('Unsafe ' + field + ' filename');
        }
    }
    if (request.output !== request.id + '.mp4') throw new Error('Output must use the job ID');
    for (const field of ['source_size', 'preset_size', 'source_mtime_ms', 'preset_mtime_ms']) {
        if (!Number.isFinite(request[field]) || request[field] <= 0) throw new Error('Invalid input metadata');
    }
    if (request.source_size > 256 * 1024 * 1024 || request.preset_size > 1024 * 1024) {
        throw new Error('This candidate accepts only bounded synthetic inputs');
    }
    for (const field of ['source_sha256', 'preset_sha256']) {
        if (typeof request[field] !== 'string' || !/^[a-f0-9]{64}$/.test(request[field])) {
            throw new Error('Missing preparation fingerprint');
        }
    }
    return request;
}

class Controller {
    constructor(app, folder, io) {
        this.app = app;
        this.folder = folder;
        this.io = io;
        this.request = null;
        this.auth = null;
        this.busy = false;
        this.jobId = null;
        this.groupId = null;
        this.listeners = [];
        this.serial = Promise.resolve();
    }
    async readJSON(name) {
        const entry = await this.folder.getEntry(name);
        if (!entry.isFile) throw new Error('Expected file: ' + name);
        const metadata = await entry.getMetadata();
        if (metadata.size > 64 * 1024) throw new Error('Metadata file too large');
        return JSON.parse(await entry.read({format: this.io.utf8}));
    }
    async names() { return (await this.folder.getEntries()).map(entry => entry.name); }
    async append(state, detail) {
        // Serialize callback writes; immutable event names make partial writes visible.
        this.serial = this.serial.catch(() => {}).then(async () => {
            const previous = (await this.names()).filter(name => /^ame-event-\d{6}\.json$/.test(name));
            const index = previous.length ? Math.max(...previous.map(name => Number(name.slice(10, 16)))) + 1 : 1;
            if (index > 999999) throw new Error('Event limit reached');
            const name = 'ame-event-' + String(index).padStart(6, '0') + '.json';
            const file = await this.folder.createFile(name, {overwrite: false});
            await file.write(JSON.stringify({kind: 'splice87/ame-observation', schema: 1,
                generation: this.auth.generation, id: this.request.id, at: new Date().toISOString(),
                state, job_id: this.jobId, group_id: this.groupId, detail}, null, 2), {format: this.io.utf8});
        });
        return this.serial;
    }
    async load() {
        this.request = checkRequest(await this.readJSON('ame-request.json'));
        this.auth = await this.readJSON('ame-authorization.json');
        if (this.auth.kind !== 'splice87/ame-authorization' || this.auth.schema !== 1 ||
                !/^[a-f0-9]{32}$/.test(this.auth.generation) || this.auth.workspace !== this.folder.nativePath ||
                JSON.stringify(this.auth.request) !== JSON.stringify(this.request)) {
            throw new Error('Folder has no matching root authorization');
        }
        const names = await this.names();
        if (names.includes('ame-submission-attempt.json')) {
            // Reloads only recover IDs; never infer that a missing receipt means no enqueue occurred.
            const events = names.filter(name => /^ame-event-\d{6}\.json$/.test(name)).sort();
            for (const name of events) {
                const event = await this.readJSON(name);
                if (event.generation !== this.auth.generation || event.id !== this.request.id) {
                    throw new Error('Mixed job generations');
                }
                if (event.job_id && event.group_id) {
                    this.jobId = event.job_id; this.groupId = event.group_id;
                }
            }
        }
        return {id: this.request.id, attempted: names.includes('ame-submission-attempt.json'), job_id: this.jobId};
    }
    async input(name, size, modified, fingerprint) {
        const entry = await this.folder.getEntry(name);
        if (!entry.isFile || entry.nativePath !== this.folder.nativePath + '/' + name) {
            throw new Error('Input path differs from selected scope');
        }
        const metadata = await entry.getMetadata();
        const observedTime = new Date(metadata.dateModified).getTime();
        if (metadata.size !== size || !Number.isFinite(observedTime) || Math.abs(observedTime - modified) > 2) {
            throw new Error('Input changed since root authorization');
        }
        // UXP lstat is documented, but its Stats methods may be platform dependent.
        // Missing symlink support is a refusal, never permission to skip the guard.
        const stat = await this.io.lstat('file:' + entry.nativePath);
        if (typeof stat.isSymbolicLink !== 'function' || stat.isSymbolicLink() ||
                typeof stat.isFile !== 'function' || !stat.isFile()) {
            throw new Error('Input must be a regular nonsymlink file');
        }
        const bytes = await entry.read({format: this.io.binary});
        if (sha256(bytes) !== fingerprint) throw new Error('Input fingerprint changed since root authorization');
        return entry;
    }
    async enqueue() {
        if (this.busy) throw new Error('An operation is already in progress');
        this.busy = true;
        let attempted = false;
        try {
            await this.load();
            if ((await this.names()).includes('ame-submission-attempt.json')) {
                throw new Error('Submission was already attempted; observe or reconcile, never replay');
            }
            if ((await this.names()).some(name => name.toLowerCase() === this.request.output.toLowerCase())) throw new Error('Output already exists');
            const queue = this.app.RenderQueue;
            if (queue.getInstance().getStatus() !== queue.RENDER_QUEUE_STOPPED) {
                throw new Error('AME queue must be stopped before adding this job');
            }
            const source = await this.input(this.request.source, this.request.source_size, this.request.source_mtime_ms, this.request.source_sha256);
            const preset = await this.input(this.request.preset, this.request.preset_size, this.request.preset_mtime_ms, this.request.preset_sha256);
            const marker = await this.folder.createFile('ame-submission-attempt.json', {overwrite: false});
            await marker.write(JSON.stringify({generation: this.auth.generation, id: this.request.id,
                at: new Date().toISOString(), state: 'submitting'}), {format: this.io.utf8});
            attempted = true;
            await this.append('submitting', {note: 'Root application lease retained; outcome may be uncertain'});
            // This method is explicitly documented to enqueue WITHOUT starting the queue.
            const result = await queue.enqueueFile(source.nativePath, preset.nativePath,
                this.folder.nativePath + '/' + this.request.output);
            if (result && (result.jobId || result.jobGroupId)) {
                // Keep host identifiers even when the receipt is odd, so the job can still be found and reconciled.
                this.jobId = result.jobId || null; this.groupId = result.jobGroupId || null;
                await this.append('receipt', {raw: {result: result.result, jobId: result.jobId || null,
                    jobGroupId: result.jobGroupId || null, outputPath: result.outputPath || null}});
            }
            if (!result || result.result !== 0 || !result.jobId || !result.jobGroupId ||
                    result.outputPath !== this.folder.nativePath + '/' + this.request.output) {
                throw new Error('Submission returned no matching receipt; inspect host, never retry');
            }
            this.jobId = result.jobId; this.groupId = result.jobGroupId;
            await this.append('submitted', {note: 'Enqueued only; root must inspect complete queue before manual start'});
            this.subscribe();
            return await this.observe();
        } catch (error) {
            if (attempted) {
                try { await this.append('uncertain', {error: String(error.message || error)}); } catch (_) { /* root lease persists */ }
            }
            throw error;
        } finally { this.busy = false; }
    }
    subscribe() {
        if (this.listeners.length || !this.jobId) return;
        const queue = this.app.RenderQueue, instance = queue.getInstance();
        for (const id of [queue.NEXT_JOB_ENCODING_EVENT, queue.MEDIA_ITEM_CREATED_EVENT,
                          queue.ENCODE_COMPLETE_EVENT, queue.AUDIO_PREPROGRESS_VALUE_CHANGED]) {
            if (instance.subscribeToEvent(id) !== true) throw new Error('Host event subscription failed');
            const callback = event => {
                if (event.jobId !== this.jobId) return;
                this.observe().catch(() => { /* UI retry is read-only; lease remains held */ });
            };
            instance.addEventListener(id, callback, false);
            this.listeners.push({instance, id, callback});
        }
    }
    async observe() {
        if (!this.request || !this.auth) await this.load();
        if (!this.jobId) throw new Error('No recorded host ID; inspect AME and reconcile uncertainty');
        const job = this.app.RenderQueue.getJob(this.jobId);
        if (!job) {
            await this.append('uncertain', {error: 'Host no longer resolves recorded job ID'});
            return {state: 'uncertain', progress: null};
        }
        if (job.getOutputFilePath() !== this.folder.nativePath + '/' + this.request.output) {
            throw new Error('Host job output no longer matches request');
        }
        const value = job.getStatus();
        const known = [['waiting', 'STATUS_WAITING'], ['encoding', 'STATUS_ENCODING'],
            ['host_done', 'STATUS_DONE'], ['host_done_warning', 'STATUS_DONE_WARNING'],
            ['host_failed', 'STATUS_FAILED'], ['paused', 'STATUS_PAUSED'],
            ['host_stopped', 'STATUS_STOPPED'], ['host_skipped', 'STATUS_SKIPPED'], ['uncertain', 'STATUS_INVALID']];
        const match = known.find(pair => typeof job[pair[1]] === 'number' && value === job[pair[1]]);
        const state = match ? match[0] : 'uncertain';
        const p = job.getEncodeProgress();
        const detail = {host_status: value, progress: Number.isFinite(p) && p >= 0 && p <= 100 ? p : null,
            message: String(job.getEncodeProgressMessage() || '').slice(0, 1000),
            error: String(job.getErrorText() || '').slice(0, 1000),
            queue_status: this.app.RenderQueue.getInstance().getStatus(),
            scope: 'Host observation only; independent delivery QA is still required'};
        if (state.startsWith('host_')) detail.log = String(job.getLogOutput() || '').slice(0, 16000);
        await this.append(state, detail);
        return {state, ...detail};
    }
}

module.exports = {Controller, checkRequest};
