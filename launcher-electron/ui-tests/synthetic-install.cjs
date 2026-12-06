const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { execFileSync, spawn } = require('node:child_process');
const { createReadStream, openSync, closeSync, readdirSync, readFileSync, readlinkSync } = require('node:fs');
const fs = require('node:fs/promises');
const http = require('node:http');
const path = require('node:path');
const { once } = require('node:events');

const repository = path.resolve(__dirname, '../..');
const electronProject = path.resolve(__dirname, '..');
const ELECTRON_VERSION = require(path.join(electronProject, 'node_modules', 'electron', 'package.json')).version;
const ARCH = process.arch === 'arm64' ? 'arm64' : 'x64';
const CONFIRM_MS = Number(process.env.NX2_E2E_CONFIRM_MS || 20000);

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const exists = file => fs.stat(file).then(() => true, () => false);
const read = file => fs.readFile(file, 'utf8').catch(() => '');
const pointer = async file => (await read(file)).trim();

function shellArchiveName(revision = 1) {
  return `NX2Saria-shell-linux-${ARCH}-electron${ELECTRON_VERSION}-r${revision}.tar.gz`;
}

function interpreter(modules = []) {
  const asked = process.env.NX2SARIA_PYTHON || 'python3.14';
  const imports = ['sys', 'compression.zstd', ...modules].join(', ');
  return execFileSync(asked, ['-I', '-B', '-c',
    `import ${imports}; assert sys.version_info[:2] == (3, 14); print(sys.executable)`],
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
  await writeShellMeta(folder);
}

async function writeShellMeta(folder) {
  await fs.writeFile(path.join(folder, 'shell.json'),
    JSON.stringify({ electron: ELECTRON_VERSION, platform: 'linux', arch: ARCH, interface: 1 }));
  await fs.writeFile(path.join(folder, 'interface.txt'), '1\n');
}

async function archiveShell(executable, folder, file) {
  python(executable, packScript, 'tar', folder, file);
  const described = await describe(file);
  const id = described.sha256.slice(0, 16);
  return { id, entry: { ...described, id, electron: ELECTRON_VERSION, platform: 'linux', arch: ARCH, interface: 1,
    format: 'tar.gz' } };
}

async function buildApp(folder, version, feedUrl, { recordTk = true } = {}) {
  const filter = source => !['__pycache__', 'xlate', 'bin', 'obj'].includes(path.basename(source));
  for (const part of ['launcher', 'tools']) {
    await fs.cp(path.join(repository, part), path.join(folder, part), { recursive: true, filter });
  }
  await fs.cp(path.join(electronProject, 'dist'), path.join(folder, 'electron'), { recursive: true });
  await fs.writeFile(path.join(folder, 'electron', 'shell-accepts.txt'), '1\n');
  await fs.writeFile(path.join(folder, 'VERSION'), `${version}\n`);
  await fs.writeFile(path.join(folder, 'feed.json'), JSON.stringify({ type: 'url', url: feedUrl }));
  if (!recordTk) return;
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

function writeStartScript(executable, root) {
  python(executable, 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); ' +
    'import appimage_install; appimage_install._write_wrapper(Path(sys.argv[2]))', path.join(repository, 'tools'), root);
}

async function fakeInhibit(dir) {
  const commands = path.join(dir, 'commands');
  await fs.mkdir(commands);
  await fs.writeFile(path.join(commands, 'systemd-inhibit'), '#!/bin/sh\nexec sleep 600\n', { mode: 0o755 });
  return commands;
}

function isolatedEnvironment(dir, share, commands, extra = {}) {
  return {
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
    PYTHONDONTWRITEBYTECODE: '1',
    NX2SARIA_CONFIRM_MS: String(CONFIRM_MS),
    NX2SARIA_TELEMETRY_URL: 'http://127.0.0.1:1',
    NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0',
    http_proxy: 'http://127.0.0.1:9',
    https_proxy: 'http://127.0.0.1:9',
    no_proxy: '127.0.0.1,localhost',
    ...extra,
  };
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

function start(scenario, args = []) {
  const output = openSync(path.join(scenario.dir, 'output.txt'), 'a');
  const child = spawn(path.join(scenario.root, 'nx2saria-launcher'), args,
    { cwd: scenario.root, env: scenario.env, detached: true, stdio: ['ignore', output, output] });
  closeSync(output);
  child.ended = once(child, 'exit').then(([code]) => code);
  return child;
}

module.exports = {
  CONFIRM_MS, ELECTRON_VERSION, ARCH, repository, electronProject,
  delay, exists, read, pointer, shellArchiveName, interpreter, python, packScript, describe,
  buildShell, writeShellMeta, archiveShell, buildApp, fakeSystemTools, runtime, writeStartScript, fakeInhibit,
  isolatedEnvironment, serve, processes, signal, waitFor, closeWindow, workerLog, windowLog, saw, ordered, start,
};
