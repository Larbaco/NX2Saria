require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

async function install(base) {
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  await fs.mkdir(path.join(root, 'data'), { recursive: true });
  await fs.mkdir(path.join(root, 'app'));
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
  await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, game_dir: game }));
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');
  return root;
}

const launch = (base, extra = []) => _electron.launch({ args: ['--no-sandbox', ...extra, '.'], cwd: path.resolve(__dirname, '..'),
  env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none',
    NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory' } });

const views = [
  { id: 'saves', button: '#saves-button', root: '#saves-control', panel: '#saves-panel' },
  { id: 'mods', button: '#mods-button', root: '#mods-control', panel: '#mods-panel' },
  { id: 'steam', button: '#steam-button', root: '#steam-control', panel: '#steam-panel' },
  { id: 'settings', button: '#settings-button', root: '#settings-control', panel: '#settings-panel' },
];

async function main() {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-views-'));
  let app;
  try {
    const root = await install(base);
    app = await launch(base);
    const page = await app.firstWindow();
    await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    await page.waitForFunction(() => !document.querySelector('#settings-button').disabled);
    const current = () => page.evaluate(() => Array.from(document.querySelectorAll('#views [aria-current="page"]'), el => el.id));

    for (const view of views) {
      await page.evaluate(([button]) => {
        document.querySelector(button).click();
        document.querySelector('#home-button').click();
      }, [view.button]);
      await page.waitForFunction(() => !document.querySelector('#settings-button').disabled &&
        !document.querySelector('#saves-button').disabled);
      assert.equal(await page.locator('#view-home').isVisible(), true, `${view.id}: Home visible after the race`);
      assert.equal(await page.locator(view.root).isHidden(), true, `${view.id}: view stays closed`);
      assert.equal(await page.locator(view.panel).isHidden(), true, `${view.id}: panel stays closed`);
      assert.deepEqual(await current(), ['home-button'], `${view.id}: aria-current`);
      assert.equal(await page.locator(view.button).getAttribute('aria-expanded'), 'false');
    }

    await page.locator('#saves-button').click();
    await page.locator('#saves-panel').waitFor();
    await page.locator('#mods-button').click();
    await page.locator('#mods-panel').waitFor();
    assert.equal(await page.locator('#saves-control').isHidden(), true, 'opening Mods closes Saves');
    assert.deepEqual(await current(), ['mods-button']);
    await page.locator('#home-button').click();
    await page.locator('#view-home').waitFor();

    await app.evaluate(({ ipcMain }) => ipcMain.removeHandler('saves-info'));
    await page.locator('#saves-button').focus();
    await page.keyboard.press('Enter');
    await page.locator('#save-result').getByText('Não foi possível abrir os saves.', { exact: true }).waitFor();
    assert.equal(await page.locator('#saves-control').isVisible(), true, 'a failed open keeps the view with its error');
    assert.equal(await page.locator('#saves-panel').isHidden(), true);
    assert.equal(await page.locator('#saves-button').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'saves-button', 'focus falls back to the rail item');
    await page.keyboard.press('Escape');
    await page.locator('#view-home').waitFor();
    assert.deepEqual(await current(), ['home-button']);
    await page.locator('#saves-button').click();
    await page.locator('#save-result').getByText('Não foi possível abrir os saves.', { exact: true }).waitFor();
    await page.locator('#saves-button').click();
    await page.locator('#view-home').waitFor();
    assert.equal(await page.locator('#save-result').textContent(), '');

    await page.locator('#settings-button').focus();
    await page.keyboard.press('Enter');
    await page.locator('#settings-panel').waitFor();
    await page.waitForFunction(() => document.activeElement.closest('#settings-control'));
    await page.evaluate(() => { installation = null; updateControls(); });
    await page.locator('#view-home').waitFor();
    assert.equal(await page.locator('#settings-button').isHidden(), true);
    assert.deepEqual(await current(), ['home-button']);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'home-button', 'focus leaves the closed view');

    await page.evaluate(() => { document.documentElement.dataset.animations = 'on'; });
    await page.evaluate(() => { document.querySelector('#home-button').click(); });
    const animation = () => page.evaluate(() => getComputedStyle(document.querySelector('.view:not([hidden])')).animationName);
    assert.equal(await animation(), 'view-in', 'the view fades in when animations are on');

    await page.emulateMedia({ reducedMotion: 'reduce' });
    assert.equal(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), true);
    assert.equal(await animation(), 'none', 'reduced motion removes the view animation');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await app.close();

    app = await launch(base);
    const capped = await app.firstWindow();
    await capped.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
    for (let round = 0; round < 22; round++) {
      await capped.locator('#saves-button').click();
      await capped.locator('#saves-panel').waitFor();
      await capped.locator('#saves-button').click();
      await capped.locator('#view-home').waitFor();
    }
    const logFile = path.join(root, 'data', 'logs', 'launcher-electron.log');
    let log = '';
    for (let attempt = 0; attempt < 100; attempt++) {
      log = await fs.readFile(logFile, 'utf8');
      if (/electron: view limit=40 more not logged/.test(log)) break;
      await capped.waitForFunction(() => new Promise(resolve => setTimeout(() => resolve(true), 100)));
    }
    const lines = log.split('\n');
    const starts = lines.filter(line => /electron: start /.test(line));
    const instance = starts[starts.length - 1].match(/instance=(\d+)/)[1];
    const mine = lines.filter(line => line.endsWith(`instance=${instance}`));
    const opened = mine.filter(line => /electron: view open=/.test(line));
    const limits = mine.filter(line => /electron: view limit=40 more not logged/.test(line));
    assert.equal(opened.length, 40, 'the cap holds at 40 view lines in a session');
    assert.equal(limits.length, 1, 'one limit line');
    assert.ok(mine.indexOf(limits[0]) > mine.lastIndexOf(opened[39]), 'the limit line follows the 40th view line');
    assert.equal(mine.filter(line => /electron: window layout=views/.test(line)).length, 1);
  } finally {
    if (app) await app.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
