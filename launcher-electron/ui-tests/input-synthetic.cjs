require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

async function main() {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-input-'));
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  let app;
  try {
    await fs.mkdir(path.join(root, 'data'), { recursive: true });
    await fs.mkdir(path.join(root, 'app'));
    await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
    await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, game_dir: game }));
    await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
    await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
    await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');

    app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none',
        NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory' } });
    const page = await app.firstWindow();
    await app.evaluate(({ BrowserWindow }) => {
      const window = BrowserWindow.getAllWindows()[0];
      window.setSize(720, 500);
      window.focus();
    });
    const customize = page.getByRole('button', { name: 'Personalizar', exact: true });
    await customize.waitFor();
    await page.locator('#steam-button').focus();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'appearance-button');
    await page.evaluate(() => {
      window.testPad = { id: 'Synthetic standard pad', mapping: 'standard', connected: true,
        buttons: Array.from({ length: 17 }, () => ({ pressed: false, value: 0 })), axes: [0, 0, 0, 0] };
      Object.defineProperty(navigator, 'getGamepads', { value: () => window.testPads ?? [window.testPad, null, null, null] });
    });
    const press = async index => {
      await page.evaluate(async index => {
        const button = window.testPad.buttons[index];
        const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
        button.pressed = true;
        button.value = 1;
        await frame();
        await frame();
        button.pressed = false;
        button.value = 0;
        await frame();
        await frame();
      }, index);
    };
    await press(0);
    await page.locator('#appearance-panel').waitFor();
    await page.waitForFunction(() => document.activeElement.id === 'appearance-theme');
    assert.equal(await page.locator('#appearance-button').getAttribute('aria-current'), 'page');
    await press(15);
    await page.waitForFunction(() => document.querySelector('#appearance-theme').value === 'volcano');
    await page.waitForFunction(() => !document.querySelector('#appearance-button').disabled);
    await press(1);
    await page.locator('#appearance-panel').waitFor({ state: 'hidden' });
    assert.equal(await page.evaluate(() => document.activeElement.id), 'appearance-button');

    await page.evaluate(() => Object.defineProperty(document, 'hasFocus', { value: () => false, configurable: true }));
    await press(0);
    assert.equal(await page.locator('#appearance-panel').isHidden(), true);
    await page.evaluate(async () => {
      delete document.hasFocus;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      await frame();
      await frame();
    });
    await page.keyboard.press('Enter');
    await page.locator('#appearance-panel').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#appearance-panel').waitFor({ state: 'hidden' });
    const current = () => page.evaluate(() => document.querySelector('#views [aria-current="page"]')?.id);
    const shoulder = async (index, expected) => {
      await press(index);
      await page.waitForFunction(id => document.querySelector('#views [aria-current="page"]')?.id === id, expected);
    };
    assert.equal(await current(), 'home-button');
    await shoulder(5, 'saves-button');
    await page.locator('#saves-panel').waitFor();
    await page.waitForFunction(() => document.activeElement.id === 'choose-save-export');
    await press(14);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'saves-button');
    await press(15);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'choose-save-export');
    await shoulder(5, 'mods-button');
    await page.waitForFunction(() => document.activeElement.id === 'open-mods-dir');
    await press(15);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'add-mod-archive');
    const sameRow = await page.evaluate(() => {
      const [open, archive] = ['#open-mods-dir', '#add-mod-archive'].map(id => document.querySelector(id).getBoundingClientRect());
      return Math.abs((open.top + open.bottom) / 2 - (archive.top + archive.bottom) / 2) < Math.min(open.height, archive.height) / 2 &&
        open.right <= archive.left;
    });
    await press(14);
    assert.equal(await page.evaluate(() => document.activeElement.id), sameRow ? 'open-mods-dir' : 'mods-button',
      'left stays in the toolbar row when a control sits to its left');
    if (!sameRow) await page.locator('#open-mods-dir').focus();
    await press(14);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'mods-button', 'left from the first control crosses to the rail');
    await shoulder(4, 'saves-button');
    await shoulder(4, 'home-button');
    await shoulder(4, 'settings-button');
    await page.locator('#settings-panel').waitFor();
    await page.evaluate(() => { document.querySelector('#settings-button').disabled = true; });
    await press(4);
    await page.waitForFunction(() => ['appearance-button', 'steam-button'].includes(document.querySelector('#views [aria-current="page"]')?.id));
    await page.evaluate(() => { document.querySelector('#settings-button').disabled = true; });
    await shoulder(5, 'home-button');
    await page.locator('#settings-panel').waitFor({ state: 'hidden' });
    await press(9);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'play');

    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(1.4));
    await page.waitForFunction(() => window.innerWidth < 600);
    await page.locator('#settings-button').focus();
    await page.keyboard.press('Enter');
    await page.locator('#settings-panel').waitFor();
    await page.waitForFunction(() => document.activeElement.closest('#settings-control'));
    const region = '.view:not([hidden]) .view-body';
    assert.equal(await page.evaluate(region => {
      const body = document.querySelector(region);
      return body.scrollHeight > body.clientHeight;
    }, region), true);
    await page.evaluate(region => {
      document.querySelector(region).scrollTop = 0;
      window.testPad.axes[3] = 0.9;
    }, region);
    await page.waitForFunction(region => document.querySelector(region).scrollTop > 0, region, { timeout: 5000 });
    await page.evaluate(() => { window.testPad.axes[3] = 0; });
    assert.deepEqual(await page.evaluate(() => ({ scrollY: window.scrollY,
      fits: document.documentElement.scrollHeight <= window.innerHeight,
      narrow: document.documentElement.scrollWidth <= window.innerWidth })), { scrollY: 0, fits: true, narrow: true });
    await page.keyboard.press('Escape');
    await page.locator('#settings-panel').waitFor({ state: 'hidden' });
    await page.evaluate(() => document.querySelector('#home-button').focus());
    await press(15);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'saves-button', 'right moves along the strip');
    await press(14);
    await press(14);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'settings-button', 'the strip wraps');
    await press(15);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'home-button');
    await press(13);
    assert.equal(await page.evaluate(() => Boolean(document.activeElement.closest('#view-home'))), true, 'down leaves the strip for the view');
    await press(12);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'home-button', 'up from the first row returns to the strip');
    const step = async (change, reset) => {
      await page.evaluate(async ([change, reset]) => {
        const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
        const pad = window.testPads.find(candidate => candidate.buttons.length);
        for (const [index, value] of change) pad.axes[index] = value;
        await frame();
        await frame();
        for (const [index, value] of reset) pad.axes[index] = value;
        await frame();
        await frame();
      }, [change, reset]);
    };
    await page.evaluate(() => {
      const pad = (mapping, buttons, axes, id) => ({ id, mapping, connected: true,
        buttons: Array.from({ length: buttons }, () => ({ pressed: false, value: 0 })), axes: Array(axes).fill(0) });
      window.testPads = [pad('', 0, 6, 'Nintendo Switch Pro Controller IMU'), pad('', 13, 6, 'Nintendo Switch Pro Controller'), null];
    });
    await step([[4, 1]], [[4, 0]]);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'saves-button', 'a raw pad moves with its hat axes, past a pad without buttons');
    await step([[4, -1]], [[4, 0]]);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'home-button', 'the raw hat moves back');
    await page.evaluate(() => {
      const pad = { id: 'Generic hat pad', mapping: 'standard', connected: true,
        buttons: Array.from({ length: 17 }, () => ({ pressed: false, value: 0 })), axes: Array(10).fill(0) };
      pad.axes[9] = 3.28;
      window.testPads = [pad];
    });
    await step([[9, -0.428]], [[9, 3.28]]);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'saves-button', 'a hat on axis 9 moves right');
    await step([[9, 0.714]], [[9, 3.28]]);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'home-button', 'a hat on axis 9 moves left');
    await page.evaluate(async () => {
      await new Promise(resolve => setTimeout(resolve, 1000));
      const event = new Event('gamepadconnected');
      Object.defineProperty(event, 'gamepad', { value: { id: 'Late pad', mapping: 'standard', connected: true,
        buttons: Array.from({ length: 17 }, () => ({ pressed: false, value: 0 })), axes: [0, 0, 0, 0] } });
      window.dispatchEvent(event);
    });
    const logFile = path.join(root, 'data', 'logs', 'launcher-electron.log');
    const deadline = Date.now() + 5000;
    while (!/input connected id=Late pad/.test(await fs.readFile(logFile, 'utf8')) && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    await new Promise(resolve => setTimeout(resolve, 500));
    const log = await fs.readFile(logFile, 'utf8');
    assert.equal((log.match(/electron: input connected /g) || []).length, 1, 'one controller connection logs one line');
    assert.match(log, /electron: input connected id=Late pad mapping=standard buttons=17 axes=4 layout=standard/);
    assert.match(log, /electron: input controller=standard id=\S.* mapping=standard buttons=17 axes=4 layout=standard/);
    assert.match(log, /electron: input pad buttons=\S+ axes=\S+/);
    assert.match(log, /electron: input controller=standard/);
    assert.match(log, /electron: window layout=views/);
    assert.match(log, /electron: view open=appearance input=pad/);
    assert.match(log, /electron: view open=saves input=pad/);
    assert.match(log, /electron: view open=settings input=key/);
    assert.match(log, /electron: view open=home input=key/);
  } finally {
    if (app) await app.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
