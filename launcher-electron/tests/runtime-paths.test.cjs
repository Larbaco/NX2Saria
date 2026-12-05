const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { packageKind, runtimePaths } = require('../dist/runtime-paths.js');

test('packaged worker uses the selected installation interpreter and the current app tools', t => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-runtime-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const root = path.join(base, 'installation');
  const resources = path.join(base, 'portable');
  const embedded = path.join(resources, 'python', 'python.exe');
  const python = path.join(root, 'python', 'python.exe');
  const active = path.join(root, 'app', '0.25.0');
  for (const file of [embedded, python, path.join(active, 'VERSION'), path.join(active, 'tools', 'make_game.py')]) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, '');
  }
  const resolve = () => runtimePaths(true, resources, '/unused', { NX2SARIA_PYTHON: embedded }, 'win32', root);
  assert.throws(resolve, { code: 'installation_required' });
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.25.0\n');
  assert.deepEqual(resolve(), { source: resources, sourceKind: 'resources', python, installed: { version: '0.25.0', app: active } });
  fs.writeFileSync(path.join(resources, 'disable-report-sending'), '');
  assert.equal(resolve().suppressReports, true);
  fs.unlinkSync(python);
  assert.throws(resolve, { code: 'runtime_incompatible' });
});

test('development uses an explicit Python override', () => {
  const checkout = path.resolve('repo');
  const r = runtimePaths(false, '/ignored', path.join(checkout, 'launcher-electron', 'dist'), { NX2SARIA_PYTHON: '/python' }, 'linux', '');
  assert.equal(r.source, checkout);
  assert.equal(r.python, '/python');
  assert.equal(r.sourceKind, 'development');
});

test('package kind tells a development checkout, a private test package and a player release apart', t => {
  const resources = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-kind-'));
  t.after(() => fs.rmSync(resources, { recursive: true, force: true }));
  assert.equal(packageKind(false, resources), 'development');
  assert.equal(packageKind(true, resources), 'release');
  fs.writeFileSync(path.join(resources, 'disable-report-sending'), '');
  assert.equal(packageKind(true, resources), 'private');
  assert.equal(packageKind(false, resources), 'development');
  fs.rmSync(path.join(resources, 'disable-report-sending'));
  fs.mkdirSync(path.join(resources, 'disable-report-sending'));
  assert.equal(packageKind(true, resources), 'release');
  assert.equal(packageKind(true, path.join(resources, 'missing')), 'release');
});

test('an app that carries the launcher and declares Electron support supplies the worker code', t => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-runtime-app-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const root = path.join(base, 'installation');
  const resources = path.join(base, 'shell', 'resources');
  const python = path.join(root, 'python', 'bin/python3');
  const active = path.join(root, 'app', '0.31.0');
  for (const file of [python, path.join(active, 'VERSION'), path.join(active, 'tools', 'make_game.py'), path.join(resources, 'launcher', 'worker.py')]) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, '');
  }
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.31.0');
  const resolve = () => runtimePaths(true, resources, '/unused', {}, 'linux', root);
  const resourcesResult = { source: resources, sourceKind: 'resources', python, installed: { version: '0.31.0', app: active } };
  assert.deepEqual(resolve(), resourcesResult);
  fs.mkdirSync(path.join(active, 'launcher'));
  fs.writeFileSync(path.join(active, 'launcher', 'worker.py'), '');
  assert.deepEqual(resolve(), resourcesResult);
  fs.mkdirSync(path.join(active, 'electron'));
  fs.writeFileSync(path.join(active, 'electron', 'shell-accepts.txt'), '1\n');
  assert.deepEqual(resolve(), { ...resourcesResult, source: active, sourceKind: 'app' });
  fs.unlinkSync(path.join(active, 'launcher', 'worker.py'));
  assert.deepEqual(resolve(), resourcesResult);
  fs.writeFileSync(path.join(resources, 'disable-report-sending'), '');
  assert.deepEqual(resolve(), { ...resourcesResult, suppressReports: true });
});
