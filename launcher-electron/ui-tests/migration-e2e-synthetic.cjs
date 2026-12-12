require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const kit = require('./synthetic-install.cjs');

const {
  CONFIRM_MS, delay, exists, read, pointer, shellArchiveName, interpreter, python, packScript, describe, buildShell,
  writeShellMeta, archiveShell, buildApp, runtime, writeStartScript, fakeInhibit, isolatedEnvironment, serve,
  processes, signal, waitFor, closeWindow, workerLog, windowLog, ordered, start,
} = kit;

const OLD = '0.30.0';
const OLD_RUNTIME = 'synthetic-runtime-old';
const VERSION = OLD.replaceAll('.', '\\.');
const TK_HEADER = /--- NX2Saria launcher [^\n]*started from its menu entry or script/g;
const ELECTRON_HEADER = /--- NX2Saria launcher [^\n]*started by Electron/g;
const OFFER_TRIES = 5;

const count = (text, pattern) => (text.match(pattern) || []).length;

function xdotool(...args) {
  return execFileSync('xdotool', args, {
    encoding: 'utf8',
    env: { DISPLAY: process.env.DISPLAY, ...(process.env.XAUTHORITY && { XAUTHORITY: process.env.XAUTHORITY }) },
  });
}

function tkWindow() {
  try {
    return xdotool('search', '--onlyvisible', '--class', 'NX2Saria').trim().split('\n').filter(Boolean).at(-1) || null;
  } catch {
    return null;
  }
}

async function key(...names) {
  const window = await waitFor(async () => tkWindow(), 'the Tk window', 30000);
  xdotool('windowfocus', window);
  for (const name of names) {
    xdotool('key', '--clearmodifiers', name);
    await delay(300);
  }
}

async function phase(scenario) {
  const from = { worker: (await workerLog(scenario)).length, window: (await windowLog(scenario)).length };
  const self = {
    worker: async () => (await workerLog(scenario)).slice(from.worker),
    window: async () => (await windowLog(scenario)).slice(from.window),
    sawWorker: (pattern, limit = 90000) =>
      waitFor(async () => (await self.worker()).match(pattern), `${pattern}`, limit),
    sawWindow: (pattern, limit = 90000) =>
      waitFor(async () => (await self.window()).match(pattern), `${pattern}`, limit),
  };
  return self;
}

async function closeTk(child) {
  await key('alt+F4');
  const code = await Promise.race([child.ended, delay(15000).then(() => 'still running')]);
  assert.equal(code, 0, 'the Tk window closes and the start script ends with it');
}

async function writeShellFolder(folder, script) {
  await fs.mkdir(folder, { recursive: true });
  await fs.writeFile(path.join(folder, 'NX2Saria-Electron'), script, { mode: 0o755 });
  await writeShellMeta(folder);
}

async function publish(scenario, { entry, archive }) {
  const feed = path.join(scenario.dir, 'feed');
  const link = path.join(feed, entry.name);
  if (!await exists(link)) await fs.link(archive, link);
  const app = await describe(path.join(feed, `NX2Saria-${OLD}.zip`));
  await fs.writeFile(path.join(feed, 'NX2Saria-update-linux.json'),
    JSON.stringify({ format: 1, version: OLD, app, shell: entry, notes: 'Synthetic release of the installed version' }));
  scenario.offered = entry.id;
}

async function prepare(base, name, shared, { shell, brokenEntry }) {
  const dir = path.join(base, name);
  const share = path.join(dir, 'share');
  const root = path.join(share, 'nx2saria');
  const game = path.join(root, 'game');
  for (const folder of ['home', 'config', 'cache', 'feed']) await fs.mkdir(path.join(dir, folder), { recursive: true });
  await fs.mkdir(path.join(dir, 'runtime-dir'), { mode: 0o700 });
  const requests = [];
  const server = await serve(path.join(dir, 'feed'), requests);
  const feedUrl = `http://127.0.0.1:${server.address().port}/NX2Saria-update-linux.json`;

  await fs.mkdir(path.join(root, 'data'), { recursive: true });
  await buildApp(path.join(root, 'app', OLD), OLD, feedUrl, { recordTk: false });
  if (brokenEntry) {
    await fs.writeFile(path.join(root, 'app', OLD, 'electron', 'main.js'),
      "'use strict';\nthrow new Error('synthetic: the new launcher does not start');\n");
  }
  await fs.writeFile(path.join(root, 'app', 'current.txt'), `${OLD}\n`);
  await runtime(path.join(root, 'python'), shared.python, OLD_RUNTIME);
  const settingsFile = path.join(root, 'data', 'launcher.json');
  await fs.writeFile(settingsFile, JSON.stringify({ game_dir: game, auto_check: true, auto_install: false,
    hide_while_playing: false, channel: 'stable', telemetry: 'off', telemetry_asked: OLD, sounds: 'off' }));
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.mkdir(path.join(game, 'logs'));
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), JSON.stringify({ kit: OLD, steps: { compile: {} } }));
  await fs.writeFile(path.join(game, 'ocarina'), '#!/bin/sh\nexit 0\n', { mode: 0o755 });
  writeStartScript(shared.python, root);

  const release = path.join(dir, 'release-app');
  await fs.mkdir(release);
  await fs.writeFile(path.join(release, 'VERSION'), `${OLD}\n`);
  python(shared.python, packScript, 'zip', release, path.join(dir, 'feed', `NX2Saria-${OLD}.zip`));

  const scenario = { name, dir, root, game, server, requests, settingsFile, shell: shared[shell], shared,
    env: isolatedEnvironment(dir, share, await fakeInhibit(dir)) };
  await publish(scenario, shared[shell]);
  return scenario;
}

const files = scenario => ({
  shellPointer: path.join(scenario.root, 'shell', 'current.txt'),
  previous: path.join(scenario.root, 'shell', 'previous.txt'),
  failed: path.join(scenario.root, 'shell', 'failed.txt'),
  health: path.join(scenario.root, 'shell', 'health.json'),
  choice: path.join(scenario.root, 'data', 'launcher-ui.json'),
  journal: path.join(scenario.root, 'data', 'update-trial.txt'),
  app: path.join(scenario.root, 'app', 'current.txt'),
  appPrevious: path.join(scenario.root, 'app', 'previous.txt'),
  runtime: path.join(scenario.root, 'python', 'runtime-id.txt'),
});

async function assertAppAndPythonUntouched(scenario) {
  const f = files(scenario);
  assert.equal(await pointer(f.app), OLD);
  assert.equal(await exists(f.appPrevious), false);
  assert.deepEqual((await fs.readdir(path.join(scenario.root, 'app'))).sort(), [OLD, 'current.txt']);
  assert.equal(await pointer(f.runtime), OLD_RUNTIME);
  const left = (await fs.readdir(scenario.root)).filter(entry => /^python\./.test(entry));
  assert.deepEqual(left, [], 'no runtime was swapped, parked or staged');
}

async function tkOnlyStart(scenario) {
  const id = scenario.shell.id;
  const f = files(scenario);
  assert.equal(await exists(path.join(scenario.root, 'shell')), false, 'the install has no shell');
  assert.equal(await exists(f.choice), false, 'the install has no launcher-ui.json');
  const p = await phase(scenario);
  const child = start(scenario);
  await p.sawWorker(new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=${id} current=yes`),
    180000);
  ordered(await p.worker(), [
    new RegExp(`--- NX2Saria launcher ${VERSION} \\(AppImage install, started from its menu entry or script\\)`),
    new RegExp(`update check: ${VERSION}`),
    new RegExp(`background update: no usable new launcher is installed; looking at the shell of ${VERSION} alone`),
    new RegExp(`update: shell ${id} downloaded \\d+ B sha256 ok`),
    new RegExp(`activation: shell ${id} is current \\(was none\\)`),
    new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=${id} current=yes`),
  ]);
  const worker = await p.worker();
  assert.equal(count(worker, TK_HEADER), 1, 'one Tk window');
  assert.doesNotMatch(worker, /launcher: start|launcher choice|activation: trial|activation: launcher-ui/);
  assert.equal(await pointer(f.shellPointer), id);
  assert.equal(await exists(path.join(scenario.root, 'shell', id, 'interface.txt')), true);
  assert.equal(await exists(f.choice), false, 'adopting the shell does not write launcher-ui.json');
  assert.equal(await exists(f.journal), false, 'adopting the shell arms no trial while the choice is ask');
  assert.equal(await exists(f.health), false);
  assert.equal(await exists(f.previous), false);
  await assertAppAndPythonUntouched(scenario);
  assert.equal(scenario.requests.filter(name => name === scenario.shell.entry.name).length, 1);
  assert.ok(!scenario.requests.includes(`NX2Saria-${OLD}.zip`), 'the app of the same version is not downloaded');
  assert.equal((await p.window()), '', 'Electron never ran');
  await closeTk(child);
}

async function offeredStart(scenario) {
  const id = scenario.shell.id;
  const p = await phase(scenario);
  const child = start(scenario);
  await p.sawWorker(new RegExp(`launcher choice: offering the new launcher shell=${id}`), 60000);
  ordered(await p.worker(), [
    new RegExp(`launcher: start ui=ask reason=setting_ask setting=ask app=${VERSION} shell=${id} interface=1`),
    new RegExp(`launcher choice: started with --offer-electron setting=ask shell=${id}`),
    new RegExp(`launcher choice: offering the new launcher shell=${id}`),
  ]);
  const f = files(scenario);
  assert.equal(await exists(f.choice), false, 'nothing is stored before the answer');
  assert.equal(await exists(f.journal), false);
  return { child, p };
}

async function answer(offer, choice) {
  const pattern = choice === 'try' ? /launcher choice: offer answered try ui=auto/ : /launcher choice: offer answered keep ui=tk/;
  await delay(1500);
  for (let attempt = 0; attempt < OFFER_TRIES; attempt += 1) {
    await key(...(choice === 'try' ? ['Return'] : ['Down', 'Return'])).catch(() => {});
    const seen = await waitFor(async () => (await offer.p.worker()).match(pattern), 'the answer', 3000).catch(() => null);
    if (seen) return;
  }
  assert.fail('the offer did not take the key');
}

async function startedElectron(scenario, offer, streak) {
  const id = scenario.shell.id;
  const f = files(scenario);
  await offer.p.sawWorker(new RegExp(`wrapper: shell ${id} start confirmed=yes streak=${streak}/3`), 90000);
  await offer.p.sawWindow(/electron: launcher confirmed trial=present result=written/, 30000);
  const worker = await offer.p.worker();
  const [, nonce] = worker.match(new RegExp(`activation: trial ([0-9a-f]{32}) state=applied app=${VERSION}->${VERSION} ` +
    `shell=none->${id} python=same from_ui=tk`));
  ordered(worker, [
    /launcher choice: offer answered try ui=auto/,
    new RegExp(`activation: trial ${nonce} state=applied`),
    /activation: launcher-ui.json written ui=auto other_fields=0/,
    /launcher choice: restarting through the start entry/,
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${VERSION} shell=${id} interface=1 ` +
      'confirm_ms=\\d+ streak=0'),
    new RegExp(`wrapper: trial ${nonce} confirmed in \\d+ ms app=${VERSION} shell=${id}`),
    new RegExp(`wrapper: shell ${id} start confirmed=yes streak=1/3`),
  ]);
  assert.doesNotMatch(worker, /rolled back|electron start failed|opening Tk/);
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'auto' });
  assert.equal(await exists(f.journal), false, 'the trial is committed');
  assert.deepEqual(JSON.parse(await read(f.health)), { shell: id, streak: 1 });
  assert.equal(await pointer(f.shellPointer), id);
  assert.equal(await exists(f.failed), false);
  await assertAppAndPythonUntouched(scenario);
  assert.equal(count(worker, TK_HEADER), 1, 'the Tk window of the offer is the only Tk window');
  assert.equal(count(worker, ELECTRON_HEADER), 1, 'one Electron worker');
  await closeWindow(scenario);
  assert.equal(await offer.child.ended, 0, 'the start script ends with the Electron window');
}

async function straightToElectron(scenario) {
  const id = scenario.shell.id;
  const f = files(scenario);
  const p = await phase(scenario);
  const child = start(scenario);
  await p.sawWorker(new RegExp(`wrapper: shell ${id} start confirmed=yes streak=2/3`), 90000);
  ordered(await p.worker(), [
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${VERSION} shell=${id} interface=1 ` +
      'confirm_ms=\\d+ streak=1'),
    /wrapper: electron start confirmed in \d+ ms/,
    new RegExp(`wrapper: shell ${id} start confirmed=yes streak=2/3`),
  ]);
  await p.sawWindow(/electron: launcher confirmed trial=none result=written/, 30000);
  const worker = await p.worker();
  assert.equal(count(worker, TK_HEADER), 0, 'no Tk window');
  assert.doesNotMatch(worker, /launcher choice|--offer-electron|wrapper: trial/);
  assert.deepEqual(JSON.parse(await read(f.health)), { shell: id, streak: 2 });
  await closeWindow(scenario);
  assert.equal(await child.ended, 0);
}

async function adopts(scenario) {
  await tkOnlyStart(scenario);
  const offer = await offeredStart(scenario);
  await answer(offer, 'try');
  await startedElectron(scenario, offer, 1);
  await straightToElectron(scenario);
}

async function failedOnce(scenario) {
  const id = scenario.shell.id;
  const f = files(scenario);
  await tkOnlyStart(scenario);
  const offer = await offeredStart(scenario);
  await answer(offer, 'try');
  const p = offer.p;
  await p.sawWorker(new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=none current=no`),
    CONFIRM_MS + 120000);
  const worker = await p.worker();
  const [, nonce] = worker.match(new RegExp(`activation: trial ([0-9a-f]{32}) state=applied app=${VERSION}->${VERSION} ` +
    `shell=none->${id} python=same from_ui=tk`));
  const [, reason] = worker.match(/wrapper: electron start failed reason=(timeout|exit:\d+) /);
  ordered(worker, [
    /launcher choice: offer answered try ui=auto/,
    new RegExp(`activation: trial ${nonce} state=applied`),
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${VERSION} shell=${id} interface=1`),
    new RegExp(`wrapper: shell ${id} start confirmed=no streak=0/3`),
    new RegExp(`wrapper: electron start failed reason=${reason} shell=${id}`),
    new RegExp(`wrapper: shell ${id} marked failed`),
    new RegExp(`wrapper: trial ${nonce} state=applying`),
    new RegExp(`wrapper: rolled back reason=${reason} app=${VERSION}<-${VERSION}:kept python=kept ` +
      `shell=none<-${id}:restored failed=${id}`),
    new RegExp(`launcher choice: the new launcher did not start; ${VERSION} goes on in this one`),
    new RegExp(`update: shell ${id} not staged: it failed to start before`),
    new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=none current=no`),
  ]);
  assert.doesNotMatch(worker, /wrapper: trial [0-9a-f]{32} confirmed|opening Tk|the previous launcher failed too/);
  assert.equal(count(worker, TK_HEADER), 2, 'the offer window, then the Tk window the revert opened');
  assert.equal((await pointer(f.failed)), id);
  assert.equal(await exists(f.shellPointer), false, 'the shell pointer went back to no shell');
  assert.equal(await exists(f.previous), false);
  assert.equal(await exists(f.journal), false, 'the journal is gone');
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'auto' }, 'the choice stays auto');
  assert.deepEqual(JSON.parse(await read(f.health)), { shell: id, streak: 0 });
  await assertAppAndPythonUntouched(scenario);
  assert.equal(scenario.requests.filter(name => name === scenario.shell.entry.name).length, 1, 'the shell is not fetched again');
  await closeTk(offer.child);
}

async function failsToStart(scenario) {
  const id = scenario.shell.id;
  const f = files(scenario);
  await failedOnce(scenario);
  const later = await phase(scenario);
  const next = start(scenario);
  await later.sawWorker(new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=none current=no`), 90000);
  await delay(2000);
  const text = await later.worker();
  ordered(text, [
    new RegExp(`--- NX2Saria launcher ${VERSION} \\(AppImage install, started from its menu entry or script\\)`),
    new RegExp(`update: shell ${id} not staged: it failed to start before`),
  ]);
  assert.equal(count(text, TK_HEADER), 1, 'the next start opens Tk');
  assert.doesNotMatch(text, /--offer-electron|launcher choice|launcher: start|--rolled-back|activation: trial/);
  assert.equal(await later.window(), '', 'Electron does not start');
  assert.equal(await exists(f.shellPointer), false);
  assert.equal(await pointer(f.failed), id);
  assert.equal(scenario.requests.filter(name => name === scenario.shell.entry.name).length, 1);
  assert.equal(await exists(f.journal), false);
  await closeTk(next);
}

async function keepsTk(scenario) {
  const id = scenario.shell.id;
  const f = files(scenario);
  await tkOnlyStart(scenario);
  const offer = await offeredStart(scenario);
  await answer(offer, 'keep');
  ordered(await offer.p.worker(), [
    /launcher choice: offer answered keep ui=tk/,
    /activation: launcher-ui.json written ui=tk other_fields=0/,
  ]);
  const worker = await offer.p.worker();
  assert.doesNotMatch(worker, /activation: trial|launcher choice: restarting/);
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'tk' });
  assert.equal(await exists(f.journal), false);
  assert.equal(await exists(f.health), false);
  assert.equal(await pointer(f.shellPointer), id, 'the downloaded shell stays where it was adopted');
  await closeTk(offer.child);

  await publish(scenario, scenario.shared.tiny);
  const requested = scenario.requests.length;
  const p = await phase(scenario);
  const child = start(scenario);
  await p.sawWorker(new RegExp(`update check: ${VERSION}`), 90000);
  await delay(4000);
  const text = await p.worker();
  ordered(text, [
    new RegExp(`launcher: start ui=tk reason=setting_tk setting=tk app=${VERSION} shell=${id} interface=\\d+`),
    new RegExp(`--- NX2Saria launcher ${VERSION} \\(AppImage install, started from its menu entry or script\\)`),
    new RegExp(`update check: ${VERSION}`),
  ]);
  assert.equal(count(text, TK_HEADER), 1);
  assert.doesNotMatch(text, /--offer-electron|launcher choice|looking at the shell|shell-only staging|update: shell|activation: trial/);
  assert.equal(await p.window(), '', 'Electron does not start');
  assert.deepEqual(scenario.requests.slice(requested).filter(name => name !== 'NX2Saria-update-linux.json'), [],
    'only the manifest is fetched: no shell, not even the one the release now offers');
  assert.ok(!scenario.requests.includes(scenario.shared.tiny.entry.name));
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'tk' });
  assert.equal(await pointer(f.shellPointer), id);
  assert.equal(await exists(f.journal), false);
  await closeTk(child);
}

async function newShellAfterFailure(scenario) {
  const failed = scenario.shell.id;
  const good = scenario.shared.good;
  const id = good.entry.id;
  const f = files(scenario);
  assert.notEqual(id, failed);
  await failedOnce(scenario);
  await publish(scenario, good);

  const tk = await phase(scenario);
  const first = start(scenario);
  await tk.sawWorker(new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=${id} current=yes`),
    180000);
  await delay(3000);
  const adopted = await tk.worker();
  const [, nonce] = adopted.match(new RegExp(`activation: trial ([0-9a-f]{32}) state=applied app=${VERSION}->${VERSION} ` +
    `shell=none->${id} python=same from_ui=tk`));
  ordered(adopted, [
    new RegExp(`--- NX2Saria launcher ${VERSION} \\(AppImage install, started from its menu entry or script\\)`),
    new RegExp(`update check: ${VERSION}`),
    new RegExp(`background update: no usable new launcher is installed; looking at the shell of ${VERSION} alone`),
    new RegExp(`update: shell ${id} downloaded \\d+ B sha256 ok`),
    new RegExp(`activation: shell ${id} is current \\(was none\\)`),
    new RegExp(`activation: trial ${nonce} state=applied`),
    new RegExp(`background update: shell-only staging of ${VERSION} result=ok shell=${id} current=yes`),
  ]);
  assert.equal(count(adopted, TK_HEADER), 1, 'one Tk window');
  assert.doesNotMatch(adopted, new RegExp(`launcher choice|--offer-electron|launcher: start|wrapper: |not staged|` +
    `update: shell ${failed}|activation: launcher-ui|rolled back`));
  assert.equal(await tk.window(), '', 'Electron does not start while the Tk window is open');
  assert.equal(await pointer(f.shellPointer), id, 'the new shell is current');
  assert.equal(await pointer(f.failed), failed, 'the failed id stays failed');
  assert.match(await read(f.journal), new RegExp(id), 'a trial of the new shell is armed without asking');
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'auto' }, 'the choice is not touched');
  assert.deepEqual(JSON.parse(await read(f.health)), { shell: failed, streak: 0 });
  await assertAppAndPythonUntouched(scenario);
  assert.equal(scenario.requests.filter(name => name === scenario.shared.tiny.entry.name).length, 1,
    'the failed shell is not downloaded again');
  assert.equal(scenario.requests.filter(name => name === good.entry.name).length, 1);
  await closeTk(first);

  const later = await phase(scenario);
  const second = start(scenario);
  await later.sawWorker(new RegExp(`wrapper: shell ${id} start confirmed=yes streak=1/3`), 90000);
  await later.sawWindow(/electron: launcher confirmed trial=present result=written/, 30000);
  const worker = await later.worker();
  ordered(worker, [
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${VERSION} shell=${id} interface=1 ` +
      'confirm_ms=\\d+ streak=0'),
    new RegExp(`wrapper: trial ${nonce} confirmed in \\d+ ms app=${VERSION} shell=${id}`),
    new RegExp(`wrapper: shell ${id} start confirmed=yes streak=1/3`),
  ]);
  assert.equal(count(worker, TK_HEADER), 0, 'no Tk window: the trial starts Electron at once');
  assert.equal(count(worker, ELECTRON_HEADER), 1, 'one Electron worker');
  assert.doesNotMatch(worker, new RegExp(`launcher choice|--offer-electron|rolled back|electron start failed|` +
    `marked failed|opening Tk|update: shell|${failed}`));
  assert.equal(await exists(f.journal), false, 'the trial is committed');
  assert.deepEqual(JSON.parse(await read(f.health)), { shell: id, streak: 1 });
  assert.equal(await pointer(f.shellPointer), id);
  assert.equal(await pointer(f.failed), failed, 'the failed id stays failed after the new shell is confirmed');
  assert.deepEqual(JSON.parse(await read(f.choice)), { ui: 'auto' });
  await assertAppAndPythonUntouched(scenario);
  assert.equal(scenario.requests.filter(name => name === scenario.shared.tiny.entry.name).length, 1);
  assert.equal(scenario.requests.filter(name => name === good.entry.name).length, 1);
  await closeWindow(scenario);
  assert.equal(await second.ended, 0);
}

async function pressUntil(offer, name, pattern) {
  await delay(1500);
  for (let attempt = 0; attempt < OFFER_TRIES; attempt += 1) {
    await key(name).catch(() => {});
    const seen = await waitFor(async () => (await offer.p.worker()).match(pattern), `${pattern}`, 3000).catch(() => null);
    if (seen) return;
  }
  assert.fail(`the offer did not take ${name}`);
}

async function nothingStored(scenario) {
  const f = files(scenario);
  assert.equal(await exists(f.choice), false, 'no launcher-ui.json');
  assert.equal(await exists(f.journal), false, 'no journal');
  assert.equal(await exists(f.health), false);
  assert.equal(await exists(f.failed), false);
  assert.equal(await exists(f.previous), false);
  assert.equal(await pointer(f.shellPointer), scenario.shell.id, 'the adopted shell stays where it was');
  await assertAppAndPythonUntouched(scenario);
}

function offeredOnce(worker, id) {
  assert.equal(count(worker, new RegExp(`launcher choice: started with --offer-electron setting=ask shell=${id}`, 'g')), 1);
  assert.equal(count(worker, new RegExp(`launcher choice: offering the new launcher shell=${id}`, 'g')), 1);
  assert.equal(count(worker, TK_HEADER), 1, 'one Tk window');
  assert.doesNotMatch(worker, /offer answered|activation: trial|activation: launcher-ui|launcher choice: restarting|wrapper: /);
}

async function closedOffer(scenario) {
  const id = scenario.shell.id;
  await tkOnlyStart(scenario);

  const escaped = await offeredStart(scenario);
  await pressUntil(escaped, 'Escape', /launcher choice: offer closed without an answer; it is asked again at the next start/);
  await delay(4000);
  offeredOnce(await escaped.p.worker(), id);
  assert.doesNotMatch(await escaped.p.worker(), /window closed/, 'Tk goes on to home and stays open');
  assert.equal(await escaped.p.window(), '', 'Electron does not start');
  await nothingStored(scenario);
  await closeTk(escaped.child);
  const home = await escaped.p.worker();
  assert.match(home, /window closed by the player on the home screen after/);
  offeredOnce(home, id);

  const closed = await offeredStart(scenario);
  await delay(1500);
  await key('alt+F4');
  assert.equal(await Promise.race([closed.child.ended, delay(15000).then(() => 'still running')]), 0,
    'the start script ends with the window');
  const gone = await closed.p.worker();
  assert.match(gone, /window closed by the player on the try_electron screen after/);
  assert.doesNotMatch(gone, /offer closed without an answer/);
  offeredOnce(gone, id);
  assert.equal(await closed.p.window(), '', 'Electron does not start');
  await nothingStored(scenario);

  const again = await offeredStart(scenario);
  await delay(4000);
  offeredOnce(await again.p.worker(), id);
  await nothingStored(scenario);
  await closeTk(again.child);
  assert.equal(scenario.requests.filter(name => name === scenario.shell.entry.name).length, 1,
    'the shell is fetched once, on the first start');
}

const evidence = new RegExp('--- NX2Saria launcher|update check|background update|update: shell|launcher choice|' +
  'activation: (trial|launcher-ui|shell)|wrapper: |launcher: start|electron: (launcher confirmed|start )');

async function report(scenario) {
  for (const [name, log] of [['launcher.log', workerLog], ['launcher-electron.log', windowLog]]) {
    console.log(`--- ${scenario.name}: ${name}`);
    for (const line of (await log(scenario)).split('\n')) {
      if (evidence.test(line)) console.log(line.replaceAll(scenario.dir, '<temp>').slice(0, 260));
    }
  }
}

async function main() {
  assert.equal(process.platform, 'linux');
  assert.ok(process.env.DISPLAY, 'run under xvfb-run -a');
  execFileSync('xdotool', ['version'], { stdio: 'ignore' });
  const all = [
    ['adopt', adopts, { shell: 'good' }],
    ['broken-shell', failsToStart, { shell: 'tiny' }],
    ['broken-entry', failsToStart, { shell: 'good', brokenEntry: true }],
    ['keep', keepsTk, { shell: 'good' }],
    ['new-shell-after-failure', newShellAfterFailure, { shell: 'tiny' }],
    ['offer-closed', closedOffer, { shell: 'good' }],
  ];
  const wanted = process.argv.slice(2);
  const scenarios = all.filter(([name]) => !wanted.length || wanted.includes(name));
  assert.ok(scenarios.length, `scenarios are ${all.map(([name]) => name).join(', ')}`);
  const base = await fs.mkdtemp(path.join(process.env.TMPDIR || os.tmpdir(), 'nx2-migration-e2e-'));
  const servers = [];
  const began = Date.now();
  try {
    const executable = interpreter(['tkinter', 'numpy']);
    const good = path.join(base, 'shell-source');
    await buildShell(good);
    const tiny = path.join(base, 'shell-tiny');
    await writeShellFolder(tiny, '#!/bin/sh\nexit 3\n');
    const shared = { python: executable,
      good: await archiveShell(executable, good, path.join(base, shellArchiveName(1))),
      tiny: await archiveShell(executable, tiny, path.join(base, shellArchiveName(2))) };
    for (const kind of ['good', 'tiny']) shared[kind].archive = path.join(base, shared[kind].entry.name);
    for (const [name, run, options] of scenarios) {
      const from = Date.now();
      const scenario = await prepare(base, name, shared, options);
      servers.push(scenario.server);
      try {
        await run(scenario);
        assert.equal(processes(scenario.dir).length, 0, 'no launcher process is left');
      } catch (error) {
        console.error((await workerLog(scenario)).split('\n').slice(-70).join('\n'));
        console.error((await windowLog(scenario)).split('\n').slice(-30).join('\n'));
        console.error((await read(path.join(scenario.dir, 'output.txt'))).split('\n').slice(-30).join('\n'));
        throw error;
      }
      await report(scenario);
      console.log(`Electron migration end to end: ${name} passed in ${Math.round((Date.now() - from) / 1000)} s`);
    }
    console.log(`Electron migration end to end: ${scenarios.length} scenarios in ${Math.round((Date.now() - began) / 1000)} s`);
  } finally {
    for (const found of processes(base)) signal(found.pid, 'SIGKILL');
    for (const server of servers) {
      server.closeAllConnections();
      server.close();
    }
    if (process.env.NX2_E2E_KEEP) console.log(`kept ${base}`);
    else await fs.rm(base, { recursive: true, force: true, maxRetries: 5 });
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
