// Capture tour screenshots from a demo Cora server (throwaway data) and the
// call prompt page. Usage: electron capture-tour.js <repo> <url> <token> <outDir>
const { app, BrowserWindow, nativeTheme, session } = require('electron');
const fs = require('fs');
const path = require('path');

const [repo, url, token, outDir] = process.argv.slice(-4);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function shot(win, name, rect) {
  const img = await win.webContents.capturePage(rect);
  fs.writeFileSync(path.join(outDir, `${name}.png`), img.toPNG());
  console.log('wrote', name, img.getSize());
}

const js = (win, code) => win.webContents.executeJavaScript(code, true);
const RING = `(() => { const s = document.createElement('style'); s.id = 'tourRing';
  s.textContent = '.tour-ring{outline:3px solid #1c6b57 !important;outline-offset:4px;border-radius:9px}';
  document.head.appendChild(s); })()`;
const ring = (sel) => `(() => { document.querySelectorAll('.tour-ring').forEach(e => e.classList.remove('tour-ring'));
  const el = document.querySelector(${JSON.stringify(sel)}); if (el) el.classList.add('tour-ring'); })()`;

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  nativeTheme.themeSource = 'light';
  await session.defaultSession.cookies.set({ url, name: 'vc_token', value: token, sameSite: 'strict' });
  const win = new BrowserWindow({ width: 1180, height: 760, show: false, webPreferences: { backgroundThrottling: false } });
  await win.loadURL(new URL('v2/', url).href);
  await sleep(2500);
  await js(win, RING);

  // 1. New note on Home
  await js(win, `go('home', { folder: '' })`);
  await sleep(1500);
  await js(win, ring('.home-head [data-rec="start"]'));
  await sleep(300);
  await shot(win, 'new-note', { x: 236, y: 0, width: 944, height: 531 });

  // 3. A meeting's page: who spoke when, and its notes
  await js(win, ring('#__none'));
  await js(win, `go('meeting', { id: '2026-11-12_demo_weekly' })`);
  await sleep(1800);
  await shot(win, 'notes', { x: 236, y: 40, width: 944, height: 531 });

  // 5. Settings > Beta
  await js(win, `go('settings', { panel: 'beta' })`);
  await sleep(1500);
  await js(win, ring('#setBetaName'));
  await sleep(300);
  await shot(win, 'beta-settings', { x: 236, y: 0, width: 944, height: 531 });

  // 2. Call prompt panel (its own page)
  const prompt = new BrowserWindow({ width: 420, height: 64, show: false, frame: false, transparent: true,
    webPreferences: { preload: path.join(repo, 'src', 'preload.js'), contextIsolation: true, sandbox: true } });
  await prompt.loadFile(path.join(repo, 'src', 'ui', 'call-prompt.html'));
  prompt.webContents.send('call-prompt-call', 'Google Meet');
  await sleep(800);
  await shot(prompt, 'call-prompt', undefined);
  app.quit();
}).catch((e) => { console.error(e); app.exit(1); });
