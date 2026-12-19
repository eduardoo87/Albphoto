// Electron main process: starts the local Python engine, then opens the UI.
const { app, BrowserWindow, Notification, dialog, ipcMain, shell } = require('electron');
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const net = require('net');
const path = require('path');
const credits = require('./credits.cjs');

let engine = null;
let engineInfo = null;
const isWin = process.platform === 'win32';

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

function enginePaths() {
  if (app.isPackaged) {
    const exe = path.join(process.resourcesPath, 'engine', isWin ? 'albengine.exe' : 'albengine');
    return { cmd: exe, args: [], cwd: path.dirname(exe) };
  }
  const root = path.join(__dirname, '..');
  const venv = isWin ? path.join(root, '.venv', 'Scripts', 'python.exe') : path.join(root, '.venv', 'bin', 'python');
  const py = process.env.ALB_PYTHON || (fs.existsSync(venv) ? venv : isWin ? 'python' : 'python3');
  return { cmd: py, args: ['-m', 'albengine'], cwd: path.join(root, 'engine') };
}

async function waitHealthy(url, token, timeoutMs = 60000, until = (h) => true) {
  const t0 = Date.now();
  let last = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(`${url}/api/health`);
      if (r.ok) { last = await r.json(); if (until(last)) return last; }
    } catch (_) { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  if (last) return last;            // engine is up but the optional condition (models warm) timed out – carry on
  throw new Error('The Albphoto engine did not start. Is the Python environment installed? (see README)');
}

// ---------------------------------------------------------------- splash
let splash = null;
let splashShownAt = 0;
const MIN_SPLASH_MS = 2400;          // let the intro animation play through once
function createSplash() {
  splash = new BrowserWindow({
    width: 600, height: 380, frame: false, transparent: true, resizable: false, movable: true, show: false,
    alwaysOnTop: true, skipTaskbar: true, hasShadow: false, center: true, backgroundColor: '#00000000',
    webPreferences: { preload: path.join(__dirname, 'splash-preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  splash.setMenu && splash.setMenu(null);
  splash.loadFile(path.join(__dirname, 'splash.html'));
  splash.webContents.once('did-finish-load', () => {
    splash.webContents.send('splash-info', { version: app.getVersion(), author: credits.author });
    splash.show();
    splashShownAt = Date.now();
  });
  splash.on('closed', () => { splash = null; });
}
function stage(text, pct, error = false) {
  console.log(`[startup] ${pct ?? ''} ${text}`);
  if (splash && !splash.isDestroyed()) splash.webContents.send('splash-status', { text, pct, error });
}
async function closeSplash() {
  if (!splash || splash.isDestroyed()) return;
  const wait = MIN_SPLASH_MS - (Date.now() - splashShownAt);
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  if (!splash || splash.isDestroyed()) return;
  splash.webContents.send('splash-close');
  await new Promise((r) => setTimeout(r, 380));
  if (splash && !splash.isDestroyed()) splash.destroy();
}

async function startEngine() {
  if (process.env.ALB_ENGINE_URL) {           // attach to an engine you started yourself (npm run engine)
    engineInfo = { url: process.env.ALB_ENGINE_URL, token: process.env.ALB_TOKEN || '' };
    stage('Connecting to the engine…', 40);
    await waitHealthy(engineInfo.url, engineInfo.token);
    return;
  }
  stage('Starting the photo engine…', 12);
  const port = await freePort();
  const token = crypto.randomBytes(16).toString('hex');
  const { cmd, args, cwd } = enginePaths();
  const cache = path.join(app.getPath('userData'), 'cache');
  fs.mkdirSync(cache, { recursive: true });
  engine = spawn(cmd, [...args, '--port', String(port)], {
    cwd,
    env: { ...process.env, ALB_TOKEN: token, ALB_CACHE: cache, ALB_CONFIG: process.env.ALB_CONFIG || path.join(app.getPath('userData'), 'config'), ALB_PROJECTS: process.env.ALB_PROJECTS || '', ALB_LEGACY_PROJECTS: path.join(app.getPath('documents'), 'Albphoto Projects'), PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });
  engine.stdout.on('data', (d) => process.stdout.write(`[engine] ${d}`));
  engine.stderr.on('data', (d) => process.stderr.write(`[engine] ${d}`));
  engine.on('exit', (code) => { if (!app.isQuitting) console.error('engine exited', code); engine = null; });
  engineInfo = { url: `http://127.0.0.1:${port}`, token };
  stage('Starting the photo engine…', 28);
  await waitHealthy(engineInfo.url, token);
  stage('Loading face-detection models…', 62);
  await waitHealthy(engineInfo.url, token, 30000, (h) => h.warm);
}

let mainWin = null;
function createWindow() {
  const win = new BrowserWindow({
    width: 1500, height: 940, minWidth: 1100, minHeight: 700,
    backgroundColor: '#14161a', title: 'Albphoto', show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false },
  });
  if (process.env.ALB_DEV_URL) win.loadURL(process.env.ALB_DEV_URL);
  else win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  if (process.env.ALB_SMOKE_SHOT) win.showInactive();   // hidden windows cannot be captured
  if (process.env.ALB_SMOKE_SHOT) {          // CI / headless self-test: screenshot the UI, report, quit
    win.webContents.once('did-finish-load', async () => {
      await new Promise((r) => setTimeout(r, 2500));
      const status = await win.webContents.executeJavaScript(`document.body.innerText.includes('engine') ? document.querySelector('.hint')?.innerText : 'no engine text'`);
      const img = await win.webContents.capturePage();
      fs.writeFileSync(process.env.ALB_SMOKE_SHOT, img.toPNG());
      console.log('SMOKE status:', status, '| engine:', JSON.stringify(engineInfo && engineInfo.url));
      app.quit();
    });
  }
  mainWin = win;
  win.on('closed', () => { mainWin = null; });
  return win;
}

ipcMain.handle('engine-info', () => engineInfo);
ipcMain.handle('pick-photos', async () => {
  const r = await dialog.showOpenDialog({
    title: 'Import photos', properties: ['openFile', 'multiSelections'],
    filters: [{ name: 'Images', extensions: ['jpg', 'jpeg', 'png', 'tif', 'tiff', 'webp', 'heic', 'heif', 'bmp'] }],
  });
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle('pick-folder', async (_e, title) => {
  const r = await dialog.showOpenDialog({ title: title || 'Choose a folder', properties: ['openDirectory', 'createDirectory'] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('pick-icc', async () => {
  const r = await dialog.showOpenDialog({ title: 'Choose an ICC profile', properties: ['openFile'], filters: [{ name: 'ICC profile', extensions: ['icc', 'icm'] }] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('save-project-path', async (_e, def) => {
  const r = await dialog.showSaveDialog({ title: 'Save project', defaultPath: def || 'My album.albphoto', filters: [{ name: 'Albphoto project', extensions: ['albphoto'] }] });
  return r.canceled ? null : r.filePath;
});
ipcMain.handle('open-project-path', async () => {
  const r = await dialog.showOpenDialog({ title: 'Open project', properties: ['openFile'], filters: [{ name: 'Albphoto project', extensions: ['albphoto', 'json'] }] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('reveal', (_e, p) => shell.showItemInFolder(p));
ipcMain.handle('open-path', (_e, p) => shell.openPath(p));

app.setAboutPanelOptions({ applicationName: 'Albphoto', applicationVersion: app.getVersion(), copyright: `${credits.copyright} · ${credits.license}`, credits: `Created by ${credits.author}. ${credits.license} – free license.` });

app.whenReady().then(async () => {
  createSplash();
  try {
    await startEngine();
    stage('Opening your projects…', 88);
    const win = createWindow();
    await new Promise((resolve) => win.webContents.once('did-finish-load', resolve));
    stage('Ready', 100);
    if (process.env.ALB_SPLASH_SHOTS) {          // CI / headless self-test: capture a few splash frames
      for (const [i, ms] of [400, 1200, 2000].entries()) {
        await new Promise((r) => setTimeout(r, i === 0 ? ms : ms - [400, 1200, 2000][i - 1]));
        if (splash && !splash.isDestroyed()) fs.writeFileSync(`${process.env.ALB_SPLASH_SHOTS}-${i + 1}.png`, (await splash.webContents.capturePage()).toPNG());
      }
    }
    await closeSplash();
    if (!process.env.ALB_SMOKE_SHOT) { win.show(); win.focus(); }
  } catch (e) {
    stage('Could not start', 100, true);
    await new Promise((r) => setTimeout(r, 800));
    dialog.showErrorBox('Albphoto could not start', String(e.message || e));
    app.quit();
  }
});
app.on('before-quit', () => { app.isQuitting = true; if (engine) engine.kill(); });
app.on('window-all-closed', () => app.quit());

// ---- long-running jobs: taskbar / dock progress and a system notification when they finish
ipcMain.handle('job-progress', (_e, frac) => {
  if (mainWin && !mainWin.isDestroyed()) mainWin.setProgressBar(typeof frac === 'number' && frac >= 0 ? Math.min(1, frac) : -1);
});
ipcMain.handle('job-notify', (_e, { title, body }) => {
  const win = mainWin;
  const away = !win || win.isDestroyed() || !win.isFocused();
  if (win && !win.isDestroyed()) win.setProgressBar(-1);
  if (!away) return { shown: false, away: false };          // you are looking at the app: the in-app message is enough
  if (process.platform === 'darwin' && app.dock) app.dock.bounce('informational');
  if (win && !win.isDestroyed() && process.platform !== 'darwin') win.flashFrame(true);   // flashes the taskbar button until you return
  let shown = false;
  if (Notification.isSupported()) {
    const n = new Notification({ title: String(title).slice(0, 120), body: String(body).slice(0, 300), silent: false });
    n.on('click', () => { if (win && !win.isDestroyed()) { if (win.isMinimized()) win.restore(); win.show(); win.focus(); } });
    n.show(); shown = true;
  }
  return { shown, away: true };
});
