// Single-session CDP Chrome exporter for overlapping Anidoodle-choreographed shot clips.
// Output: renders/cuts/manifest.json + renders/cuts/cut_00.mp4 .. cut_NN.mp4
// Designed for frame-accurate NLE transition compositing via cloud/video_composer.py (MoviePy).
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FPS = +(process.env.FPS || 30);
const CHROME = [
  process.env.CHROME,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/usr/bin/google-chrome',
  '/usr/bin/google-chrome-stable',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
  '/snap/bin/chromium',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
].find((p) => p && fs.existsSync(p));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const MIME = {
  '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json',
  '.otf': 'font/otf', '.ttf': 'font/ttf', '.woff2': 'font/woff2', '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg', '.png': 'image/png', '.jpg': 'image/jpeg',
};

function serve(port = 0) {
  return new Promise((res) => {
    const srv = http.createServer((req, r) => {
      const u = decodeURIComponent(req.url.split('?')[0]);
      const f = path.join(ROOT, u === '/' ? 'index.html' : u);
      if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) {
        r.writeHead(404);
        r.end();
        return;
      }
      r.writeHead(200, { 'Content-Type': MIME[path.extname(f)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
      fs.createReadStream(f).pipe(r);
    });
    srv.listen(port, '127.0.0.1', () => res(srv));
  });
}

async function openPage(port) {
  if (!CHROME) throw new Error('Chrome not found: install Google Chrome or set CHROME=/path/to/chrome');
  const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'fs-cuts-chrome-'));
  const chrome = spawn(CHROME, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${prof}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--window-size=1080,1920',
    '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-gpu-sandbox', ...(process.env.SOFTWARE_GL ? ['--use-angle=swiftshader'] : []),
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding', 'about:blank',
  ], { stdio: 'ignore' });

  let dbg;
  for (let i = 0; i < 200 && !dbg; i++) {
    try { dbg = fs.readFileSync(path.join(prof, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim(); } catch { await sleep(100); }
  }
  if (!dbg) throw new Error('Chrome did not start');
  const r = await fetch(`http://127.0.0.1:${dbg}/json/new?${encodeURIComponent(`http://127.0.0.1:${port}/index.html?capture=1${process.env.QS || ''}`)}`, { method: 'PUT' });
  const target = await r.json();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

  let id = 0;
  const pend = new Map(), logs = [];
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pend.has(m.id)) {
      const p = pend.get(m.id);
      pend.delete(m.id);
      m.error ? p.rej(new Error(m.error.message)) : p.res(m.result);
    } else if (m.method === 'Runtime.exceptionThrown') {
      logs.push('EXCEPTION ' + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    } else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
      logs.push('ERROR ' + m.params.args.map((a) => a.value ?? a.description).join(' '));
    }
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    const i = ++id;
    pend.set(i, { res, rej });
    ws.send(JSON.stringify({ id: i, method, params }));
  });
  const ev = async (expr) => {
    const x = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (x.exceptionDetails) throw new Error(x.exceptionDetails.exception?.description || x.exceptionDetails.text);
    return x.result.value;
  };
  await send('Runtime.enable');
  for (let i = 0; ; i++) {
    const st = await ev('window.OP ? (OP.bootError ? "ERR:" + OP.bootError : OP.ready) : false').catch(() => false);
    if (st === true) break;
    if (typeof st === 'string') throw new Error('boot failed: ' + st + '\n' + logs.join('\n'));
    if (i > 1200) throw new Error('boot timeout\n' + logs.join('\n'));
    await sleep(100);
  }
  const close = () => {
    try { ws.close(); } catch {}
    chrome.kill('SIGKILL');
    setTimeout(() => { try { fs.rmSync(prof, { recursive: true, force: true }); } catch {} }, 300);
  };
  return { ev, logs, close };
}

const jpg = (d) => Buffer.from(d.slice(d.indexOf(',') + 1), 'base64');

async function encodeCutClip(ev, cut, outPath, totalDur) {
  const rs = Math.max(0, Math.round(cut.render_start * FPS) / FPS);
  const re = Math.min(totalDur, Math.round(cut.render_end * FPS) / FPS);
  const nFrames = Math.max(2, Math.round((re - rs) * FPS));
  const ff = spawn('ffmpeg', [
    '-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(FPS), '-i', '-',
    '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', outPath,
  ], { stdio: ['pipe', 'inherit', 'inherit'] });

  const ffExit = new Promise((res, rej) => ff.on('close', (c) => (c === 0 ? res() : rej(new Error(`ffmpeg exited ${c}`)))));
  for (let f = 0; f < nFrames; f++) {
    const t = Math.min(totalDur - 1e-4, Math.max(0, rs + f / FPS));
    const expr = `OP.frameShot ? OP.frameShot(${cut.index}, ${t.toFixed(5)}, 0.94) : OP.frame(${t.toFixed(5)}, 0.94)`;
    const buf = jpg(await ev(expr));
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once('drain', r));
  }
  ff.stdin.end();
  await ffExit;
  return {
    actual_render_start: +rs.toFixed(5),
    actual_render_end: +(rs + nFrames / FPS).toFixed(5),
    rendered_frames: nFrames,
    actual_duration: +(nFrames / FPS).toFixed(5),
  };
}

const cutsDir = path.join(ROOT, 'renders', 'cuts');
fs.mkdirSync(cutsDir, { recursive: true });
const srv = await serve();
const port = srv.address().port;
let P;
try {
  P = await openPage(port);
  const dur = +(await P.ev('OP.duration()'));
  const plan = await P.ev('OP.cutPlan ? OP.cutPlan() : OP.shots().map((s, i, a) => ({ index: i, id: s.id, start: s.at, end: s.end, duration: +(s.end - s.at).toFixed(4), cut_type: i === 0 ? "hook_open" : "whip_slide", direction: i % 2 === 0 ? "left" : "right", handle_pre: i === 0 ? 0 : 0.16, handle_post: i === a.length - 1 ? 0 : 0.20, render_start: Math.max(0, s.at - (i === 0 ? 0 : 0.16)), render_end: Math.min(dur, s.end + (i === a.length - 1 ? 0 : 0.20)) }))');
  const outCuts = [];
  const t0 = Date.now();
  for (const cut of plan) {
    const clipRel = `renders/cuts/cut_${String(cut.index).padStart(2, '0')}.mp4`;
    const meta = await encodeCutClip(P.ev, cut, path.join(ROOT, clipRel), dur);
    outCuts.push({ ...cut, clip_file: clipRel, ...meta });
    process.stdout.write(`[render_cuts] ${cut.id} (${cut.cut_type}, ${meta.rendered_frames}f)\n`);
  }
  const manifest = { fps: FPS, total_duration: +dur.toFixed(5), cuts: outCuts };
  fs.writeFileSync(path.join(cutsDir, 'manifest.json'), JSON.stringify(manifest, null, 2));
  console.log(`renders/cuts/manifest.json: ${outCuts.length} clips, ${dur.toFixed(2)}s (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
} finally {
  if (P) P.close();
  srv.close();
}
