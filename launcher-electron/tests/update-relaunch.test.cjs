const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { relaunchEnvironment, relaunchPlan, startEntry, waitForWorkerExit } = require('../dist/update-relaunch.js');

const root = '/home/p/.local/share/nx2saria';
const yes = () => true;

test('the relaunch runs the wrapper of the selected installation with the old version', () => {
  assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root, platform: 'linux', old: '0.30.0', isFile: yes }),
    { ok: true, entry: `${root}/nx2saria-launcher`, args: ['--continue-update', '0.30.0'] });
  assert.deepEqual(relaunchPlan({ entry: `${root}/./nx2saria-launcher`, root: `${root}/`, platform: 'linux', old: 'v0.30.0-rc.1', isFile: yes }),
    { ok: true, entry: `${root}/nx2saria-launcher`, args: ['--continue-update', 'v0.30.0-rc.1'] });
});

test('there is no relaunch without an entry, and none through a path that is not the installation stub', () => {
  assert.deepEqual(relaunchPlan({ entry: undefined, root, platform: 'linux', old: '0.30.0', isFile: yes }), { ok: false, reason: 'no_entry' });
  assert.deepEqual(relaunchPlan({ entry: '', root, platform: 'linux', old: '0.30.0', isFile: yes }), { ok: false, reason: 'no_entry' });
  for (const entry of ['nx2saria-launcher', `${root}/nx2saria-launcher\n`, `${root}/other`, `${root}/NX2SARIA-LAUNCHER`, `${root}/app/nx2saria-launcher`,
    `${root}/../nx2saria/../elsewhere/nx2saria-launcher`, '/usr/bin/nx2saria-launcher', `${root}/data/../nx2saria-launcher-x`, `${root}x/nx2saria-launcher`,
    `/${'a'.repeat(4100)}/nx2saria-launcher`, `${root}/NX2Saria.exe`]) {
    assert.deepEqual(relaunchPlan({ entry, root, platform: 'linux', old: '0.30.0', isFile: yes }), { ok: false, reason: 'bad_entry' }, entry);
  }
  assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root: null, platform: 'linux', old: '0.30.0', isFile: yes }), { ok: false, reason: 'bad_entry' });
  assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root: 'relative', platform: 'linux', old: '0.30.0', isFile: yes }), { ok: false, reason: 'bad_entry' });
  assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root, platform: 'linux', old: '0.30.0', isFile: () => false }), { ok: false, reason: 'bad_entry' });
  assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root, platform: 'darwin', old: '0.30.0', isFile: yes }), { ok: false, reason: 'bad_entry' });
});

test('the old version passed on is checked too', () => {
  for (const old of ['', '--evil', '1 2', '../x', '1'.repeat(65), undefined]) {
    assert.deepEqual(relaunchPlan({ entry: `${root}/nx2saria-launcher`, root, platform: 'linux', old, isFile: yes }), { ok: false, reason: 'bad_version' }, String(old));
  }
});

test('on Windows the stub is NX2Saria.exe or NX2navi.exe in the installation folder, compared without case', () => {
  const folder = 'C:\\Users\\p\\AppData\\Local\\Programs\\NX2Saria';
  const stub = `${folder}\\NX2Saria.exe`;
  assert.deepEqual(relaunchPlan({ entry: stub, root: folder, platform: 'win32', old: '0.30.0', isFile: yes }),
    { ok: true, entry: stub, args: ['--continue-update', '0.30.0'] });
  assert.equal(relaunchPlan({ entry: 'c:\\users\\p\\appdata\\local\\programs\\nx2saria\\nx2navi.EXE', root: folder, platform: 'win32', old: '0.30.0', isFile: yes }).ok, true);
  for (const entry of [`${folder}\\app\\NX2Saria.exe`, `${folder}\\python\\python.exe`, `D:\\NX2Saria\\NX2Saria.exe`, `\\NX2Saria.exe`, 'NX2Saria.exe',
    `${folder}\\NX2Saria.exe.bak`, `${folder}\\..\\NX2Saria\\..\\other\\NX2Saria.exe`]) {
    assert.equal(relaunchPlan({ entry, root: folder, platform: 'win32', old: '0.30.0', isFile: yes }).ok, false, entry);
  }
});

test('the real file check refuses a missing entry and a folder', () => {
  const fs = require('node:fs');
  const os = require('node:os');
  const path = require('node:path');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-relaunch-'));
  try {
    const entry = path.join(dir, 'nx2saria-launcher');
    assert.equal(relaunchPlan({ entry, root: dir, platform: 'linux', old: '0.30.0' }).ok, false);
    fs.mkdirSync(entry);
    assert.equal(relaunchPlan({ entry, root: dir, platform: 'linux', old: '0.30.0' }).ok, false);
    fs.rmdirSync(entry);
    fs.writeFileSync(entry, '#!/bin/sh\n', { mode: 0o755 });
    assert.equal(relaunchPlan({ entry, root: dir, platform: 'linux', old: '0.30.0' }).ok, process.platform === 'linux');
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('the environment of the new start drops the old start\'s marker and entry and keeps the rest', () => {
  const before = { NX2SARIA_READY_FILE: '/x/data/ready/a', NX2SARIA_ENTRY: '/x/nx2saria-launcher', NX2SARIA_CONFIRM_MS: '9000', HOME: '/h' };
  assert.deepEqual(relaunchEnvironment(before), { NX2SARIA_CONFIRM_MS: '9000', HOME: '/h' });
  assert.ok('NX2SARIA_ENTRY' in before);
});

function child() {
  const emitter = new EventEmitter();
  emitter.unrefs = 0;
  emitter.unref = () => { emitter.unrefs++; };
  return emitter;
}

test('the entry starts detached with the arguments and the cleaned environment', async () => {
  const calls = [];
  const spawned = child();
  const result = startEntry({ ok: true, entry: `${root}/nx2saria-launcher`, args: ['--continue-update', '0.30.0'] },
    { NX2SARIA_READY_FILE: 'x', KEEP: '1' }, (command, args, options) => { calls.push({ command, args, options }); queueMicrotask(() => spawned.emit('spawn')); return spawned; });
  assert.equal(await result, 'spawned');
  assert.equal(spawned.unrefs, 1);
  assert.deepEqual(calls.map(call => [call.command, call.args]), [[`${root}/nx2saria-launcher`, ['--continue-update', '0.30.0']]]);
  assert.equal(calls[0].options.detached, true);
  assert.equal(calls[0].options.stdio, 'ignore');
  assert.equal(calls[0].options.cwd, root);
  assert.deepEqual(calls[0].options.env, { KEEP: '1' });
});

test('a spawn that errors, throws or never reports spawning fails the relaunch', async () => {
  const plan = { ok: true, entry: `${root}/nx2saria-launcher`, args: ['--continue-update', '0.30.0'] };
  const failing = child();
  assert.equal(await startEntry(plan, {}, () => { queueMicrotask(() => failing.emit('error')); return failing; }), 'failed');
  assert.equal(failing.unrefs, 0);
  assert.equal(await startEntry(plan, {}, () => { throw new Error('EACCES'); }), 'failed');
});

test('the worker is waited for, then killed when it stays past the limit', async () => {
  let release;
  const slow = { kills: 0, closed: () => new Promise(resolve => { release = resolve; }), kill() { this.kills++; release(); } };
  assert.equal(await waitForWorkerExit(slow, 30), 'killed');
  assert.equal(slow.kills, 1);
  const quick = { kills: 0, closed: () => Promise.resolve(), kill() { this.kills++; } };
  assert.equal(await waitForWorkerExit(quick, 1000), 'exited');
  assert.equal(quick.kills, 0);
});
