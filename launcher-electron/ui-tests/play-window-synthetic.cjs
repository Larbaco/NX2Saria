require('../keep-off-desktop.cjs');
const { _electron } = require('playwright-core');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const assert = require('node:assert/strict');

const worker = `#!/usr/bin/env python3
import os,runpy,sys,time
sys.path.insert(0,os.getcwd())
from unittest import mock
from launcher import jobs,net,mods,build
class Fake(jobs.Job):
    claims=('game',); kind='rebuild'
    def __init__(self,ctx,game):
        super().__init__(ctx,['compile']); self.game_dir=game; self.after='play'
    def run(self):
        self.begin('compile')
        for i in range(40):
            if self.cancelled(): raise net.Cancelled()
            time.sleep(.025)
        open(os.path.join(self.game_dir,'mods-built'),'w').close()
waiting=lambda game: [] if os.path.exists(os.path.join(game,'mods-built')) else ['Example']
sys.argv=['launcher.worker','--root',sys.argv[-1]]
with mock.patch.object(jobs,'ModsRebuildJob',Fake), mock.patch.object(mods,'prepare',return_value=[]), mock.patch.object(build,'can_rebuild',return_value=True), mock.patch.object(mods,'code_waiting',waiting):
    runpy.run_module('launcher.worker',run_name='__main__')
`;

async function selectByHand(app, page, root) {
  await app.evaluate(({ dialog }, selected) => {
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [selected] });
  }, root);
  await page.locator('#select').click();
  await page.locator('#status').getByText('Instalação encontrada').waitFor({ timeout: 15000 });
  await page.waitForTimeout(1500);
}

async function scenario(name, { built, argv }, check) {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), `nx2-play-window-${name}-`));
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  let app;
  try {
    await fs.mkdir(path.join(root, 'data'), { recursive: true });
    await fs.mkdir(path.join(root, 'app'), { recursive: true });
    await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, game_dir: game, hide_while_playing: false }));
    await fs.writeFile(path.join(root, 'app', 'current.txt'), 'v1');
    if (built) {
      await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
      await fs.writeFile(path.join(game, 'build-cache', 'state.json'), JSON.stringify({ kit: 'test', steps: { compile: {} } }));
      await fs.writeFile(path.join(game, 'ocarina'), '#!/bin/sh\nsleep 1\n', { mode: 0o755 });
    }
    const python = path.join(base, 'worker-python');
    await fs.writeFile(python, worker, { mode: 0o755 });
    app = await _electron.launch({ args: ['--no-sandbox', '.', ...argv], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none',
        NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', NX2SARIA_PYTHON: python } });
    const page = await app.firstWindow();
    const logs = async () => ({
      electron: await fs.readFile(path.join(root, 'data', 'logs', 'launcher-electron.log'), 'utf8').catch(() => ''),
      launcher: await fs.readFile(path.join(root, 'data', 'logs', 'launcher.log'), 'utf8').catch(() => ''),
    });
    await check({ app, page, logs, root, game });
  } finally {
    if (app) await app.close();
    await fs.rm(base, { recursive: true, force: true });
  }
}

(async () => {
  await scenario('build', { built: true, argv: ['--play-window', 'mods_build'] }, async ({ page, logs, game }) => {
    await page.locator('#status').getByText('Fluxo de jogo encerrado').waitFor({ timeout: 30000 });
    const { electron, launcher } = await logs();
    assert.match(electron, /electron: args play_window=mods_build /);
    assert.match(electron, /electron: play window reason=mods_build action=build_then_play /);
    assert.match(electron, /electron: play requested /);
    assert.match(electron, /electron: play result=building /);
    assert.match(electron, /electron: play job_ended outcome=resume /);
    assert.match(electron, /electron: play window outcome=building /);
    assert.match(electron, /electron: play window outcome=started /);
    assert.match(electron, /electron: play game_ended code=0 /);
    assert.ok(electron.indexOf('window reason=mods_build') < electron.indexOf('play requested'));
    assert.ok(electron.indexOf('window outcome=building') < electron.indexOf('window outcome=started'));
    assert.equal(electron.match(/play window outcome=started/g).length, 1);
    assert.match(launcher, /worker: job result=ok/);
    assert.match(launcher, /worker: play status=rebuild/);
    assert.match(launcher, /worker: play status=ready/);
    assert.equal(await fs.stat(path.join(game, 'mods-built')).then(() => true).catch(() => false), true);
    assert.doesNotMatch(electron, /electron: reports /);
  });

  await scenario('no-game', { built: false, argv: ['--play-window=no_game'] }, async ({ page, logs }) => {
    await page.locator('#first-run').waitFor({ state: 'visible', timeout: 15000 });
    await page.waitForFunction(() => document.querySelector('#play').disabled);
    await page.waitForTimeout(500);
    const { electron } = await logs();
    assert.match(electron, /electron: args play_window=no_game /);
    assert.match(electron, /electron: play window reason=no_game action=home /);
    assert.doesNotMatch(electron, /electron: play (requested|result|window outcome)/);
  });

  await scenario('stale', { built: false, argv: ['--play-window', 'mods_build'] }, async ({ page, logs }) => {
    await page.locator('#first-run').waitFor({ state: 'visible', timeout: 15000 });
    await page.waitForTimeout(500);
    const { electron } = await logs();
    assert.match(electron, /electron: play window reason=mods_build action=home /);
    assert.doesNotMatch(electron, /electron: play (requested|result|window outcome)/);
  });

  await scenario('invalid', { built: true, argv: ['--play-window', 'other'] }, async ({ page, logs }) => {
    await page.locator('#status').getByText('Instalação encontrada').waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#play').disabled);
    await page.waitForTimeout(500);
    const { electron } = await logs();
    assert.match(electron, /electron: args play_window=invalid /);
    assert.doesNotMatch(electron, /electron: play /);
  });

  await scenario('plain', { built: true, argv: [] }, async ({ page, logs }) => {
    await page.locator('#status').getByText('Instalação encontrada').waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#play').disabled);
    await page.waitForTimeout(500);
    const { electron } = await logs();
    assert.doesNotMatch(electron, /play_window|electron: play /);
  });

  await scenario('uninstall', { built: true, argv: ['--uninstall', '--play-window', 'mods_build'] }, async ({ app, page, logs, root }) => {
    await page.locator('#status').getByText('Instalação encontrada').waitFor({ state: 'attached', timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#select').disabled);
    await page.waitForTimeout(1000);
    if (await page.locator('#uninstall-dialog').isVisible()) await page.keyboard.press('Escape');
    await selectByHand(app, page, root);
    const { electron } = await logs();
    assert.match(electron, /electron: play window reason=mods_build action=home /);
    assert.equal(electron.match(/electron: play window reason=/g).length, 1);
    assert.doesNotMatch(electron, /electron: play (requested|result|window outcome)/);
  });

  await scenario('failed-discovery', { built: true, argv: [] }, async ({ app, page, logs, root }) => {
    await page.locator('#status').getByText('Instalação encontrada').waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#play').disabled);
    await app.evaluate(({ ipcMain }) => {
      ipcMain.removeHandler('play-window');
      ipcMain.handle('play-window', () => ({ reason: 'mods_build' }));
      ipcMain.removeHandler('discover-installation');
      ipcMain.handle('discover-installation', () => { throw new Error('synthetic discovery failure'); });
    });
    await page.reload();
    await page.locator('#status').getByText('Não foi possível verificar').waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#select').disabled);
    await selectByHand(app, page, root);
    const { electron } = await logs();
    assert.match(electron, /electron: play window reason=mods_build action=home /);
    assert.equal(electron.match(/electron: play window reason=/g).length, 1);
    assert.doesNotMatch(electron, /electron: play (requested|result|window outcome)/);
  });
})().catch(error => { console.error(error); process.exitCode = 1; });
