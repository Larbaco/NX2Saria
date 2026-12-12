require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

const standInRebuild = `
import os
import runpy
import sys
import time
from pathlib import Path
from unittest import mock
from launcher import build, jobs, net, winsys

def wait_for(job, name):
    release = Path(job.game_dir).parent / name
    until = time.monotonic() + 60
    while not release.exists():
        if job.cancelled() or time.monotonic() > until:
            raise net.Cancelled()
        time.sleep(0.05)

def rebuild(job):
    base = Path(job.game_dir).parent
    attempts = base / 'attempts'
    first = not attempts.exists()
    attempts.write_text('1')
    job.begin('tools_update')
    job.log('tools: the stand-in tools are ready')
    job.finish('tools_update', 'Ready')
    job.begin('lift')
    for done in range(1, 11):
        job.progress('lift', done / 10, f'{done} of 10 functions')
    job.finish('lift')
    job.begin('compile_changed')
    job.log('compile: reading ' + os.path.expanduser('~') + '/synthetic/source.c')
    job.log('compile: 12 of 30 files')
    job.progress('compile_changed', 0.4, '12 of 30 files')
    if first:
        wait_for(job, 'fail')
        raise build.BuildError('the stand-in compiler stopped')
    wait_for(job, 'finish')
    job.finish('compile_changed')
    job.finish('swap')
    for sid in ('shaders', 'prompts', 'scan'):
        if job.step(sid) and job.step(sid).state == jobs.PENDING:
            job.skip(sid)

sys.argv = sys.argv[2:]
with (mock.patch.object(jobs.RebuildJob, 'run', rebuild),
      mock.patch.object(jobs.Job, 'eta', lambda self: 130.0),
      mock.patch.object(winsys, 'keep_awake')):
    runpy.run_module('launcher.worker', run_name='__main__')
`;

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

async function capture(app, file) {
  const encoded = await app.evaluate(async ({ BrowserWindow }) =>
    (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64'));
  await fs.writeFile(file, Buffer.from(encoded, 'base64'));
}

async function fits(page, label, ...selectors) {
  const measured = await page.evaluate(names => {
    const root = document.documentElement;
    return { scrollHeight: root.scrollHeight, scrollWidth: root.scrollWidth, innerHeight, innerWidth, scrollY, scrollX,
      boxes: names.map(name => {
        const element = document.querySelector(name);
        const box = element?.getBoundingClientRect();
        return { name, shown: Boolean(element && element.getClientRects().length), box: box && { left: box.left, top: box.top, right: box.right, bottom: box.bottom } };
      }) };
  }, selectors);
  assert.ok(measured.scrollHeight <= measured.innerHeight, `${label}: document scrolls vertically`);
  assert.ok(measured.scrollWidth <= measured.innerWidth, `${label}: document scrolls horizontally`);
  assert.equal(measured.scrollY + measured.scrollX, 0, `${label}: window scrolled`);
  for (const { name, shown, box } of measured.boxes) {
    assert.ok(shown, `${label}: ${name} is not shown`);
    assert.ok(box.left >= 0 && box.top >= 0 && box.right <= measured.innerWidth && box.bottom <= measured.innerHeight,
      `${label}: ${name} ${JSON.stringify(box)} outside ${measured.innerWidth}x${measured.innerHeight}`);
  }
}

async function noViewOverflow(page, label) {
  const region = await page.evaluate(() => {
    const body = document.querySelector('#view-home .view-body');
    return { scrollHeight: body.scrollHeight, clientHeight: body.clientHeight };
  });
  assert.ok(region.scrollHeight <= region.clientHeight + 1,
    `${label}: Home content region ${region.scrollHeight} > ${region.clientHeight}`);
}

async function main() {
  const shots = process.env.NX2SARIA_UI_SHOTS;
  if (shots) await fs.mkdir(shots, { recursive: true });
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-job-view-'));
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  let app;
  try {
    await fs.mkdir(path.join(root, 'data'), { recursive: true });
    await fs.mkdir(path.join(root, 'app'));
    await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
    await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, game_dir: game, keep_cache: true }));
    await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
    await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
    await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');
    const python = path.join(base, 'test-python');
    await fs.writeFile(python, '#!/bin/sh\nexec "$NX2SARIA_TEST_PYTHON" -c "$NX2SARIA_TEST_REBUILD" "$@"\n', { mode: 0o755 });
    app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none',
        NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory', NX2SARIA_PYTHON: python,
        NX2SARIA_TEST_PYTHON: process.env.NX2SARIA_PYTHON || 'python3', NX2SARIA_TEST_REBUILD: standInRebuild } });
    const page = await app.firstWindow();
    await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#rebuild').disabled);
    const text = selector => page.locator(selector).textContent();
    const stepRows = () => page.evaluate(() => Array.from(document.querySelectorAll('#job-steps li'), li => ({
      state: li.dataset.state, mark: li.querySelector('.step-mark').textContent, title: li.querySelector('.step-title').firstChild.textContent,
      spoken: li.querySelector('.visually-hidden').textContent, percent: li.querySelector('.step-percent')?.textContent ?? null,
      current: li.getAttribute('aria-current') })));
    const dataset = () => page.evaluate(() => document.documentElement.dataset.job ?? null);

    assert.equal(await page.locator('#job-card').isHidden(), true, 'no job card before a job');
    await page.locator('#rebuild').click();
    await page.locator('#job-card').waitFor({ state: 'visible', timeout: 10000 });
    await page.locator('#job-steps li[data-state="running"] .step-percent').getByText('40%', { exact: true }).waitFor({ timeout: 15000 });
    assert.equal(await dataset(), 'running');
    assert.equal(await text('#job-title'), 'Recompilando o jogo');
    const rows = await stepRows();
    assert.deepEqual(rows.slice(0, 3).map(row => [row.state, row.mark, row.title, row.spoken]), [
      ['done', '✓', 'Atualizar as ferramentas de compilação', ': Concluída'],
      ['done', '✓', 'Traduzir o código', ': Concluída'],
      ['running', '▶', 'Compilar os arquivos alterados', ': Em andamento']]);
    assert.equal(rows[2].percent, '40%');
    assert.equal(rows[2].current, 'step');
    assert.ok(rows.slice(3).length >= 3 && rows.slice(3).every(row => row.state === 'waiting' && row.mark === '○' && row.percent === null), 'later steps wait with a marker and no percent');
    assert.equal(await page.locator('#job-steps li[data-state="running"] .step-detail').textContent(), '12 of 30 files');
    const bar = page.locator('#job-progress');
    assert.equal(await bar.getAttribute('role'), 'progressbar');
    const percent = Number(await bar.getAttribute('aria-valuenow'));
    assert.ok(percent > 25 && percent < 60, `overall percent ${percent}`);
    assert.equal(await bar.getAttribute('aria-valuetext'), `${percent}%`);
    assert.equal(await text('#job-percent'), `${percent}%`);
    assert.equal(await text('#job-eta'), 'cerca de 3 minutos restantes');
    const tail = await text('#job-log');
    assert.match(tail, /tools: the stand-in tools are ready/);
    assert.match(tail, /compile: 12 of 30 files/);
    assert.ok(!tail.includes(base), 'the log tail names no folder of the account');
    assert.match(tail, /~\/synthetic\/source\.c/);
    const announced = await text('#job-announce');
    assert.match(announced, /Progresso geral: 25%/);
    assert.equal(await page.locator('#job-announce').getAttribute('role'), 'status');
    assert.equal(await page.locator('#cancel-job').isVisible(), true);
    for (const hidden of ['#first-run', '#update-control', '#retry-job', '#copy-job-report']) {
      assert.equal(await page.locator(hidden).isVisible(), false, `${hidden} hidden while the job runs`);
    }
    assert.equal(await page.locator('#job-log').getAttribute('tabindex'), '0');
    assert.equal(rows.length, 7, 'the job card lists seven steps');
    for (const size of fullSizes) {
      await resize(app, page, size);
      await noViewOverflow(page, `running ${size.width}x${size.height}`);
      if (shots) await capture(app, path.join(shots, `job-running-full-${size.width}x${size.height}.png`));
    }
    for (const size of sizes) {
      await resize(app, page, size);
      await fits(page, `running ${size.width}x${size.height} z${size.zoom}`, '#job-title', '#job-progress', '#cancel-job', '#status');
      if (shots) await capture(app, path.join(shots, `job-running-${size.width}x${size.height}-z${size.zoom}.png`));
    }
    await resize(app, page, sizes[0]);

    await fs.writeFile(path.join(root, 'fail'), '');
    await page.locator('#job-outcome').waitFor({ state: 'visible', timeout: 15000 });
    assert.equal(await dataset(), 'failed');
    assert.equal(await text('#job-outcome'), 'Parou em: Compilar os arquivos alterados.');
    assert.match(await text('#job-hint'), /^Tente de novo primeiro\. Se parar outra vez, use Copiar relatório/);
    assert.equal(await page.locator('#rebuild').isVisible(), false, 'Rebuild repeats Try Again for a failed rebuild');
    assert.equal(await text('#job-error'), 'the stand-in compiler stopped');
    const failedRows = await stepRows();
    const failed = failedRows.find(row => row.state === 'failed');
    assert.deepEqual([failed.mark, failed.title, failed.spoken], ['✕', 'Compilar os arquivos alterados', ': Falhou']);
    assert.equal(await page.locator('#cancel-job').isVisible(), false);
    assert.equal(await page.locator('#retry-job').isVisible(), true);
    assert.equal(await page.locator('#copy-job-report').isVisible(), true);
    await page.waitForFunction(() => document.activeElement?.id === 'retry-job');
    assert.equal(await text('#status'), 'Não foi possível concluir a recompilação');
    assert.match(await text('#job-announce'), /A tarefa parou\./);
    for (const size of fullSizes) {
      await resize(app, page, size);
      await noViewOverflow(page, `failed ${size.width}x${size.height}`);
    }
    for (const size of sizes) {
      await resize(app, page, size);
      await fits(page, `failed ${size.width}x${size.height} z${size.zoom}`, '#job-title', '#retry-job', '#copy-job-report', '#play', '#status');
      if (shots) await capture(app, path.join(shots, `job-failed-${size.width}x${size.height}-z${size.zoom}.png`));
    }
    await resize(app, page, sizes[0]);

    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'copy-job-report', 'Tab reaches Copy Report after Try Again');
    await page.locator('#copy-job-report').click();
    await page.locator('#job-report-result').getByText('Relatório copiado.', { exact: false }).waitFor({ timeout: 10000 });
    assert.match(await text('#detail'), /^Relatório copiado\./);
    const report = await app.evaluate(({ clipboard }) => clipboard.readText());
    assert.ok(report.length > 0 && report.length <= 16000, `report length ${report.length}`);
    assert.match(report, /^NX2Saria \S+ \((?:checkout|release)\), linux\nJob: rebuild, step: Compile Changed Files\nError: the stand-in compiler stopped\n\nLast lines:\n/);
    assert.match(report, /compile: reading ~\/synthetic\/source\.c/);
    assert.ok(!report.includes(base), 'the report names no folder of the account');
    assert.ok(report.split('\n').every(line => line.length <= 400), 'report lines are bounded');

    await page.locator('#retry-job').click();
    await page.locator('#cancel-job').waitFor({ state: 'visible', timeout: 10000 });
    await page.locator('#job-steps li[data-state="running"] .step-percent').getByText('40%', { exact: true }).waitFor({ timeout: 15000 });
    assert.equal(await dataset(), 'running');
    assert.equal(await page.locator('#job-outcome').isVisible(), false);
    assert.equal(await page.locator('#job-hint').isVisible(), false);
    assert.equal(await page.locator('#job-report-result').isVisible(), false);
    assert.equal(await page.locator('#retry-job').isVisible(), false);
    assert.equal((await stepRows()).filter(row => row.state === 'failed').length, 0);
    await fs.writeFile(path.join(root, 'finish'), '');
    await page.locator('#job-card').waitFor({ state: 'hidden', timeout: 15000 });
    assert.equal(await dataset(), null);
    await page.locator('#status').getByText('Recompilação concluída', { exact: true }).waitFor({ timeout: 10000 });
    assert.equal(await page.locator('#retry-job').isVisible(), false);

    const electronLog = await fs.readFile(path.join(root, 'data', 'logs', 'launcher-electron.log'), 'utf8');
    assert.match(electronLog, /electron: job view shown task=rebuild steps=\d+ /);
    assert.match(electronLog, /electron: job view ended task=rebuild result=failed done=2 steps=\d+ last_step=compile_changed /);
    assert.match(electronLog, /electron: job report copied action=rebuild /);
    assert.match(electronLog, /electron: job view ended task=rebuild result=ok done=\d+ steps=\d+ /);
    assert.ok(!electronLog.includes(base), 'the Electron log names no folder');
    const workerLog = await fs.readFile(path.join(root, 'data', 'logs', 'launcher.log'), 'utf8');
    assert.match(workerLog, /worker: job report ready chars=\d+ lines=\d+ step=compile_changed/);
    assert.match(workerLog, /worker: job report served chars=\d+/);
  } finally {
    if (app) await app.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
