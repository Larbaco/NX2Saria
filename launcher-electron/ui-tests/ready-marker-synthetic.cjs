require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const { randomBytes } = require('node:crypto');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

const repo = path.resolve(__dirname, '../..');
const interpreter = process.env.NX2SARIA_PYTHON || 'python3';
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function waitFor(probe, label, limit = 20000) {
  const deadline = Date.now() + limit;
  do {
    const value = await probe();
    if (value) return value;
    await delay(100);
  } while (Date.now() < deadline);
  assert.fail(label);
}

const nonce = () => randomBytes(16).toString('hex');
const exists = file => fs.stat(file).then(() => true, () => false);
const read = file => fs.readFile(file, 'utf8').catch(() => '');

async function installation(base) {
  const root = path.join(base, 'nx2saria');
  await fs.mkdir(path.join(root, 'data', 'logs'), { recursive: true });
  await fs.mkdir(path.join(root, 'app'), { recursive: true });
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.25.0');
  const game = path.join(root, 'game');
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');
  await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, telemetry: 'off', game_dir: game }));
  await fs.writeFile(path.join(base, 'slow-python'), `#!/bin/sh\nsleep "\${NX2_TEST_WORKER_DELAY:-0}"\nexec "${interpreter}" "$@"\n`, { mode: 0o755 });
  return root;
}

function launch(base, env, args = []) {
  return _electron.launch({ args: ['--no-sandbox', '.', ...args], cwd: path.resolve(__dirname, '..'),
    env: { ...process.env, HOME: base, XDG_DATA_HOME: base, XDG_CONFIG_HOME: path.join(base, 'config'),
      GSETTINGS_BACKEND: 'memory', NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TEST_NO_UFFD: '6.1',
      NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', NX2SARIA_TELEMETRY_URL: 'none',
      PYTHONPATH: [repo, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
      NX2SARIA_PYTHON: path.join(base, 'slow-python'), ...env } });
}

async function main() {
  assert.equal(process.platform, 'linux');
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-ready-ui-'));
  const root = await installation(base);
  const ready = path.join(root, 'data', 'ready');
  const logOf = () => read(path.join(root, 'data', 'logs', 'launcher-electron.log'));
  const apps = [];
  const start = async (env, args) => {
    const app = await launch(base, env, args);
    apps.push(app);
    return app;
  };
  try {
    await fs.mkdir(ready, { recursive: true });

    const first = nonce();
    const marker = path.join(ready, first);
    const slow = await start({ NX2SARIA_READY_FILE: marker, NX2_TEST_WORKER_DELAY: '4' },
      ['--continue-update', '0.24.0', '--rolled-back', '9.0.0', '--offer-electron']);
    const page = await slow.firstWindow();
    await waitFor(() => slow.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.isVisible() === true), 'the window did not show');
    await delay(2000);
    assert.equal(await exists(marker), false, 'the marker must wait for the worker handshake');
    await waitFor(() => exists(marker), 'no marker after the handshake', 30000);
    assert.equal(await read(marker), 'ready\n');
    assert.deepEqual((await fs.readdir(ready)).sort(), [first]);
    await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    let log = await logOf();
    assert.match(log, /electron: launcher source=development instance=\d+/);
    assert.match(log, /electron: launcher confirmed trial=none result=written ms=\d+ instance=\d+/);
    assert.match(log, /electron: args continue_update=0\.24\.0 rolled_back=9\.0\.0 instance=\d+/);
    assert.doesNotMatch(log, /offer/);
    const workerLog = await read(path.join(root, 'data', 'logs', 'launcher.log'));
    assert.match(workerLog, /worker: started/);

    const second = nonce();
    const busyMarker = path.join(ready, second);
    const busy = await start({ NX2SARIA_READY_FILE: busyMarker, NX2_TEST_WORKER_DELAY: '0' });
    await waitFor(() => exists(busyMarker), 'a refused second start must still write its marker', 30000);
    assert.equal((await read(busyMarker)).startsWith('busy'), true);
    assert.match(await logOf(), /electron: launcher confirmed trial=none result=busy ms=\d+ instance=\d+/);
    await busy.close();
    await slow.close();

    await fs.writeFile(path.join(root, 'data', 'update-trial.txt'), 'state=applied\nnonce=' + nonce() + '\n');
    const third = nonce();
    const trialMarker = path.join(ready, third);
    const trial = await start({ NX2SARIA_READY_FILE: trialMarker, NX2_TEST_WORKER_DELAY: '0' });
    await waitFor(() => exists(trialMarker), 'no marker during a trial', 30000);
    assert.equal(await read(trialMarker), 'ready\n');
    assert.match(await logOf(), /electron: launcher confirmed trial=present result=written ms=\d+ instance=\d+/);
    await trial.close();

    const outside = path.join(root, 'data', 'elsewhere');
    await fs.mkdir(outside, { recursive: true });
    const stray = path.join(outside, nonce());
    const invalid = await start({ NX2SARIA_READY_FILE: stray, NX2_TEST_WORKER_DELAY: '0' });
    const invalidPage = await invalid.firstWindow();
    await invalidPage.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    await waitFor(async () => /result=invalid_path/.test(await logOf()), 'no invalid_path line');
    assert.equal(await exists(stray), false);
    assert.deepEqual(await fs.readdir(outside), []);
    await invalid.close();

    const plain = await start({ NX2_TEST_WORKER_DELAY: '0' });
    const plainPage = await plain.firstWindow();
    await plainPage.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    await plain.close();
    assert.equal((await logOf()).match(/electron: launcher confirmed/g).length, 4);
    assert.deepEqual((await fs.readdir(ready)).sort(), [first, second, third].sort());
    console.log('Startup confirmation synthetic regressions passed on linux');
  } catch (error) {
    console.error(await logOf());
    throw error;
  } finally {
    for (const app of apps.reverse()) await app.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true });
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
