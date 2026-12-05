// SPLICE 87 optional procedural web backend: the Node half. Called by scripts/web_render.py, not by people.
//
//   node render.mjs <probe|info|stills|frames|texts> '<json options>'
//
// It drives a browser that is already on this machine through playwright-core and never downloads one. Order:
// SPLICE_WEB_BROWSER (an executable path), the installed Google Chrome (channel "chrome"), then any Chromium already
// in a Playwright browser cache. The last stdout line is one JSON object; problems go to stderr with exit 1
// (exit 3: no usable browser or playwright-core).
//
// Page contract (frame-independent pages): window.READY becomes true once the page can draw; window.render(t) draws
// time t (seconds) deterministically, whatever was drawn before; window.DUR is the length in seconds; window.EV is a
// list of timed events [{t, kind | type, id?, ...}]; window.TEXTS(t) lists the text on screen at t as
// [{id, text, x0, y0, x1, y1, pass?}] in CSS pixels of the viewport.
//
// Original SPLICE 87 code (MIT). The contract follows the same public idea as the lemo-opuscar page contract; no
// code was copied from it.
import fs from 'fs';
import os from 'os';
import path from 'path';
import { spawn } from 'child_process';
import { createRequire } from 'module';

const require = createRequire(import.meta.url);
let chromium;
try {
  ({ chromium } = await import('playwright-core'));
} catch (e) {
  console.error('playwright-core is not installed: npm ci --prefix scripts/web (optional backend)');
  process.exit(3);
}

const [cmd, raw] = process.argv.slice(2);
const opt = raw ? JSON.parse(raw) : {};
const out = obj => { process.stdout.write(JSON.stringify(obj) + '\n'); };
const fail = (msg, code = 1) => { console.error(msg); process.exit(code); };

function cachedChromium() {
  const roots = [process.env.PLAYWRIGHT_BROWSERS_PATH, path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright'),
    path.join(os.homedir(), '.cache', 'ms-playwright')].filter(Boolean);
  const rel = [
    ['chrome-mac-arm64', 'Google Chrome for Testing.app', 'Contents', 'MacOS', 'Google Chrome for Testing'],
    ['chrome-mac', 'Google Chrome for Testing.app', 'Contents', 'MacOS', 'Google Chrome for Testing'],
    ['chrome-mac', 'Chromium.app', 'Contents', 'MacOS', 'Chromium'],
    ['chrome-mac-arm64', 'Chromium.app', 'Contents', 'MacOS', 'Chromium'],
    ['chrome-headless-shell-mac-arm64', 'chrome-headless-shell'],
    ['chrome-headless-shell-mac-x64', 'chrome-headless-shell'],
    ['chrome-linux', 'chrome'], ['chrome-linux64', 'chrome'],
    ['chrome-headless-shell-linux64', 'chrome-headless-shell'],
  ];
  const found = [];
  for (const r of roots) {
    let names = [];
    try { names = fs.readdirSync(r); } catch { continue; }
    for (const n of names.filter(n => /^chromium(_headless_shell)?-\d+$/.test(n)).sort().reverse()) {
      for (const parts of rel) {
        const p = path.join(r, n, ...parts);
        if (fs.existsSync(p)) found.push(p);
      }
    }
  }
  return found;
}

async function launch() {
  const args = ['--hide-scrollbars', '--force-color-profile=srgb', '--font-render-hinting=none', '--disable-lcd-text',
    '--disable-background-timer-throttling', '--mute-audio'];
  if (!process.env.SPLICE_WEB_GPU) args.push('--disable-gpu');   // software raster: identical pixels for identical t
  const tries = [];
  if (process.env.SPLICE_WEB_BROWSER) tries.push({ how: 'SPLICE_WEB_BROWSER', o: { executablePath: process.env.SPLICE_WEB_BROWSER } });
  else {
    tries.push({ how: 'chrome', o: { channel: 'chrome' } });
    for (const exe of cachedChromium()) tries.push({ how: 'playwright-cache', o: { executablePath: exe } });
  }
  const errors = [];
  for (const t of tries) {
    try {
      const browser = await chromium.launch({ ...t.o, args, headless: true });
      return { browser, how: t.how, exe: t.o.executablePath || 'Google Chrome (channel chrome)' };
    } catch (e) { errors.push(`${t.how}: ${String(e.message).split('\n')[0]}`); }
  }
  fail('no usable browser (nothing is downloaded): install Google Chrome, or set SPLICE_WEB_BROWSER to a Chrome or ' +
    'Chromium executable.\n  ' + errors.join('\n  '), 3);
}

// Math.random is seeded so a page that uses it still renders the same pixels for the same t.
const SEED_RANDOM = `(() => { let s = 0x5eed87; Math.random = () => { s |= 0; s = s + 0x6D2B79F5 | 0; let t = Math.imul(s ^ s >>> 15, 1 | s);
  t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; })();`;

async function openPage(browser, { url, w = 1920, h = 1080 }) {
  const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  await page.addInitScript(SEED_RANDOM);
  const errs = [];
  page.on('pageerror', e => errs.push(e.message));
  page.on('requestfailed', r => { if (!/favicon/.test(r.url())) errs.push(`request failed ${r.url()}`); });
  try { await page.goto(url, { waitUntil: 'load', timeout: 60000 }); }
  catch (e) { fail(`the page did not load: ${String(e.message).split('\n')[0]}`); }
  try { await page.waitForFunction(() => window.READY === true, null, { timeout: 60000 }); }
  catch { fail('window.READY never became true within 60 s' + (errs.length ? ': ' + errs.join('; ') : '')); }
  if (errs.length) fail('page error: ' + errs.join('; '));
  page.on('pageerror', e => fail('page error while rendering: ' + e.message));
  return page;
}

async function draw(page, t) {
  await page.evaluate(async tt => { const r = window.render(tt); if (r && typeof r.then === 'function') await r; }, t);
}

async function info(page) {
  return page.evaluate(() => ({
    dur: Number(window.DUR), ev: Array.isArray(window.EV) ? window.EV : [], has_texts: typeof window.TEXTS === 'function',
    has_render: typeof window.render === 'function', title: document.title || '',
  }));
}

const { browser, how, exe } = await launch();
try {
  if (cmd === 'probe') {
    out({ ok: true, how, exe, version: browser.version(), playwright_core: require('playwright-core/package.json').version });
  } else {
    if (!opt.url) fail('url is required');
    const page = await openPage(browser, opt);
    const meta = await info(page);
    if (!meta.has_render) fail('the page has no window.render(t)');
    const base = { how, exe, version: browser.version(), playwright_core: require('playwright-core/package.json').version };
    if (cmd === 'info') {
      out({ ...base, ...meta });
    } else if (cmd === 'stills') {
      fs.mkdirSync(opt.out_dir, { recursive: true });
      const files = [];
      for (const t of opt.times) {
        await draw(page, t);
        const f = path.join(opt.out_dir, `t_${Number(t).toFixed(3)}.png`);
        await page.screenshot({ path: f, type: 'png', omitBackground: !!opt.alpha });
        files.push(f);
      }
      out({ ...base, dur: meta.dur, files });
    } else if (cmd === 'frames') {
      const fps = Number(opt.fps || 30);
      if (!(meta.dur > 0)) fail(`window.DUR must be a positive number of seconds (got ${meta.dur})`);
      const total = Math.max(1, Math.round(meta.dur * fps));
      const ff = spawn('ffmpeg', opt.ffmpeg, { stdio: ['pipe', 'ignore', 'pipe'] });
      let ffErr = '', dead = null;
      ff.stderr.on('data', d => { ffErr = (ffErr + d).slice(-2000); });
      const closed = new Promise(r => ff.on('close', r));
      ff.on('error', e => { dead = e.message; });
      ff.stdin.on('error', () => { dead = dead || 'ffmpeg closed its input early'; });
      for (let f = 0; f < total && !dead; f++) {
        await draw(page, f / fps);
        const buf = await page.screenshot({ type: 'png', omitBackground: !!opt.alpha });
        if (!ff.stdin.write(buf)) await Promise.race([new Promise(r => ff.stdin.once('drain', r)), closed]);
      }
      ff.stdin.end();
      const code = await closed;
      if (dead || code !== 0) fail(`ffmpeg failed: ${dead || 'exit ' + code}\n${ffErr}`);
      out({ ...base, dur: meta.dur, frames: total, fps, ev: meta.ev });
    } else if (cmd === 'texts') {
      if (!meta.has_texts) { out({ ...base, dur: meta.dur, no_texts: true, samples: [] }); }
      else {
        const step = Number(opt.step || 0.04), samples = [];
        for (let i = 0; i * step <= meta.dur + 1e-9; i++) {
          const t = +(i * step).toFixed(6);
          await draw(page, t);
          const boxes = await page.evaluate(tt => (window.TEXTS(tt) || []).map(b => ({
            id: String(b.id), text: String(b.text), x0: +b.x0, y0: +b.y0, x1: +b.x1, y1: +b.y1, pass: !!b.pass })), t);
          samples.push({ t, boxes });
        }
        out({ ...base, dur: meta.dur, step, w: opt.w, h: opt.h, samples });
      }
    } else fail(`unknown command ${cmd}`, 2);
  }
} finally {
  await browser.close().catch(() => {});
}
