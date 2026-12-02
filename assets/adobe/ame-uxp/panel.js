'use strict';
const {storage} = require('uxp');
const nativeFS = require('fs');
const app = require('mediaencoder');
const {Controller} = require('./controller.js');
let controller = null;
const status = document.getElementById('status');
function show(value) { status.textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2); }
async function safely(action) {
    try { await action(); } catch (error) { show('Stopped: ' + String(error.message || error)); }
}
document.getElementById('choose').addEventListener('click', () => safely(async () => {
    if (controller) throw new Error('One folder per panel lifecycle; reconcile existing job before reloading');
    const folder = await storage.localFileSystem.getFolder();
    if (!folder) return;
    const candidate = new Controller(app, folder, {utf8: storage.formats.utf8, binary: storage.formats.binary,
        lstat: path => nativeFS.lstat(path)});
    const state = await candidate.load();
    controller = candidate;
    document.getElementById('enqueue').disabled = state.attempted;
    document.getElementById('observe').disabled = !state.job_id;
    if (state.job_id) controller.subscribe();
    show(state);
}));
document.getElementById('enqueue').addEventListener('click', () => safely(async () => {
    document.getElementById('enqueue').disabled = true;
    show(await controller.enqueue());
    document.getElementById('observe').disabled = false;
}));
document.getElementById('observe').addEventListener('click', () => safely(async () => show(await controller.observe())));
