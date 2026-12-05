const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { resolveEntry } = require('../shell-entry/main.js');

function installation(t, version = '0.30.0') {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-shell-entry-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const folder = path.join(root, 'app', version, 'electron');
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(path.join(folder, 'main.js'), '');
  fs.writeFileSync(path.join(folder, 'shell-accepts.txt'), '1\n');
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), version + '\n');
  return { root, folder, entry: path.join(folder, 'main.js') };
}

test('the entry is the main file of the app folder the wrapper names', t => {
  const { root, folder, entry } = installation(t);
  const resolved = resolveEntry(['/shell/NX2Saria-Electron', folder, '--rolled-back', '0.29.0'], {}, process.platform);
  assert.deepEqual(resolved, { entry, folder, version: '0.30.0', root });
});

test('the entry follows app/current.txt under the launcher root the stub names', t => {
  const { root, entry, folder } = installation(t);
  const resolved = resolveEntry(['/shell/NX2Saria-Electron.exe'], { NX2SARIA_LAUNCHER_ROOT: root }, process.platform);
  assert.deepEqual(resolved, { entry, folder, version: '0.30.0', root });
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.31.0');
  assert.deepEqual(resolveEntry(['x'], { NX2SARIA_LAUNCHER_ROOT: root }, process.platform), { error: 'no_entry' });
});

test('a missing root, a bad version and a folder without its marker files are refused', t => {
  const { root, folder } = installation(t);
  assert.deepEqual(resolveEntry(['x'], {}, process.platform), { error: 'no_app' });
  assert.deepEqual(resolveEntry(['x'], { NX2SARIA_LAUNCHER_ROOT: 'relative' }, process.platform), { error: 'no_app' });
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '../../x');
  assert.deepEqual(resolveEntry(['x'], { NX2SARIA_LAUNCHER_ROOT: root }, process.platform), { error: 'no_app' });
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.30.0');
  fs.unlinkSync(path.join(folder, 'shell-accepts.txt'));
  assert.deepEqual(resolveEntry(['x'], { NX2SARIA_LAUNCHER_ROOT: root }, process.platform), { error: 'no_entry' });
  fs.writeFileSync(path.join(folder, 'shell-accepts.txt'), '1\n');
  fs.unlinkSync(path.join(folder, 'main.js'));
  assert.deepEqual(resolveEntry(['x'], { NX2SARIA_LAUNCHER_ROOT: root }, process.platform), { error: 'no_entry' });
  const stray = path.join(root, 'elsewhere', 'electron');
  assert.deepEqual(resolveEntry(['x', stray], {}, process.platform), { error: 'no_app' });
});

test('the shell entry package names the app so the user data folder stays the same', () => {
  const entry = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'shell-entry', 'package.json'), 'utf8'));
  const app = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
  assert.equal(entry.name, app.name);
  assert.equal(entry.main, 'main.js');
});
