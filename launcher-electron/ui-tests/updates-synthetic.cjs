require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const http = require('node:http');
const path = require('node:path');
const { once } = require('node:events');
const { _electron } = require('playwright-core');

const feedWorker = `
import os
import runpy
import sys
from unittest import mock
from launcher import feed

sys.argv = sys.argv[2:]
with mock.patch.object(feed, 'load', return_value={'type': 'url', 'url': os.environ['NX2SARIA_TEST_FEED']}):
    runpy.run_module('launcher.worker', run_name='__main__')
`;

async function prepare(base, name, settings, staged) {
  const dir = path.join(base, name);
  const root = path.join(dir, 'nx2saria');
  const game = path.join(root, 'game');
  await fs.mkdir(path.join(root, 'data'), { recursive: true });
  await fs.mkdir(path.join(root, 'app'));
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
  await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ game_dir: game, auto_check: false, ...settings }));
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');
  if (staged) {
    const folder = path.join(root, 'app', staged);
    await fs.mkdir(path.join(folder, 'launcher'), { recursive: true });
    await fs.writeFile(path.join(folder, 'launcher', 'start.pyw'), 'synthetic');
    await fs.writeFile(path.join(folder, 'VERSION'), staged);
    await fs.writeFile(path.join(folder, 'staged.json'), JSON.stringify({ version: staged, runtime: '' }));
  }
  return { dir, root };
}

async function main() {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-updates-ui-'));
  const shots = process.env.NX2SARIA_UI_SHOTS;
  if (shots) await fs.mkdir(shots, { recursive: true });
  const requests = [];
  let mode = 'ok';
  const notes = Array.from({ length: 18 }, (_, index) => `- Synthetic change number ${index + 1}, with enough words to wrap across the notes panel.`).join('\n');
  const server = http.createServer((request, response) => {
    requests.push(request.url);
    if (mode === 'fail') {
      response.statusCode = 500;
      response.end();
      return;
    }
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ format: 1, version: '999.0.0', app: { name: 'stand-in.zip' }, notes }));
  });
  let app;
  const launcherWorker = path.join(base, 'test-python');
  const launch = async scenario => {
    app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: scenario.dir, XDG_DATA_HOME: scenario.dir, NX2SARIA_TEST_LOCALE: 'pt-BR',
        NX2SARIA_TELEMETRY_URL: 'none', NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory',
        NX2SARIA_PYTHON: launcherWorker, NX2SARIA_TEST_PYTHON: process.env.NX2SARIA_PYTHON || 'python3',
        NX2SARIA_TEST_FEED: `http://127.0.0.1:${server.address().port}/manifest.json` } });
    const page = await app.firstWindow();
    await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    return page;
  };
  const shot = async name => {
    if (!shots) return;
    const encoded = await app.evaluate(async ({ BrowserWindow }) =>
      (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64'));
    await fs.writeFile(path.join(shots, `${name}.png`), Buffer.from(encoded, 'base64'));
  };
  const card = page => page.locator('#update-result');
  const logOf = (scenario, file) => fs.readFile(path.join(scenario.root, 'data', 'logs', file), 'utf8');
  try {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    await fs.writeFile(launcherWorker, '#!/bin/sh\nexec "$NX2SARIA_TEST_PYTHON" -c "$NX2SARIA_TEST_FEEDPY" "$@"\n', { mode: 0o755 });
    process.env.NX2SARIA_TEST_FEEDPY = feedWorker;
    const now = Date.now() / 1000;

    let scenario = await prepare(base, 'recent', { auto_check: true, last_check: now - 300, last_seen: '999.0.0' });
    let page = await launch(scenario);
    await page.getByText('Versão 999.0.0 disponível · Verificado há 5 min · Estável', { exact: true }).waitFor({ timeout: 10000 });
    await shot('update-recent-available');
    assert.deepEqual(requests, [], 'a startup check under 600 s after the last one reaches no feed');
    assert.equal(await page.getByRole('button', { name: 'Buscar atualizações', exact: true }).isEnabled(), true);
    await page.evaluate(() => { shownUpdate.at -= 120000; updateControls(); });
    await page.getByText('Versão 999.0.0 disponível · Verificado há 7 min · Estável', { exact: true }).waitFor();
    assert.match(await logOf(scenario, 'launcher.log'), /worker: check startup skipped: last check 30\ds ago is under 600s, cached release 999\.0\.0/);
    assert.match(await logOf(scenario, 'launcher-electron.log'), /electron: view open=home|electron: start /);
    await app.close();

    scenario = await prepare(base, 'current', { last_check: now - 5400, last_seen: '0.0.1' });
    page = await launch(scenario);
    await card(page).getByText('Atualizado · Verificado há 1 h · Estável', { exact: true }).waitFor({ timeout: 10000 });
    await shot('update-up-to-date');
    await app.close();

    scenario = await prepare(base, 'staged', { last_check: now - 60, last_seen: '999.0.0', channel: 'preview' }, '999.0.0');
    page = await launch(scenario);
    await card(page).getByText('Pronta para instalar: 999.0.0 · Verificado agora há pouco · Prévia', { exact: true }).waitFor({ timeout: 10000 });
    await shot('update-staged');
    assert.equal(await page.getByRole('button', { name: 'Buscar atualizações', exact: true }).isEnabled(), true);
    await app.close();

    scenario = await prepare(base, 'failed', { auto_check: true });
    mode = 'fail';
    page = await launch(scenario);
    await card(page).getByText('Não foi possível verificar · Tentativa agora há pouco · Estável', { exact: true }).waitFor({ timeout: 15000 });
    await shot('update-failed');
    assert.equal(requests.length > 0, true);
    await app.close();

    scenario = await prepare(base, 'checking', { auto_check: true, last_check: now - 700, last_seen: '999.0.0' });
    mode = 'ok';
    requests.length = 0;
    page = await launch(scenario);
    await card(page).getByText('Versão 999.0.0 disponível · Verificado agora há pouco · Estável', { exact: true }).waitFor({ timeout: 15000 });
    assert.deepEqual(requests, ['/manifest.json'], 'an older last check runs the startup check once');
    assert.doesNotMatch(await logOf(scenario, 'launcher.log'), /startup skipped/);
    const open = page.getByRole('button', { name: 'Ver atualização', exact: true });
    const pre = page.locator('#update-notes');
    assert.equal(await pre.isHidden(), true);
    await open.click();
    await pre.waitFor();
    assert.equal(await pre.getAttribute('tabindex'), '0');
    assert.equal(await pre.evaluate(element => element.scrollHeight > element.clientHeight), true, 'the notes overflow their panel');
    await shot('update-notes');
    await page.getByRole('button', { name: 'Buscar atualizações', exact: true }).focus();
    await page.keyboard.press('PageDown');
    await page.waitForFunction(() => document.querySelector('#update-notes').scrollTop > 0);
    const afterKeys = await pre.evaluate(element => element.scrollTop);
    await page.keyboard.press('PageUp');
    await page.waitForFunction(top => document.querySelector('#update-notes').scrollTop < top, afterKeys);
    await pre.focus();
    await page.keyboard.press('PageDown');
    await page.waitForFunction(() => document.querySelector('#update-notes').scrollTop > 0);
    await page.evaluate(() => { document.querySelector('#update-notes').scrollTop = 0; document.activeElement.blur(); });
    await page.evaluate(() => scrollLauncher(30));
    assert.equal(await pre.evaluate(element => element.scrollTop > 0), true, 'the right stick scrolls the open notes');
    await page.getByRole('button', { name: 'Buscar atualizações', exact: true }).click();
    await card(page).getByText('Versão 999.0.0 disponível · Verificado agora há pouco · Estável', { exact: true }).waitFor();
    await open.click().catch(() => {});
    await app.close();
    const electronLog = await logOf(scenario, 'launcher-electron.log');
    assert.equal((electronLog.match(/electron: update notes version=999\.0\.0 lines=18 scroll=yes/g) || []).length, 1);
    assert.match(electronLog, /electron: update check result=available channel=stable/);
  } finally {
    if (app) await app.close().catch(() => {});
    server.close();
    await fs.rm(base, { recursive: true, force: true });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
