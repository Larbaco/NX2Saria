'use strict';
const fs = require('node:fs');
const path = require('node:path');

const versionText = /^v?\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;

function flavor(platform) {
  return platform === 'win32' ? path.win32 : path.posix;
}

function isFile(file) {
  try {
    return fs.statSync(file).isFile();
  } catch {
    return false;
  }
}

function fromArguments(argv, platform) {
  const kind = flavor(platform);
  for (const value of argv.slice(1)) {
    if (typeof value !== 'string' || !kind.isAbsolute(value) || kind.basename(value) !== 'electron') continue;
    const folder = kind.dirname(value);
    const version = kind.basename(folder);
    const apps = kind.dirname(folder);
    if (kind.basename(apps) === 'app' && versionText.test(version) && version.length <= 64) {
      return { root: kind.dirname(apps), version };
    }
  }
  return null;
}

function fromEnvironment(env, platform) {
  const kind = flavor(platform);
  const root = env.NX2SARIA_LAUNCHER_ROOT;
  if (!root || !kind.isAbsolute(root) || /[\x00-\x1f]/.test(root)) return null;
  let version;
  try {
    version = fs.readFileSync(kind.join(root, 'app', 'current.txt'), 'utf8').trim();
  } catch {
    return null;
  }
  return version && version.length <= 64 && versionText.test(version) ? { root, version } : null;
}

function resolveEntry(argv, env, platform) {
  const found = fromArguments(argv, platform) ?? fromEnvironment(env, platform);
  if (!found) return { error: 'no_app' };
  const kind = flavor(platform);
  const folder = kind.join(found.root, 'app', found.version, 'electron');
  const entry = kind.join(folder, 'main.js');
  if (!isFile(entry) || !isFile(kind.join(folder, 'shell-accepts.txt'))) return { error: 'no_entry' };
  return { entry, folder, version: found.version, root: found.root };
}

module.exports = { resolveEntry };

if (require.main === module) {
  const resolved = resolveEntry(process.argv, process.env, process.platform);
  if (resolved.error) {
    process.stderr.write(`nx2saria shell: ${resolved.error}\n`);
    require('electron').app.exit(78);
  } else {
    require(resolved.entry);
  }
}
