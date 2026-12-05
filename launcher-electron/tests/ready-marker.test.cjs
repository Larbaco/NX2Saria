const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createConfirmation, readyMarkerPath, writeReadyMarker } = require('../dist/ready-marker.js');

const NONCE = 'a1b2c3d4e5f60718293a4b5c6d7e8f90';

function installation(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-ready-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, 'data', 'ready'), { recursive: true });
  return root;
}

test('the marker path must be absolute, directly inside data/ready and named by 32 hex digits', () => {
  const root = '/home/p/.local/share/nx2saria';
  const good = `${root}/data/ready/${NONCE}`;
  assert.equal(readyMarkerPath(good, root, 'linux'), good);
  for (const bad of [undefined, '', 'data/ready/' + NONCE, `${root}/data/ready/${NONCE.toUpperCase()}`, `${root}/data/ready/${NONCE.slice(1)}`,
    `${root}/data/ready/${NONCE}0`, `${root}/data/ready/${NONCE}.exit`, `${root}/data/${NONCE}`, `${root}/data/ready/sub/${NONCE}`,
    `${root}/data/ready/../ready/x/${NONCE}`, `${root}/data/ready/../../${NONCE}`, `/home/p/.local/share/other/data/ready/${NONCE}`,
    `${root}/data/ready/${NONCE}\n`, `${root}/data/ready`, `${root}/data/ready/`, '/' + 'a'.repeat(4100)]) {
    assert.equal(readyMarkerPath(bad, root, 'linux'), null, String(bad));
  }
  assert.equal(readyMarkerPath(good, 'relative/root', 'linux'), null);
  assert.equal(readyMarkerPath(`${root}/data/ready/../ready/${NONCE}`, root, 'linux'), good);
});

test('on Windows the folder compares without case and with either separator', () => {
  const root = 'C:\\Users\\p\\AppData\\Local\\Programs\\NX2Saria';
  const file = `c:\\users\\p\\appdata\\local\\programs\\nx2saria\\DATA\\Ready\\${NONCE}`;
  assert.equal(readyMarkerPath(file, root, 'win32'), file);
  assert.equal(readyMarkerPath(`${root}/data/ready/${NONCE}`, root, 'win32'), `${root}\\data\\ready\\${NONCE}`);
  assert.equal(readyMarkerPath(`${root}\\data\\ready\\..\\${NONCE}`, root, 'win32'), null);
  assert.equal(readyMarkerPath(`D:\\data\\ready\\${NONCE}`, root, 'win32'), null);
  assert.equal(readyMarkerPath(`\\data\\ready\\${NONCE}`, root, 'win32'), null);
});

test('writing is a rename of a finished temporary file and leaves nothing else behind', t => {
  const root = installation(t);
  const marker = path.join(root, 'data', 'ready', NONCE);
  assert.equal(writeReadyMarker(marker, root, 'ready', process.platform), 'written');
  assert.equal(fs.readFileSync(marker, 'utf8'), 'ready\n');
  assert.deepEqual(fs.readdirSync(path.join(root, 'data', 'ready')), [NONCE]);
  assert.equal(writeReadyMarker(marker, root, 'busy', process.platform), 'busy');
  assert.equal(fs.readFileSync(marker, 'utf8').startsWith('busy'), true);
  assert.deepEqual(fs.readdirSync(path.join(root, 'data', 'ready')), [NONCE]);
});

test('an invalid path writes nothing and a missing folder is a failure without leftovers', t => {
  const root = installation(t);
  const outside = path.join(root, 'data', NONCE);
  assert.equal(writeReadyMarker(outside, root, 'ready', process.platform), 'invalid_path');
  assert.equal(fs.existsSync(outside), false);
  assert.equal(writeReadyMarker(undefined, root, 'ready', process.platform), 'invalid_path');
  fs.rmSync(path.join(root, 'data', 'ready'), { recursive: true });
  assert.equal(writeReadyMarker(path.join(root, 'data', 'ready', NONCE), root, 'ready', process.platform), 'failed');
  assert.deepEqual(fs.readdirSync(path.join(root, 'data')), []);
});

test('a marker that is a folder fails and the temporary file is removed', t => {
  const root = installation(t);
  const marker = path.join(root, 'data', 'ready', NONCE);
  fs.mkdirSync(marker);
  fs.writeFileSync(path.join(marker, 'x'), '');
  assert.equal(writeReadyMarker(marker, root, 'ready', process.platform), 'failed');
  assert.deepEqual(fs.readdirSync(path.join(root, 'data', 'ready')), [NONCE]);
});

function confirmation(t, { env = true } = {}) {
  const root = installation(t);
  const marker = path.join(root, 'data', 'ready', NONCE);
  const lines = [];
  const writes = [];
  const wrapped = (file, folder, content, platform) => {
    const result = writeReadyMarker(file, folder, content, platform);
    writes.push({ content, result, existed: fs.existsSync(marker) });
    return result;
  };
  const watch = createConfirmation({ file: env ? marker : undefined, platform: process.platform, elapsedMs: () => 1234.6, log: line => lines.push(line), write: wrapped });
  return { root, marker, lines, writes, watch };
}

test('nothing is written until the handshake, the shown window and the renderer all happened', t => {
  const orders = [
    ['windowShown', 'rendererReady', 'handshake'],
    ['handshake', 'rendererReady', 'windowShown'],
    ['rendererReady', 'handshake', 'windowShown'],
  ];
  for (const order of orders) {
    const run = confirmation(t);
    assert.equal(run.watch.active, true);
    const step = name => (name === 'handshake' ? run.watch.handshake(run.root, 'ok') : run.watch[name]());
    step(order[0]);
    step(order[1]);
    assert.equal(fs.existsSync(run.marker), false, order.join());
    assert.deepEqual(run.lines, []);
    assert.deepEqual(run.writes, []);
    step(order[2]);
    assert.equal(fs.readFileSync(run.marker, 'utf8'), 'ready\n');
    assert.deepEqual(run.lines, ['confirmed trial=none result=written ms=1235']);
  }
  const lacking = confirmation(t);
  lacking.watch.windowShown();
  lacking.watch.rendererReady();
  assert.equal(fs.existsSync(lacking.marker), false);
  assert.deepEqual(lacking.lines, []);
});

test('a refused handshake writes busy only after the window is ready and a good one replaces it before that', t => {
  const run = confirmation(t);
  run.watch.handshake(run.root, 'busy');
  run.watch.windowShown();
  assert.equal(fs.existsSync(run.marker), false);
  run.watch.rendererReady();
  assert.equal(fs.readFileSync(run.marker, 'utf8').startsWith('busy'), true);
  assert.deepEqual(run.lines, ['confirmed trial=none result=busy ms=1235']);
  const upgraded = confirmation(t);
  upgraded.watch.handshake(upgraded.root, 'busy');
  upgraded.watch.handshake(upgraded.root, 'ok');
  upgraded.watch.windowShown();
  upgraded.watch.rendererReady();
  assert.equal(fs.readFileSync(upgraded.marker, 'utf8'), 'ready\n');
});

test('the marker is written once and a trial journal is reported', t => {
  const run = confirmation(t);
  fs.writeFileSync(path.join(run.root, 'data', 'update-trial.txt'), 'state=applied\n');
  run.watch.handshake(run.root, 'ok');
  run.watch.windowShown();
  run.watch.rendererReady();
  run.watch.handshake(run.root, 'ok');
  run.watch.rendererReady();
  assert.equal(run.writes.length, 1);
  assert.deepEqual(run.lines, ['confirmed trial=present result=written ms=1235']);
});

test('without NX2SARIA_READY_FILE nothing is written or logged', t => {
  const run = confirmation(t, { env: false });
  assert.equal(run.watch.active, false);
  run.watch.handshake(run.root, 'ok');
  run.watch.windowShown();
  run.watch.rendererReady();
  assert.deepEqual(run.writes, []);
  assert.deepEqual(run.lines, []);
  assert.deepEqual(fs.readdirSync(path.join(run.root, 'data', 'ready')), []);
});

test('a path outside the installation is logged as invalid and not written', t => {
  const root = installation(t);
  const other = installation(t);
  const lines = [];
  const watch = createConfirmation({ file: path.join(other, 'data', 'ready', NONCE), platform: process.platform, elapsedMs: () => 5, log: line => lines.push(line) });
  watch.handshake(root, 'ok');
  watch.windowShown();
  watch.rendererReady();
  assert.deepEqual(lines, ['confirmed trial=none result=invalid_path ms=5']);
  assert.deepEqual(fs.readdirSync(path.join(other, 'data', 'ready')), []);
  assert.deepEqual(fs.readdirSync(path.join(root, 'data', 'ready')), []);
});
