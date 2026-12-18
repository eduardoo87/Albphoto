// Electron main process: starts the local Python engine, then opens the UI.
const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron');
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const net = require('net');
const path = require('path');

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

async function waitHealthy(url, token, timeoutMs = 60000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(`${url}/api/health`);
      if (r.ok) return await r.json();
    } catch (_) { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error('The Albphoto engine did not start. Is the Python environment installed? (see README)');
}

async function startEngine() {
  if (process.env.ALB_ENGINE_URL) {           // attach to an engine you started yourself (npm run engine)
    engineInfo = { url: process.env.ALB_ENGINE_URL, token: process.env.ALB_TOKEN || '' };
    await waitHealthy(engineInfo.url, engineInfo.token);
    return;
  }
  const port = await freePort();
  const token = crypto.randomBytes(16).toString('hex');
  const { cmd, args, cwd } = enginePaths();
  const cache = path.join(app.getPath('userData'), 'cache');
  fs.mkdirSync(cache, { recursive: true });
  engine = spawn(cmd, [...args, '--port', String(port)], {
    cwd,
    env: { ...process.env, ALB_TOKEN: token, ALB_CACHE: cache, ALB_PROJECTS: process.env.ALB_PROJECTS || path.join(app.getPath('documents'), 'Albphoto Projects'), PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });
  engine.stdout.on('data', (d) => process.stdout.write(`[engine] ${d}`));
  engine.stderr.on('data', (d) => process.stderr.write(`[engine] ${d}`));
  engine.on('exit', (code) => { if (!app.isQuitting) console.error('engine exited', code); engine = null; });
  engineInfo = { url: `http://127.0.0.1:${port}`, token };
  await waitHealthy(engineInfo.url, token);
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1500, height: 940, minWidth: 1100, minHeight: 700,
    backgroundColor: '#14161a', title: 'Albphoto',
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false },
  });
  if (process.env.ALB_DEV_URL) win.loadURL(process.env.ALB_DEV_URL);
  else win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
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

app.whenReady().then(async () => {
  try {
    await startEngine();
    createWindow();
  } catch (e) {
    dialog.showErrorBox('Albphoto could not start', String(e.message || e));
    app.quit();
  }
});
app.on('before-quit', () => { app.isQuitting = true; if (engine) engine.kill(); });
app.on('window-all-closed', () => app.quit());
