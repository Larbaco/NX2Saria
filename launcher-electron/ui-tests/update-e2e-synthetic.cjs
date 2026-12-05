const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { execFileSync, spawn } = require('node:child_process');
const { createReadStream, openSync, closeSync, readdirSync, readFileSync, readlinkSync } = require('node:fs');
const fs = require('node:fs/promises');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { once } = require('node:events');

const repository = path.resolve(__dirname, '../..');
const electronProject = path.resolve(__dirname, '..');
const OLD = '0.30.0';
const NEW = '0.31.0';
const OLD_SHELL = '0123456789abcdef';
const OLD_RUNTIME = 'synthetic-runtime-old';
const NEW_RUNTIME = 'synthetic-runtime-new';
const ELECTRON_VERSION = require(path.join(electronProject, 'node_modules', 'electron', 'package.json')).version;
const ARCH = process.arch === 'arm64' ? 'arm64' : 'x64';
const SHELL_ARCHIVE = `NX2Saria-shell-linux-${ARCH}-electron${ELECTRON_VERSION}-r1.tar.gz`;
const CONFIRM_MS = Number(process.env.NX2_E2E_CONFIRM_MS || 20000);

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const exists = file => fs.stat(file).then(() => true, () => false);
const read = file => fs.readFile(file, 'utf8').catch(() => '');
const pointer = async file => (await read(file)).trim();

function interpreter() {
  const asked = process.env.NX2SARIA_PYTHON || 'python3.14';
  return execFileSync(asked, ['-I', '-B', '-c',
    'import sys, compression.zstd; assert sys.version_info[:2] == (3, 14); print(sys.executable)'],
  { encoding: 'utf8' }).trim();
}

function python(executable, script, ...args) {
  return execFileSync(executable, ['-I', '-B', '-c', script, ...args], { encoding: 'utf8' });
}

const packScript = `
import sys, tarfile, zipfile
from pathlib import Path
kind, source, target = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
found = sorted(source.rglob('*'))
if kind == 'zip':
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for path in found:
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())
else:
    with tarfile.open(target, 'w:gz', compresslevel=1) as archive:
        for path in found:
            archive.add(path, path.relative_to(source).as_posix(), recursive=False)
`;

async function describe(file) {
  const hash = crypto.createHash('sha256');
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  return { name: path.basename(file), size: (await fs.stat(file)).size, sha256: hash.digest('hex') };
}

async function buildShell(folder) {
  const dist = path.join(electronProject, 'node_modules', 'electron', 'dist');
  const locales = new Set(['en-US.pak', 'pt-BR.pak', 'ru.pak', 'zh-CN.pak']);
  await fs.cp(dist, folder, { recursive: true, verbatimSymlinks: true, filter: source =>
    (path.basename(path.dirname(source)) !== 'locales' || locales.has(path.basename(source))) &&
    path.basename(source) !== 'default_app.asar' });
  await fs.rename(path.join(folder, 'electron'), path.join(folder, 'NX2Saria-Electron'));
  await fs.cp(path.join(electronProject, 'shell-entry'), path.join(folder, 'resources', 'app'), { recursive: true });
  await fs.writeFile(path.join(folder, 'shell.json'),
    JSON.stringify({ electron: ELECTRON_VERSION, platform: 'linux', arch: ARCH, interface: 1 }));
  await fs.writeFile(path.join(folder, 'interface.txt'), '1\n');
}

async function buildApp(folder, version, feedUrl) {
  const filter = source => !['__pycache__', 'xlate', 'bin', 'obj'].includes(path.basename(source));
  for (const part of ['launcher', 'tools']) {
    await fs.cp(path.join(repository, part), path.join(folder, part), { recursive: true, filter });
  }
  await fs.cp(path.join(electronProject, 'dist'), path.join(folder, 'electron'), { recursive: true });
  await fs.writeFile(path.join(folder, 'electron', 'shell-accepts.txt'), '1\n');
  await fs.writeFile(path.join(folder, 'VERSION'), `${version}\n`);
  await fs.writeFile(path.join(folder, 'feed.json'), JSON.stringify({ type: 'url', url: feedUrl }));
  await fs.writeFile(path.join(folder, 'launcher', 'start.pyw'), [
    'import sys',
    'from pathlib import Path',
    'app = Path(__file__).resolve().parents[1]',
    "with open(app.parents[1] / 'data' / 'tk-started.txt', 'a') as record:",
    "    record.write(' '.join([app.name, *sys.argv[1:]]) + '\\n')",
    '',
  ].join('\n'));
}

async function fakeSystemTools(app) {
  await fs.appendFile(path.join(app, 'launcher', 'platform', 'linux.py'), [
    '',
    '',
    "def ensure_toolchain(layout, cancel=None, log=None, version=''):",
    "    log('toolchain: synthetic stand-in, nothing checked or downloaded')",
    '',
  ].join('\n'));
}

async function runtime(folder, executable, id) {
  await fs.mkdir(path.join(folder, 'bin'), { recursive: true });
  await fs.writeFile(path.join(folder, 'bin', 'python3'), `#!/bin/sh\nexec '${executable}' -B "$@"\n`, { mode: 0o755 });
  await fs.writeFile(path.join(folder, 'runtime-id.txt'), `${id}\n`);
}

async function serve(folder, requests) {
  const server = http.createServer(async (request, response) => {
    const name = path.basename(decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname));
    requests.push(name);
    const file = path.join(folder, name);
    const info = await fs.stat(file).catch(() => null);
    if (!info?.isFile()) {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, { 'Content-Length': info.size });
    createReadStream(file).pipe(response);
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return server;
}

function processes(folder) {
  const found = [];
  for (const name of readdirSync('/proc')) {
    if (!/^\d+$/.test(name) || Number(name) === process.pid) continue;
    let command = '';
    let program = '';
    try { command = readFileSync(`/proc/${name}/cmdline`, 'utf8').split('\0').join(' ').trim(); } catch {}
    try { program = readlinkSync(`/proc/${name}/exe`); } catch {}
    if (command.includes(folder) || program.startsWith(folder)) found.push({ pid: Number(name), command });
  }
  return found;
}

function signal(pid, name) {
  try { process.kill(pid, name); } catch {}
}

async function waitFor(probe, label, limit) {
  const deadline = Date.now() + limit;
  do {
    const value = await probe();
    if (value) return value;
    await delay(200);
  } while (Date.now() < deadline);
  assert.fail(`timed out waiting for ${label}`);
}

async function closeWindow(scenario) {
  const shells = path.join(scenario.root, 'shell') + path.sep;
  const mains = processes(scenario.dir).filter(found =>
    found.command.startsWith(shells) && found.command.includes('/NX2Saria-Electron ') && !found.command.includes('--type='));
  assert.equal(mains.length, 1, 'one Electron window is running');
  signal(mains[0].pid, 'SIGTERM');
  const left = () => processes(scenario.dir).map(found => found.command.replaceAll(scenario.dir, '<temp>').slice(0, 200));
  await waitFor(() => !left().length, 'every launcher process to end', 30000)
    .catch(error => assert.fail(`${error.message}: ${JSON.stringify(left())}`));
}

const workerLog = scenario => read(path.join(scenario.root, 'data', 'logs', 'launcher.log'));
const windowLog = scenario => read(path.join(scenario.root, 'data', 'logs', 'launcher-electron.log'));

function saw(scenario, file, pattern, limit = 90000) {
  return waitFor(async () => (await file(scenario)).match(pattern), `${pattern}`, limit);
}

function ordered(text, patterns) {
  let rest = text;
  for (const pattern of patterns) {
    const found = rest.match(pattern);
    assert.ok(found, `missing or out of order: ${pattern}`);
    rest = rest.slice(found.index + found[0].length);
  }
}

function start(scenario) {
  const output = openSync(path.join(scenario.dir, 'output.txt'), 'a');
  const child = spawn(path.join(scenario.root, 'nx2saria-launcher'), [],
    { cwd: scenario.root, env: scenario.env, detached: true, stdio: ['ignore', output, output] });
  closeSync(output);
  child.ended = once(child, 'exit').then(([code]) => code);
  return child;
}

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
  python(shared.python, 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); ' +
    'import appimage_install; appimage_install._write_wrapper(Path(sys.argv[2]))', path.join(repository, 'tools'), root);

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

  const commands = path.join(dir, 'commands');
  await fs.mkdir(commands);
  await fs.writeFile(path.join(commands, 'systemd-inhibit'), '#!/bin/sh\nexec sleep 600\n', { mode: 0o755 });
  const env = {
    PATH: `${commands}:${process.env.PATH}`,
    DISPLAY: process.env.DISPLAY,
    ...(process.env.XAUTHORITY && { XAUTHORITY: process.env.XAUTHORITY }),
    LANG: 'C.UTF-8',
    HOME: path.join(dir, 'home'),
    XDG_DATA_HOME: share,
    XDG_CONFIG_HOME: path.join(dir, 'config'),
    XDG_CACHE_HOME: path.join(dir, 'cache'),
    XDG_RUNTIME_DIR: path.join(dir, 'runtime-dir'),
    XDG_SESSION_TYPE: 'x11',
    DBUS_SESSION_BUS_ADDRESS: 'disabled:',
    NO_AT_BRIDGE: '1',
    GSETTINGS_BACKEND: 'memory',
    NX2SARIA_CONFIRM_MS: String(CONFIRM_MS),
    NX2SARIA_TELEMETRY_URL: 'http://127.0.0.1:1',
    NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0',
    http_proxy: 'http://127.0.0.1:9',
    https_proxy: 'http://127.0.0.1:9',
    no_proxy: '127.0.0.1,localhost',
  };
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
