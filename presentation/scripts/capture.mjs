// Screenshots of the running site (npm run dev in web/, port 5173) for the presentation video.
// Headless Edge via the Chrome DevTools Protocol, 1440x900. Output: public/shots/*.jpg (kept small: the render runs in tight memory)
// Usage: node scripts/capture.mjs [baseUrl]
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const BASE = process.argv[2] || 'http://localhost:5173';
const OUT = fileURLToPath(new URL('../public/shots/', import.meta.url));
const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const PORT = 9971, W = 1440, H = 900;
mkdirSync(OUT, { recursive: true });

const browser = spawn(EDGE, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--mute-audio', '--autoplay-policy=no-user-gesture-required',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${process.env.TEMP}/seamly-capture`, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let ws;
for (let i = 0; i < 80 && !ws; i++) {
  try {
    const page = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find((t) => t.type === 'page');
    if (page) ws = new WebSocket(page.webSocketDebuggerUrl);
  } catch { /* browser still starting */ }
  if (!ws) await sleep(250);
}
await new Promise((r) => (ws.onopen = r));
let id = 0;
const pending = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending[d.id]) { pending[d.id](d); delete pending[d.id]; } };
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })); });
const js = async (expression) => (await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })).result?.result?.value;
const go = async (path, wait = 2500) => { await send('Page.navigate', { url: BASE + path }); await sleep(wait); };
const shot = async (name, fullPage = false) => {
  const params = { format: 'jpeg', quality: 92 };
  if (fullPage) {
    const h = await js('document.documentElement.scrollHeight');
    Object.assign(params, { captureBeyondViewport: true, clip: { x: 0, y: 0, width: W, height: h, scale: 1 } });
  }
  const r = await send('Page.captureScreenshot', params);
  writeFileSync(OUT + name + '.jpg', Buffer.from(r.result.data, 'base64'));
  console.log('saved', name);
};
const scrollTo = async (sel, block = 'start') => { await js(`document.querySelector('${sel}')?.scrollIntoView({block:'${block}'})`); await sleep(1800); };
const click = (text) => js(`[...document.querySelectorAll('button,a')].find(b => b.textContent.includes(${JSON.stringify(text)}))?.click()`);

await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: 1, mobile: false });

// A demo brand session so /agent and /profil open without the auth API (offline keeps the cached session).
await go('/', 500);
await js(`localStorage.setItem('seamly_token','presentation'); localStorage.setItem('seamly_session', JSON.stringify({id:'10',role:'brand',email:'brand@beachplease.demo',name:'Beach, Please! Festival',company:'Beach, Please! Festival',zone:'RO',niche:'Muzică & Festivaluri',bio:'Cel mai mare festival de hip-hop din Europa, pe plaja din Costinești.'}))`);

await go('/', 3500);
await shot('home-hero');
await scrollTo('#magie', 'center'); await sleep(2500); await shot('home-magie');
await scrollTo('#cum'); await shot('home-steps');
await scrollTo('#functii'); await shot('home-features');
await scrollTo('#campanii'); await shot('home-campaigns');
// Walk the page once so every reveal animation has fired, then take it whole for a scroll-through shot.
for (let y = 0; y < 14000; y += 700) { await js(`scrollTo(0, ${y})`); await sleep(250); }
await js('scrollTo(0,0)'); await sleep(800);
await shot('home-full', true);

await go('/studio', 2500); await shot('studio-upload');
await click('Vezi demo-ul'); await sleep(4500); await shot('studio-processing');
await sleep(11000); await js('document.querySelector("main video")?.play()'); await sleep(2500); await shot('studio-result');

await go('/agent', 2500); await shot('agent-empty');
await click('Brief pentru festivalul Beach'); await sleep(9000); await shot('agent-brief');

await go('/descopera/branduri', 3200); await shot('brands');
await go('/descopera/creatori', 3200); await shot('creators');
await go('/profil', 2500); await shot('profile');
await js(`localStorage.removeItem('seamly_token'); localStorage.removeItem('seamly_session')`);
await go('/login?rol=brand', 2500); await shot('login');

ws.close();
browser.kill();
process.exit(0);
