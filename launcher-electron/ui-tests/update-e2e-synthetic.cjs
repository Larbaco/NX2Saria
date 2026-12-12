require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const kit = require('./synthetic-install.cjs');

const {
  CONFIRM_MS, ELECTRON_VERSION, ARCH, delay, exists, read, pointer, shellArchiveName, interpreter, python, packScript,
  describe, buildShell, buildApp, fakeSystemTools, runtime, writeStartScript, fakeInhibit,
  isolatedEnvironment, serve, processes, signal, waitFor, closeWindow, workerLog, windowLog, saw, ordered, start,
} = kit;

const OLD = '0.30.0';
const NEW = '0.31.0';
const OLD_SHELL = '0123456789abcdef';
const OLD_RUNTIME = 'synthetic-runtime-old';
const NEW_RUNTIME = 'synthetic-runtime-new';
const SHELL_ARCHIVE = shellArchiveName();

async function prepare(base, name, shared, { broken }) {
  const dir = path.join(base, name);
  const share = path.join(dir, 'share');
  const root = path.join(share, 'nx2saria');
  const game = path.join(root, 'game');
  const feed = path.join(dir, 'feed');
  for (const folder of ['home', 'config', 'cache', 'feed']) await fs.mkdir(path.join(dir, folder), { recursive: true });
  await fs.mkdir(path.join(dir, 'runtime-dir'), { mode: 0o700 });
  const requests = [];
  const server = await serve(feed, requests);
  const feedUrl = `http://127.0.0.1:${server.address().port}/NX2Saria-update-linux.json`;

  await fs.mkdir(path.join(root, 'data'), { recursive: true });
  await buildApp(path.join(root, 'app', OLD), OLD, feedUrl);
  await fs.writeFile(path.join(root, 'app', 'current.txt'), `${OLD}\n`);
  await runtime(path.join(root, 'python'), shared.python, OLD_RUNTIME);
  await fs.mkdir(path.join(root, 'shell'));
  execFileSync('cp', ['-al', shared.shell, path.join(root, 'shell', OLD_SHELL)]);
  await fs.writeFile(path.join(root, 'shell', 'current.txt'), `${OLD_SHELL}\n`);
  await fs.writeFile(path.join(root, 'data', 'launcher-ui.json'), '{"ui":"auto"}\n');
  const settings = { game_dir: game, auto_check: true, auto_install: false, hide_while_playing: false,
    channel: 'stable', telemetry: 'off', telemetry_asked: OLD };
  const settingsFile = path.join(root, 'data', 'launcher.json');
  await fs.writeFile(settingsFile, JSON.stringify(settings));
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.mkdir(path.join(game, 'logs'));
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), JSON.stringify({ kit: OLD, steps: { compile: {} } }));
  await fs.writeFile(path.join(game, 'ocarina'), '#!/bin/sh\nexit 0\n', { mode: 0o755 });
  writeStartScript(shared.python, root);

  const release = path.join(dir, 'release-app');
  await buildApp(release, NEW, feedUrl);
  await fakeSystemTools(release);
  if (broken) {
    await fs.writeFile(path.join(release, 'electron', 'main.js'),
      "'use strict';\nthrow new Error('synthetic: the new launcher does not start');\n");
  }
  python(shared.python, packScript, 'zip', release, path.join(feed, `NX2Saria-${NEW}.zip`));
  const releaseRuntime = path.join(dir, 'release-runtime');
  await runtime(releaseRuntime, shared.python, NEW_RUNTIME);
  python(shared.python, packScript, 'zip', releaseRuntime, path.join(feed, 'NX2Saria-runtime.zip'));
  await fs.link(shared.archive, path.join(feed, SHELL_ARCHIVE));
  const manifest = {
    format: 1,
    version: NEW,
    app: await describe(path.join(feed, `NX2Saria-${NEW}.zip`)),
    runtime: { ...await describe(path.join(feed, 'NX2Saria-runtime.zip')), id: NEW_RUNTIME },
    shell: shared.entry,
    notes: 'Synthetic release',
  };
  await fs.writeFile(path.join(feed, 'NX2Saria-update-linux.json'), JSON.stringify(manifest));

  const env = isolatedEnvironment(dir, share, await fakeInhibit(dir));
  return { name, dir, root, game, env, server, requests, settings, settingsFile };
}

async function stageThenApply(scenario, newShell) {
  const first = start(scenario);
  await saw(scenario, windowLog, /electron: launcher confirmed trial=none result=written/);
  await saw(scenario, workerLog, new RegExp(`background update: ${NEW.replaceAll('.', '\\.')} is staged`), 180000);
  assert.equal(await pointer(path.join(scenario.root, 'app', 'current.txt')), OLD);
  assert.equal(await pointer(path.join(scenario.root, 'shell', 'current.txt')), OLD_SHELL);
  const staged = JSON.parse(await read(path.join(scenario.root, 'app', NEW, 'staged.json')));
  assert.deepEqual(staged.shell, { id: newShell, interface: 1 });
  assert.equal(staged.runtime, NEW_RUNTIME);
  await closeWindow(scenario);
  assert.equal(await first.ended, 0, 'the start script ends with its window');
  await fs.writeFile(scenario.settingsFile, JSON.stringify({
    ...JSON.parse(await read(scenario.settingsFile)), auto_install: true }));
  return start(scenario);
}

async function succeeds(scenario, newShell) {
  const second = await stageThenApply(scenario, newShell);
  assert.equal(await second.ended, 0, 'the start script that applied the update ends with its window');
  await saw(scenario, windowLog, /electron: update job ended outcome=complete/);
  await saw(scenario, workerLog, /wrapper: trial [0-9a-f]{32} confirmed in \d+ ms/);
  const root = scenario.root;
  const worker = await workerLog(scenario);
  const [, nonce] = worker.match(new RegExp(`update: applied ${NEW} .* trial=([0-9a-f]{32})`));
  ordered(worker, [
    new RegExp(`update: shell ${newShell} downloaded \\d+ B sha256 ok`),
    new RegExp(`update: staged ${NEW} app=ok runtime=ok shell=${newShell}`),
    new RegExp(`background update: ${NEW} is staged`),
    /update: start confirmed after \d+ ms, auto_install=on staged=0\.31\.0/,
    new RegExp(`update: auto install ${NEW} \\(why=startup\\)`),
    new RegExp(`activation: trial ${nonce} state=applying app=${OLD}->${NEW} shell=${OLD_SHELL}->${newShell}`),
    new RegExp(`activation: trial ${nonce} state=applied`),
    new RegExp(`update: applied ${NEW} from=${OLD} shell=${OLD_SHELL}->${newShell} python=next trial=${nonce}`),
    /worker: exit after the update was applied/,
    new RegExp(`wrapper: swap runtime done old=python\\.old-\\d+ trial=${nonce}`),
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${NEW} shell=${newShell}`),
  ]);
  ordered(worker, [
    new RegExp(`worker: restart continue_update=${OLD} rolled_back=none lock_wait_ms=\\d+`),
    new RegExp(`worker: update continue from=${OLD} to=${NEW} started`),
    /toolchain: synthetic stand-in/,
  ]);
  assert.match(worker, new RegExp(`wrapper: trial ${nonce} confirmed in \\d+ ms app=${NEW} shell=${newShell}`));
  assert.doesNotMatch(worker, /rolled back|electron start failed|opening Tk/);
  const window = await windowLog(scenario);
  ordered(window, [
    new RegExp(`electron: update applied old=${OLD} new=${NEW} worker=exited`),
    new RegExp(`electron: update relaunch result=spawned old=${OLD} new=${NEW}`),
    new RegExp(`electron: args continue_update=${OLD} rolled_back=absent`),
    new RegExp(`electron: update job started from=${OLD}`),
    /electron: update job ended outcome=complete/,
  ]);
  assert.match(window, /electron: launcher confirmed trial=present result=written/);
  assert.equal(await pointer(path.join(root, 'app', 'current.txt')), NEW);
  assert.equal(await pointer(path.join(root, 'app', 'previous.txt')), OLD);
  assert.equal(await pointer(path.join(root, 'shell', 'current.txt')), newShell);
  assert.equal(await pointer(path.join(root, 'shell', 'previous.txt')), OLD_SHELL);
  assert.equal(await pointer(path.join(root, 'python', 'runtime-id.txt')), NEW_RUNTIME);
  assert.equal(await exists(path.join(root, 'data', 'update-trial.txt')), false);
  assert.equal(await exists(path.join(root, 'python.next')), false);
  assert.equal(await exists(path.join(root, 'app', NEW, 'staged.json')), false);
  assert.equal(await exists(path.join(root, 'shell', 'failed.txt')), false);
}

async function rollsBack(scenario, newShell) {
  const second = await stageThenApply(scenario, newShell);
  assert.equal(await second.ended, 0, 'the start script that applied the update ends with its window');
  await saw(scenario, windowLog, /electron: window notice=rolled_back from=0\.31\.0 to=0\.30\.0 result=saved/,
    CONFIRM_MS + 90000);
  await saw(scenario, workerLog, /wrapper: rolled back[^]*wrapper: electron start confirmed in \d+ ms/);
  const root = scenario.root;
  const worker = await workerLog(scenario);
  const [, nonce] = worker.match(new RegExp(`update: applied ${NEW} .* trial=([0-9a-f]{32})`));
  ordered(worker, [
    new RegExp(`update: applied ${NEW} from=${OLD} shell=${OLD_SHELL}->${newShell} python=next trial=${nonce}`),
    new RegExp(`wrapper: swap runtime done old=python\\.old-\\d+ trial=${nonce}`),
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${NEW} shell=${newShell}`),
    /wrapper: electron start failed reason=(timeout|exit:\d+)/,
    new RegExp(`wrapper: shell ${newShell} marked failed`),
    new RegExp(`wrapper: rolled back reason=\\S+ app=${OLD}<-${NEW}:restored python=restored ` +
      `shell=${OLD_SHELL}<-${newShell}:restored failed=${newShell}`),
    new RegExp(`launcher: start ui=electron reason=selected setting=auto app=${OLD} shell=${OLD_SHELL}`),
  ]);
  ordered(worker, [
    /wrapper: rolled back/,
    new RegExp(`worker: the stub went back from ${NEW} to ${OLD}`),
    new RegExp(`worker: restart continue_update=none rolled_back=${NEW} lock_wait_ms=\\d+`),
  ]);
  assert.doesNotMatch(worker, new RegExp(`wrapper: trial ${nonce} confirmed|opening Tk|worker: update continue`));
  assert.equal(worker.match(/update: applied /g).length, 1);
  await delay(2000);
  const window = await windowLog(scenario);
  assert.match(window, new RegExp(`electron: args continue_update=absent rolled_back=${NEW}`));
  const restored = window.slice(window.lastIndexOf('electron: start '));
  assert.doesNotMatch(restored, /update card state=preparing/, 'the card does not prepare a rolled back version');
  assert.match(await workerLog(scenario), new RegExp(`update: ${NEW} is not prepared again: it was rolled back`));
  assert.equal(await pointer(path.join(root, 'app', 'current.txt')), OLD);
  assert.equal(await exists(path.join(root, 'app', 'previous.txt')), false);
  assert.equal(await pointer(path.join(root, 'shell', 'current.txt')), OLD_SHELL);
  assert.equal(await pointer(path.join(root, 'shell', 'failed.txt')), newShell);
  assert.equal(await pointer(path.join(root, 'python', 'runtime-id.txt')), OLD_RUNTIME);
  assert.equal(await exists(path.join(root, 'data', 'update-trial.txt')), false);
  assert.equal(await exists(path.join(root, 'python.next')), false);
  assert.equal(JSON.parse(await read(scenario.settingsFile)).rolled_back, NEW);
}

const evidence = /update: (staged|auto install|applied|relaunch|job|shell|0\.31\.0 is not)|update card state|activation: trial|wrapper: |launcher: start|worker: (restart|the stub|update continue|exit after|old runtime)|electron: (update (applied|relaunch|job)|args|launcher confirmed|window notice)|toolchain: synthetic/;

async function report(scenario) {
  for (const [name, log] of [['launcher.log', workerLog], ['launcher-electron.log', windowLog]]) {
    console.log(`--- ${scenario.name}: ${name}`);
    for (const line of (await log(scenario)).split('\n')) {
      if (evidence.test(line)) console.log(line.replaceAll(scenario.dir, '<temp>'));
    }
  }
}

async function main() {
  assert.equal(process.platform, 'linux');
  assert.ok(process.env.DISPLAY, 'run under xvfb-run -a');
  const wanted = process.argv.slice(2);
  const scenarios = [['success', succeeds, {}], ['rollback', rollsBack, { broken: true }]]
    .filter(([name]) => !wanted.length || wanted.includes(name));
  assert.ok(scenarios.length, 'scenarios are success and rollback');
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-update-e2e-'));
  const servers = [];
  const began = Date.now();
  try {
    const executable = interpreter();
    const shell = path.join(base, 'shell-source');
    await buildShell(shell);
    const marked = path.join(shell, 'synthetic-release.txt');
    await fs.writeFile(marked, NEW);
    const archive = path.join(base, SHELL_ARCHIVE);
    python(executable, packScript, 'tar', shell, archive);
    await fs.rm(marked);
    const described = await describe(archive);
    const newShell = described.sha256.slice(0, 16);
    const shared = { python: executable, shell, archive, entry: { ...described, id: newShell,
      electron: ELECTRON_VERSION, platform: 'linux', arch: ARCH, interface: 1, format: 'tar.gz' } };
    for (const [name, run, options] of scenarios) {
      const from = Date.now();
      const scenario = await prepare(base, name, shared, options);
      servers.push(scenario.server);
      try {
        await run(scenario, newShell);
        assert.equal(await read(path.join(scenario.root, 'data', 'tk-started.txt')), '', 'Tk never starts');
        assert.ok(scenario.requests.includes(SHELL_ARCHIVE), 'the new shell came from the loopback feed');
        await closeWindow(scenario);
      } catch (error) {
        console.error((await workerLog(scenario)).split('\n').slice(-60).join('\n'));
        console.error((await windowLog(scenario)).split('\n').slice(-40).join('\n'));
        console.error((await read(path.join(scenario.dir, 'output.txt'))).split('\n').slice(-30).join('\n'));
        throw error;
      }
      await report(scenario);
      console.log(`Electron update end to end: ${name} passed in ${Math.round((Date.now() - from) / 1000)} s`);
    }
    console.log(`Electron update end to end: ${scenarios.length} scenarios in ${Math.round((Date.now() - began) / 1000)} s`);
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
