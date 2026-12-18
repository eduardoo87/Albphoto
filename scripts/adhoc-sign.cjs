// electron-builder afterPack hook: ad-hoc sign the macOS app so Apple Silicon will launch it.
// (A real Developer ID signature + notarisation needs an Apple Developer account; see README.)
const { spawnSync } = require('child_process');
const path = require('path');

exports.default = async function (context) {
  if (context.electronPlatformName !== 'darwin') return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  const r = spawnSync('codesign', ['--force', '--deep', '--sign', '-', app], { stdio: 'inherit' });
  if (r.status !== 0) console.warn('ad-hoc codesign failed (continuing unsigned):', r.status);
  else console.log('ad-hoc signed', app);
};
