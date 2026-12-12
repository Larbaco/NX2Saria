require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

const standInWorker = `
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from launcher import build, jobs, net, updater, winsys, worker, worker_update

def hold(root, name, limit=40):
    until = time.monotonic() + limit
    while (Path(root) / name).exists() and time.monotonic() < until:
        time.sleep(0.05)

def install_staged(layout, version, log=None, defer_runtime=False):
    hold(layout.root, 'hold-apply')
    (Path(layout.root) / 'applied.txt').write_text(version)
    (layout.apps / version / 'staged.json').unlink(missing_ok=True)
    return SimpleNamespace(from_app='0.0.1', nonce='a' * 32, from_shell='', to_shell='', python='same')

settle = worker.settle_network

def settle_network(ctx, threads):
    hold(ctx.layout.root, 'hold-exit')
    return settle(ctx, threads)

def continue_job(ctx, lock_state, counts, old):
    return None, jobs.ContinueUpdateJob(ctx, ctx.settings.get('game_dir'), old, '')

def rolled_back_view(ctx):
    version = ctx.settings.get('rolled_back', '')
    return {'version': version, 'current': ctx.version} if version else None

def stand_in(job):
    root = Path(job.ctx.layout.root)
    job.begin('tools_update')
    job.log('tools: the stand-in tools are ready')
    job.finish('tools_update', 'Ready')
    job.begin('lift')
    for done in range(1, 11):
        job.progress('lift', done / 10, f'{done} of 10 functions')
    job.finish('lift')
    job.begin('compile_changed')
    job.progress('compile_changed', 0.4, '12 of 30 files')
    until = time.monotonic() + 60
    while True:
        if job.cancelled() or time.monotonic() > until:
            raise net.Cancelled()
        if (root / 'update-fail').exists():
            raise build.BuildError('the stand-in compiler stopped')
        if (root / 'update-finish').exists():
            break
        time.sleep(0.05)
    job.finish('compile_changed')
    job.finish('swap')
    for sid in ('shaders', 'prompts', 'scan'):
        if job.step(sid) and job.step(sid).state == jobs.PENDING:
            job.skip(sid)

sys.argv = sys.argv[2:]
with (mock.patch.object(worker_update, 'unavailable_reason', lambda layout: ''),
      mock.patch.object(updater, 'install_staged', install_staged),
      mock.patch.object(worker, 'settle_network', settle_network),
      mock.patch.object(worker, 'continue_job', continue_job),
      mock.patch.object(worker, 'rolled_back_view', rolled_back_view),
      mock.patch.object(jobs.ContinueUpdateJob, 'run', stand_in),
      mock.patch.object(jobs.RebuildJob, 'run', stand_in),
      mock.patch.object(jobs.Job, 'eta', lambda self: 130.0),
      mock.patch.object(winsys, 'keep_awake')):
    sys.exit(worker.main(sys.argv[1:]))
`;

const entryScript = `#!/bin/sh
{
  echo start
  for argument in "$@"; do echo "arg=$argument"; done
  echo "ready=\${NX2SARIA_READY_FILE-unset}"
  echo "entry=\${NX2SARIA_ENTRY-unset}"
} >> "$NX2_TEST_ENTRY_RECORD"
`;

const gameScript = `#!/bin/sh
mv logs/nx2saria.log logs/nx2saria.1.log 2>/dev/null
for tick in $(seq 1 300); do test -f window-can-open && break; sleep 0.1; done
printf '%s\\n' '[host] gfx: window gained the focus at synthetic time' > logs/nx2saria.log
for tick in $(seq 1 600); do test -f game-exit && exit 0; sleep 0.1; done
exit 2
`;

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const exists = file => fs.stat(file).then(() => true, () => false);
const read = file => fs.readFile(file, 'utf8').catch(() => '');

async function waitFor(probe, label, limit = 20000) {
  const deadline = Date.now() + limit;
  do {
    const value = await probe();
    if (value) return value;
    await delay(100);
  } while (Date.now() < deadline);
  assert.fail(label);
}

async function prepare(base, name, { settings = {}, staged = true, entryMode = 0o755 } = {}) {
  const dir = path.join(base, name);
  const root = path.join(dir, 'nx2saria');
  const game = path.join(root, 'game');
  await fs.mkdir(path.join(root, 'data', 'logs'), { recursive: true });
  await fs.mkdir(path.join(root, 'app'));
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
  const now = Date.now() / 1000;
  await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({
    game_dir: game, auto_check: false, auto_install: false, hide_while_playing: false, channel: 'preview', last_check: now - 60, last_seen: '999.0.0', telemetry: 'off', ...settings }));
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.mkdir(path.join(game, 'logs'), { recursive: true });
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(game, 'logs', 'nx2saria.log'), '[host] gfx: window gained the focus at synthetic time\n');
  await fs.writeFile(path.join(game, 'ocarina'), gameScript, { mode: 0o755 });
  const entry = path.join(root, 'nx2saria-launcher');
  await fs.writeFile(entry, entryScript, { mode: entryMode });
  const result = { dir, root, game, entry, record: path.join(dir, 'entry-record.txt') };
  if (staged) await stage(result);
  return result;
}

async function stage(scenario, version = '999.0.0') {
  const folder = path.join(scenario.root, 'app', version);
  await fs.mkdir(path.join(folder, 'launcher'), { recursive: true });
  await fs.writeFile(path.join(folder, 'launcher', 'start.pyw'), 'synthetic');
  await fs.writeFile(path.join(folder, 'VERSION'), version);
  await fs.writeFile(path.join(folder, 'staged.json'), JSON.stringify({ version, runtime: '' }));
}

const sizes = [{ width: 1040, height: 720, zoom: 1 }, { width: 720, height: 500, zoom: 1.4 }];
const fullSizes = [{ width: 1280, height: 800, zoom: 1 }, { width: 1040, height: 720, zoom: 1 }];

async function resize(app, page, { width, height, zoom }) {
  const content = await app.evaluate(({ BrowserWindow }, size) => {
    const window = BrowserWindow.getAllWindows()[0];
    window.setSize(size.width, size.height);
    window.webContents.setZoomFactor(size.zoom);
    return window.getContentSize();
  }, { width, height, zoom });
  await page.waitForFunction(([contentWidth, contentHeight, factor]) =>
    Math.abs(innerWidth * factor - contentWidth) <= 2 && Math.abs(innerHeight * factor - contentHeight) <= 2,
  [content[0], content[1], zoom]);
  await page.evaluate(() => document.fonts.ready.then(() => true));
}

async function fits(page, label, region, ...selectors) {
  const measured = await page.evaluate(names => {
    const root = document.documentElement;
    const body = document.querySelector('#view-home .view-body');
    return { scrollHeight: root.scrollHeight, scrollWidth: root.scrollWidth, innerHeight, innerWidth, scrollY, scrollX,
      region: { scrollHeight: body.scrollHeight, clientHeight: body.clientHeight },
      boxes: names.map(name => {
        const element = document.querySelector(name);
        const box = element?.getBoundingClientRect();
        return { name, shown: Boolean(element && element.getClientRects().length), box: box && { left: box.left, top: box.top, right: box.right, bottom: box.bottom } };
      }) };
  }, selectors);
  assert.ok(measured.scrollHeight <= measured.innerHeight, `${label}: document scrolls vertically`);
  assert.ok(measured.scrollWidth <= measured.innerWidth, `${label}: document scrolls horizontally`);
  assert.equal(measured.scrollY + measured.scrollX, 0, `${label}: window scrolled`);
  if (region) {
    assert.ok(measured.region.scrollHeight <= measured.region.clientHeight + 1,
      `${label}: Home content region ${measured.region.scrollHeight} > ${measured.region.clientHeight}`);
  }
  for (const { name, shown, box } of measured.boxes) {
    assert.ok(shown, `${label}: ${name} is not shown`);
    assert.ok(box.left >= 0 && box.top >= 0 && box.right <= measured.innerWidth && box.bottom <= measured.innerHeight,
      `${label}: ${name} ${JSON.stringify(box)} outside ${measured.innerWidth}x${measured.innerHeight}`);
  }
}

async function main() {
  assert.equal(process.platform, 'linux');
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-apply-ui-'));
  const shots = process.env.NX2SARIA_UI_SHOTS;
  if (shots) await fs.mkdir(shots, { recursive: true });
  const stubWorker = path.join(base, 'test-python');
  const apps = [];
  let app;
  let page;
  let scenario;
  const launch = async (next, args = [], env = {}, waitStatus = true) => {
    scenario = next;
    app = await _electron.launch({ args: ['--no-sandbox', '.', ...args], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: scenario.dir, XDG_DATA_HOME: scenario.dir, XDG_CONFIG_HOME: path.join(scenario.dir, 'config'),
        NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none', NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0',
        GSETTINGS_BACKEND: 'memory', NX2SARIA_PYTHON: stubWorker, NX2SARIA_TEST_PYTHON: process.env.NX2SARIA_PYTHON || 'python3',
        NX2SARIA_TEST_APPLYPY: standInWorker, NX2SARIA_ENTRY: scenario.entry, NX2_TEST_ENTRY_RECORD: scenario.record, ...env } });
    apps.push(app);
    page = await app.firstWindow().catch(() => null);
    if (waitStatus) await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 20000 });
    return page;
  };
  const exited = () => new Promise(resolve => {
    const child = app.process();
    if (child.exitCode !== null) resolve(child.exitCode);
    else child.once('exit', code => resolve(code));
  });
  const shot = async name => {
    if (!shots) return;
    for (const size of sizes) {
      await resize(app, page, size);
      await delay(400);
      const encoded = await app.evaluate(async ({ BrowserWindow }) =>
        (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64'));
      await fs.writeFile(path.join(shots, `${name}-${size.width}x${size.height}.png`), Buffer.from(encoded, 'base64'));
    }
    await resize(app, page, sizes[0]);
  };
  const layout = async (label, ...visible) => {
    for (const size of fullSizes) {
      await resize(app, page, size);
      await fits(page, `${label} ${size.width}x${size.height}`, true, '#play', ...visible);
    }
    await resize(app, page, { width: 720, height: 500, zoom: 1.4 });
    await fits(page, `${label} 720x500 z1.4`, false, '#play');
    await page.locator('#update-result').scrollIntoViewIfNeeded();
    await fits(page, `${label} 720x500 z1.4 scrolled`, false, '#play', '#update-result');
    await resize(app, page, sizes[0]);
  };
  const card = () => page.locator('#update-result');
  const electronLog = () => read(path.join(scenario.root, 'data', 'logs', 'launcher-electron.log'));
  const workerLog = () => read(path.join(scenario.root, 'data', 'logs', 'launcher.log'));
  const recorded = async () => (await read(scenario.record)).trim().split('\n').filter(Boolean);
  try {
    await fs.writeFile(stubWorker, '#!/bin/sh\nexec "$NX2SARIA_TEST_PYTHON" -c "$NX2SARIA_TEST_APPLYPY" "$@"\n', { mode: 0o755 });

    scenario = await prepare(base, 'apply', { staged: false });
    await fs.writeFile(path.join(scenario.root, 'hold-apply'), '');
    await fs.writeFile(path.join(scenario.root, 'hold-exit'), '');
    await launch(scenario);
    await card().getByText('Preparando a atualização 999.0.0… · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 10000 });
    assert.equal(await page.locator('#apply-update').isHidden(), true, 'nothing to install while the release is still being prepared');
    await layout('preparing', '#update-result');
    await shot('apply-1-preparing');
    await stage(scenario);
    await card().getByText('Pronta para instalar: 999.0.0 · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 20000 });
    const install = page.getByRole('button', { name: 'Instalar e reiniciar', exact: true });
    assert.equal(await install.isEnabled(), true);
    assert.equal(await install.evaluate(button => button.classList.contains('primary')), true);
    await layout('ready', '#update-result', '#apply-update');
    await shot('apply-2-ready');
    await install.click();
    await card().getByText('Instalando…', { exact: true }).waitFor({ timeout: 5000 });
    assert.equal(await install.isDisabled(), true);
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isDisabled(), true);
    assert.equal(await page.getByRole('button', { name: 'Buscar atualizações', exact: true }).isDisabled(), true);
    await layout('installing', '#update-result', '#apply-update');
    await shot('apply-3-installing');
    const gone = exited();
    await fs.rm(path.join(scenario.root, 'hold-apply'));
    await card().getByText('Reiniciando…', { exact: true }).waitFor({ timeout: 10000 });
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isDisabled(), true);
    assert.equal(await exists(scenario.record), false, 'the new start waits for the worker to leave');
    await layout('restarting', '#update-result', '#apply-update');
    await shot('apply-4-restarting');
    await fs.rm(path.join(scenario.root, 'hold-exit'));
    assert.equal(await gone, 0, 'the window quits after it started the new launcher');
    assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', 'ready=unset', 'entry=unset']);
    assert.equal(await read(path.join(scenario.root, 'applied.txt')), '999.0.0');
    let log = await electronLog();
    assert.match(log, /electron: update apply=on entry=set continue=no instance=\d+/);
    assert.match(log, /electron: update card state=preparing version=999\.0\.0 instance=\d+/);
    assert.match(log, /electron: update card state=ready version=999\.0\.0 instance=\d+/);
    assert.match(log, /electron: update card state=installing version=999\.0\.0 instance=\d+/);
    assert.match(log, /electron: update card state=restarting version=999\.0\.0 instance=\d+/);
    assert.match(log, /electron: update apply requested version=999\.0\.0 result=applied instance=\d+/);
    assert.match(log, /electron: update applied old=0\.0\.1 new=999\.0\.0 worker=exited ms=\d+ instance=\d+/);
    assert.match(log, /electron: update relaunch result=spawned old=0\.0\.1 new=999\.0\.0 instance=\d+/);
    assert.equal((log.match(/electron: update relaunch /g) || []).length, 1);
    assert.doesNotMatch(log, /worker_disconnected/);
    assert.match(await workerLog(), /worker: exit after the update was applied/);

    scenario = await prepare(base, 'game');
    await launch(scenario);
    await card().getByText('Pronta para instalar: 999.0.0 · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 10000 });
    await page.getByRole('button', { name: 'Jogar' }).click();
    await waitFor(async () => /worker: spawn started/.test(await workerLog()), 'the game did not start');
    await fs.writeFile(path.join(scenario.game, 'window-can-open'), '');
    await page.locator('#status').getByText('Jogo em execução', { exact: true }).waitFor({ timeout: 10000 });
    await card().getByText('Pronta para instalar: 999.0.0 · Feche o jogo para instalar · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 5000 });
    assert.equal(await page.locator('#apply-update').isDisabled(), true);
    await layout('game running', '#update-result', '#apply-update');
    await shot('apply-5-game-running');
    assert.deepEqual(await page.evaluate(() => window.launcher.updateApply('999.0.0')), { status: 'game_running' });
    assert.deepEqual(await page.evaluate(() => window.launcher.updateApply('../999')), { status: 'unavailable' });
    assert.deepEqual(await page.evaluate(() => window.launcher.updateApply(999)), { status: 'unavailable' });
    assert.equal(await exists(scenario.record), false);
    assert.equal(await exists(path.join(scenario.root, 'applied.txt')), false);
    await fs.writeFile(path.join(scenario.game, 'game-exit'), '');
    await page.locator('#status').getByText('Fluxo de jogo encerrado', { exact: true }).waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#apply-update').disabled);
    assert.equal(await card().textContent(), 'Pronta para instalar: 999.0.0 · Verificado agora há pouco · Prévia');
    log = await electronLog();
    assert.match(log, /electron: update apply requested version=999\.0\.0 result=game_running instance=\d+/);
    assert.doesNotMatch(log, /relaunch|applied old/);
    assert.equal((log.match(/update card state=ready version=999\.0\.0/g) || []).length, 1, 'one card line per state');
    await app.close();

    scenario = await prepare(base, 'failure', { entryMode: 0o644 });
    await launch(scenario);
    await card().getByText('Pronta para instalar: 999.0.0 · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 10000 });
    await fs.rename(path.join(scenario.root, 'app', '999.0.0'), path.join(scenario.dir, 'held-staged'));
    await page.getByRole('button', { name: 'Instalar e reiniciar', exact: true }).click();
    await card().getByText(/^Pronta para instalar: 999\.0\.0 · Não foi possível instalar: A atualização não está mais pronta\./).waitFor({ timeout: 10000 });
    assert.equal(await page.getByRole('button', { name: 'Instalar e reiniciar', exact: true }).isEnabled(), true);
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isEnabled(), true);
    await layout('install refused', '#update-result', '#apply-update');
    await shot('apply-6-install-failed');
    assert.match(await workerLog(), /update: apply 999\.0\.0 refused: not_staged/);
    assert.match(await electronLog(), /electron: update apply requested version=999\.0\.0 result=not_staged instance=\d+/);
    await fs.rename(path.join(scenario.dir, 'held-staged'), path.join(scenario.root, 'app', '999.0.0'));
    await page.getByRole('button', { name: 'Instalar e reiniciar', exact: true }).click();
    await card().getByText('Não foi possível reiniciar', { exact: true }).waitFor({ timeout: 20000 });
    const retry = page.getByRole('button', { name: 'Tentar reiniciar de novo', exact: true });
    assert.equal(await retry.isVisible(), true);
    assert.equal(await retry.isEnabled(), true);
    assert.equal(await page.getByRole('button', { name: 'Instalar e reiniciar', exact: true }).isHidden(), true);
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isDisabled(), true);
    assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 1, 'the window stays open');
    await layout('restart failed', '#update-result', '#retry-relaunch');
    await shot('apply-7-restart-failed');
    log = await electronLog();
    assert.match(log, /electron: update relaunch result=failed old=0\.0\.1 new=999\.0\.0 reason=(spawn_error|bad_entry) instance=\d+/);
    assert.equal(await exists(scenario.record), false);
    assert.match(await read(path.join(scenario.root, 'data', 'launcher.json')), /"game_dir"/);
    await fs.chmod(scenario.entry, 0o755);
    const leaving = exited();
    await retry.click();
    assert.equal(await leaving, 0);
    assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', 'ready=unset', 'entry=unset']);
    log = await electronLog();
    assert.equal((log.match(/electron: update relaunch result=failed/g) || []).length, 1);
    assert.match(log, /electron: update relaunch result=spawned old=0\.0\.1 new=999\.0\.0 instance=\d+/);

    scenario = await prepare(base, 'auto', { settings: { auto_install: true } });
    const nonce = 'b'.repeat(32);
    await fs.mkdir(path.join(scenario.root, 'data', 'ready'), { recursive: true });
    await launch(scenario, [], { NX2SARIA_READY_FILE: path.join(scenario.root, 'data', 'ready', nonce) }, false);
    assert.equal(await exited(), 0, 'an automatic install relaunches the same way');
    assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', 'ready=unset', 'entry=unset']);
    assert.match(await workerLog(), /update: auto install 999\.0\.0 \(why=startup\)/);
    log = await electronLog();
    assert.match(log, /electron: update applied old=0\.0\.1 new=999\.0\.0 worker=exited ms=\d+ instance=\d+/);
    assert.match(log, /electron: update relaunch result=spawned old=0\.0\.1 new=999\.0\.0 instance=\d+/);
    assert.doesNotMatch(log, /update apply requested/);

    scenario = await prepare(base, 'continue', { staged: false });
    await launch(scenario, ['--continue-update', '0.0.1'], {}, false);
    await page.waitForFunction(() => document.documentElement.dataset.jobTask === 'update', null, { timeout: 15000 });
    await page.locator('#job-title').getByText('Atualizando o NX2Saria', { exact: true }).waitFor();
    await page.locator('#job-steps').getByText('Compilar os arquivos alterados').waitFor({ timeout: 10000 });
    assert.equal(await page.locator('#status').textContent(), 'Concluindo a atualização…');
    assert.equal(await page.locator('#cancel-job').textContent(), 'Cancelar atualização');
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isDisabled(), true, 'no Play while the update job runs');
    assert.equal(await page.getByRole('button', { name: 'Recompilar o jogo' }).isDisabled(), true);
    assert.equal((await page.evaluate(() => window.launcher.play())).error, 'unavailable');
    assert.equal(await page.locator('#update-control').isHidden(), true);
    await shot('apply-8-rebuilding');
    log = await electronLog();
    assert.match(log, /electron: update apply=on entry=set continue=yes instance=\d+/);
    assert.match(log, /electron: update job started from=0\.0\.1 instance=\d+/);
    assert.match(log, /electron: update card state=rebuilding instance=\d+/);
    assert.match(log, /electron: args continue_update=0\.0\.1 rolled_back=absent instance=\d+/);
    assert.match(log, /electron: job view shown task=update steps=\d+ instance=\d+/);
    await fs.writeFile(path.join(scenario.root, 'update-finish'), '');
    await page.locator('#status').getByText('Atualização concluída', { exact: true }).waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#play').disabled);
    assert.equal(await page.locator('#job-card').isHidden(), true);
    assert.equal(await page.locator('#update-control').isVisible(), true);
    log = await electronLog();
    assert.match(log, /electron: update job ended outcome=complete instance=\d+/);
    assert.match(log, /electron: job view ended task=update result=ok /);
    await app.close();

    scenario = await prepare(base, 'continue-failed', { staged: false });
    await launch(scenario, ['--continue-update', '0.0.1'], {}, false);
    await page.waitForFunction(() => document.documentElement.dataset.jobTask === 'update', null, { timeout: 15000 });
    await page.locator('#job-steps').getByText('Compilar os arquivos alterados').waitFor({ timeout: 10000 });
    await fs.writeFile(path.join(scenario.root, 'update-fail'), '');
    await page.locator('#status').getByText('Não foi possível concluir a atualização', { exact: true }).waitFor({ timeout: 20000 });
    assert.match(await page.locator('#detail').textContent(), /Use Recompilar o jogo para terminar a atualização\./);
    assert.equal(await page.locator('#job-outcome').getByText(/Parou em:/).isVisible(), true);
    assert.equal(await page.locator('#retry-job').isEnabled(), true, 'Try Again is the rebuild, enabled after a failed update job');
    await shot('apply-9-update-failed');
    await fs.rm(path.join(scenario.root, 'update-fail'));
    await page.locator('#retry-job').click();
    await page.waitForFunction(() => document.documentElement.dataset.jobTask === 'rebuild', null, { timeout: 10000 });
    await fs.writeFile(path.join(scenario.root, 'update-finish'), '');
    await page.locator('#status').getByText('Recompilação concluída', { exact: true }).waitFor({ timeout: 15000 });
    await app.close();

    scenario = await prepare(base, 'reverted', { staged: false });
    await launch(scenario, ['--rolled-back', '999.0.0']);
    const notice = page.locator('#rolled-back-message');
    await notice.waitFor({ state: 'visible', timeout: 10000 });
    assert.match(await notice.textContent(), /^A versão 999\.0\.0 não iniciou, então o NX2Saria voltou para a /);
    assert.equal(await page.getByRole('button', { name: 'Jogar' }).isEnabled(), true);
    assert.equal(await page.locator('#job-card').isHidden(), true);
    await shot('apply-10-reverted');
    assert.match(await electronLog(), /electron: args continue_update=absent rolled_back=999\.0\.0 instance=\d+/);
    await app.close();

    const steam = ['--play-window', 'mods_build'];
    scenario = await prepare(base, 'steam-auto', { settings: { auto_install: true } });
    await fs.mkdir(path.join(scenario.root, 'data', 'ready'), { recursive: true });
    await launch(scenario, steam, { NX2SARIA_READY_FILE: path.join(scenario.root, 'data', 'ready', 'c'.repeat(32)) }, false);
    assert.equal(await exited(), 0, 'an automatic install relaunches a Play from Steam start too');
    assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', 'arg=--play-window', 'arg=mods_build', 'ready=unset', 'entry=unset']);
    assert.match(await electronLog(), /electron: update relaunch result=spawned old=0\.0\.1 new=999\.0\.0 play_window=mods_build instance=\d+/);
    assert.doesNotMatch(await workerLog(), /worker: spawn started/);

    scenario = await prepare(base, 'steam-continue', { staged: false });
    await launch(scenario, ['--continue-update', '0.0.1', ...steam], {}, false);
    await page.waitForFunction(() => document.documentElement.dataset.jobTask === 'update', null, { timeout: 15000 });
    await waitFor(async () => /electron: play window reason=mods_build /.test(await electronLog()), 'the reason was not taken');
    await delay(1000);
    log = await electronLog();
    assert.match(log, /electron: play window reason=mods_build action=after_update instance=\d+/);
    assert.doesNotMatch(log, /electron: play requested/);
    await fs.writeFile(path.join(scenario.game, 'window-can-open'), '');
    await fs.writeFile(path.join(scenario.root, 'update-finish'), '');
    await page.locator('#status').getByText('Jogo em execução', { exact: true }).waitFor({ timeout: 20000 });
    log = await electronLog();
    assert.match(log, /electron: update job ended outcome=complete instance=\d+/);
    assert.match(log, /electron: play window reason=mods_build action=build_then_play instance=\d+/);
    assert.match(log, /electron: play window outcome=started instance=\d+/);
    assert.ok(log.indexOf('update job ended') < log.indexOf('play requested'));
    assert.equal((log.match(/electron: play requested/g) || []).length, 1);
    await fs.writeFile(path.join(scenario.game, 'game-exit'), '');
    await page.locator('#status').getByText('Fluxo de jogo encerrado', { exact: true }).waitFor({ timeout: 15000 });
    await app.close();

    scenario = await prepare(base, 'steam-continue-failed', { staged: false });
    await launch(scenario, ['--continue-update', '0.0.1', ...steam], {}, false);
    await page.waitForFunction(() => document.documentElement.dataset.jobTask === 'update', null, { timeout: 15000 });
    await waitFor(async () => /action=after_update/.test(await electronLog()), 'the reason was not held');
    await fs.writeFile(path.join(scenario.root, 'update-fail'), '');
    await page.locator('#status').getByText('Não foi possível concluir a atualização', { exact: true }).waitFor({ timeout: 20000 });
    await waitFor(async () => /action=home/.test(await electronLog()), 'the held reason was not closed');
    await delay(500);
    assert.doesNotMatch(await electronLog(), /electron: play requested/);
    await app.close();

    scenario = await prepare(base, 'steam-played');
    await fs.writeFile(path.join(scenario.game, 'window-can-open'), '');
    await launch(scenario, steam, {}, false);
    await page.locator('#status').getByText('Jogo em execução', { exact: true }).waitFor({ timeout: 20000 });
    await fs.writeFile(path.join(scenario.game, 'game-exit'), '');
    await page.locator('#status').getByText('Fluxo de jogo encerrado', { exact: true }).waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#apply-update').disabled);
    let leftNow = exited();
    await page.locator('#apply-update').click();
    assert.equal(await leftNow, 0);
    assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', 'ready=unset', 'entry=unset']);
    assert.doesNotMatch(await electronLog(), /relaunch [^\n]*play_window/);

    for (const [name, byHand, carried] of [['steam-no-game', false, ['arg=--play-window', 'arg=no_game']], ['steam-reselected', true, []]]) {
      scenario = await prepare(base, name);
      await launch(scenario, ['--play-window=no_game']);
      await page.locator('#apply-update').waitFor({ timeout: 10000 });
      if (byHand) {
        await app.evaluate(({ dialog }, selected) => {
          dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [selected] });
        }, scenario.root);
        await page.locator('#select').click();
        await waitFor(async () => /root picked origin=manual/.test(await electronLog()), 'the folder was not picked');
      }
      await page.waitForFunction(() => !document.querySelector('#apply-update').disabled && !document.querySelector('#apply-update').hidden);
      leftNow = exited();
      await page.locator('#apply-update').click();
      assert.equal(await leftNow, 0);
      assert.deepEqual(await recorded(), ['start', 'arg=--continue-update', 'arg=0.0.1', ...carried, 'ready=unset', 'entry=unset'], name);
    }
    console.log('Update apply and relaunch synthetic regressions passed on linux');
  } catch (error) {
    if (scenario) {
      console.error(await electronLog());
      console.error(await workerLog());
    }
    throw error;
  } finally {
    for (const open of apps.reverse()) await open.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
