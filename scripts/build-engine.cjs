// Bundles the Python engine into a single self-contained folder (engine-dist/) with PyInstaller.
// Run on each target OS (macOS / Windows): PyInstaller does not cross-compile.
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const isWin = process.platform === 'win32';
const py = process.env.ALB_PYTHON ||
  (fs.existsSync(path.join(root, '.venv', isWin ? 'Scripts/python.exe' : 'bin/python')) ? path.join(root, '.venv', isWin ? 'Scripts/python.exe' : 'bin/python') : (isWin ? 'python' : 'python3'));

function run(cmd, args, opts = {}) {
  console.log('>', cmd, args.join(' '));
  const r = spawnSync(cmd, args, { stdio: 'inherit', cwd: root, ...opts });
  if (r.status !== 0) process.exit(r.status || 1);
}

run(py, ['-m', 'pip', 'install', '--quiet', 'pyinstaller']);
const sep = isWin ? ';' : ':';
const args = [
  '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--name', 'albengine',
  '--distpath', path.join(root, 'engine-dist-tmp'), '--workpath', path.join(root, 'build', 'pyi'), '--specpath', path.join(root, 'build'),
  '--paths', path.join(root, 'engine'),
  '--add-data', `${path.join(root, 'engine', 'albengine', 'models')}${sep}albengine/models`,
  '--collect-all', 'mediapipe', '--collect-submodules', 'uvicorn', '--hidden-import', 'pillow_heif', '--hidden-import', 'img2pdf', '--collect-all', 'onnxruntime', '--collect-submodules', 'reportlab', '--collect-data', 'reportlab',
  path.join(root, 'engine', 'run_engine.py'),
];
run(py, args);
fs.rmSync(path.join(root, 'engine-dist'), { recursive: true, force: true });
fs.renameSync(path.join(root, 'engine-dist-tmp', 'albengine'), path.join(root, 'engine-dist'));
fs.rmSync(path.join(root, 'engine-dist-tmp'), { recursive: true, force: true });
console.log('engine bundled in engine-dist/');
