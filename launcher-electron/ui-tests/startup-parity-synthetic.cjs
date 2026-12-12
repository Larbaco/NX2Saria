require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { _electron } = require('playwright-core');

const repo = path.resolve(__dirname, '../..');
const interpreter = process.env.NX2SARIA_PYTHON || 'python3';
const shots = process.env.NX2SARIA_UI_SHOTS;
const fatal = 'synthetic graphics memory ran out while the shadow map was being resolved for the second time';

async function installation(base, { ready }) {
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  const active = path.join(root, 'app', '0.0.1');
  await fs.mkdir(path.join(active, 'tools'), { recursive: true });
  await fs.writeFile(path.join(active, 'tools', 'make_game.py'), '');
  await fs.writeFile(path.join(active, 'VERSION'), '0.0.1');
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
  await fs.writeFile(path.join(root, 'nx2saria-launcher'), '');
  await fs.mkdir(path.join(root, 'data'));
  const python = path.join(base, 'worker-python');
  await fs.writeFile(python, '#!/bin/sh\nshift 2\nexec "$NX2_TEST_PYTHON" "$NX2_TEST_PARITY_FIXTURE" ' +
    '"$NX2_TEST_SHORTCUT_RECEIPT" "$@" --app-version 0.0.1\n', { mode: 0o755 });
  if (!ready) {
    await fs.writeFile(path.join(root, 'data', 'launcher.json'), '{"auto_check":false,"telemetry":"off"}');
    return root;
  }
  await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
  await fs.mkdir(path.join(game, 'logs'));
  await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(game, 'ocarina'),
    `#!/bin/sh\nprintf '%s\\n' 'FATAL: ${fatal}' > logs/nx2saria.log\nsleep 1\nexit 71\n`, { mode: 0o755 });
  await fs.writeFile(path.join(root, 'data', 'launcher.json'),
    JSON.stringify({ auto_check: false, game_dir: game, telemetry: 'off', rolled_back: '9.0.0', hide_while_playing: false }));
  for (const name of ['python', 'python.old-12', 'python.failed']) {
    await fs.mkdir(path.join(root, name, 'bin'), { recursive: true });
  }
  return root;
}

function launch(base, args = []) {
  return _electron.launch({ args: ['--no-sandbox', '.', ...args], cwd: path.resolve(__dirname, '..'),
    env: { ...process.env, HOME: base, XDG_DATA_HOME: base, XDG_CONFIG_HOME: path.join(base, 'config'),
      GSETTINGS_BACKEND: 'memory', NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TEST_NO_UFFD: '6.1',
      NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', NX2SARIA_TELEMETRY_URL: 'none',
      PYTHONPATH: [repo, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
      NX2SARIA_PYTHON: path.join(base, 'worker-python'), NX2_TEST_PYTHON: interpreter,
      NX2_TEST_PARITY_FIXTURE: path.join(repo, 'tests', 'fixtures', 'worker_startup_parity.py'),
      NX2_TEST_SHORTCUT_RECEIPT: path.join(base, 'shortcut-calls') } });
}

async function capture(app, name) {
  if (!shots) return;
  await fs.mkdir(shots, { recursive: true });
  const encoded = await app.evaluate(async ({ BrowserWindow }) => {
    await new Promise(resolve => setTimeout(resolve, 350));
    return (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64');
  });
  await fs.writeFile(path.join(shots, `parity-${name}.png`), Buffer.from(encoded, 'base64'));
}

const logOf = (root, name) => fs.readFile(path.join(root, 'data', 'logs', name), 'utf8');

async function ready(page) {
  await page.locator('#status').getByText('Instalação encontrada', { exact: true }).waitFor({ timeout: 15000 });
  await page.waitForFunction(() => !document.querySelector('#select').disabled);
}

async function fitsDocument(page) {
  assert.deepEqual(await page.evaluate(() => {
    const root = document.documentElement;
    return [root.scrollWidth - root.clientWidth, root.scrollHeight - root.clientHeight];
  }), [0, 0]);
}

async function notices(base) {
  const root = await installation(base, { ready: true });
  let app = await launch(base);
  try {
    let page = await app.firstWindow();
    await ready(page);
    const kernel = page.locator('#kernel-notice');
    await kernel.getByRole('heading', { name: 'Kernel antigo demais' }).waitFor();
    assert.match(await kernel.locator('#kernel-message').textContent(), /^O Linux 6\.1 é anterior ao 6\.7:/);
    const play = page.locator('#play');
    assert.equal(await play.getAttribute('aria-describedby'), 'kernel-heading kernel-message');
    await page.locator('#rolled-back-notice')
      .getByText('A versão 9.0.0 não iniciou, então o NX2Saria voltou para a 0.0.1.', { exact: true }).waitFor();
    assert.equal(await page.locator('#game-end-notice').isHidden(), true);
    assert.deepEqual((await fs.readdir(root)).filter(name => name.startsWith('python')), ['python']);
    await fitsDocument(page);
    await capture(app, 'home-notices');

    await page.getByRole('button', { name: 'Configurações', exact: true }).click();
    const shortcut = page.locator('#settings-control').getByRole('checkbox', { name: 'Atalho na área de trabalho' });
    await shortcut.waitFor();
    await page.waitForFunction(() => !document.querySelector('#settings-desktop').disabled);
    assert.equal(await shortcut.isChecked(), true);
    await capture(app, 'settings-shortcut');
    await shortcut.click();
    await page.waitForFunction(() => !document.querySelector('#settings-desktop').disabled);
    assert.equal(await shortcut.isChecked(), false);
    assert.equal(await fs.readFile(path.join(base, 'shortcut-calls'), 'utf8'), 'off\n');
    assert.equal(JSON.parse(await logOf(root, '../launcher.json')).desktop_shortcut, false);

    await page.getByRole('button', { name: 'Início', exact: true }).click();
    await play.click();
    const end = page.locator('#game-end-notice');
    await end.getByRole('heading', { name: 'Última sessão do jogo' }).waitFor({ timeout: 15000 });
    const message = await end.locator('#game-end-message').textContent();
    assert.ok(message.startsWith(`The game ended with a fatal error (code 71): ${fatal}.`), message);
    assert.ok(message.includes('nx2saria.log'), message);
    assert.equal(await page.locator('#detail').textContent(), message);
    await page.waitForFunction(() => !document.querySelector('#play').disabled);
    await capture(app, 'home-game-end');

    for (const [locale, heading, endHeading] of [['ru', 'Ядро слишком старое', 'Последняя игровая сессия'],
      ['zh-Hans', '内核版本过旧', '上次游戏'], ['en-US', 'Kernel too old', 'Last game session']]) {
      await page.locator('#settings-button').click();
      await page.waitForFunction(() => !document.querySelector('#launcher-language').disabled);
      await page.locator('#launcher-language').selectOption(locale);
      await page.waitForFunction(expected => document.documentElement.lang === expected &&
        !document.querySelector('#view-home').hidden && !document.querySelector('#select').disabled, locale);
      await page.locator('#kernel-heading').getByText(heading, { exact: true }).waitFor();
      await page.locator('#game-end-heading').getByText(endHeading, { exact: true }).waitFor();
      assert.equal(await page.locator('#rolled-back-notice').isVisible(), true);
      if (locale === 'ru') {
        await app.evaluate(({ BrowserWindow }) => {
          const window = BrowserWindow.getAllWindows()[0];
          window.setSize(720, 500);
          window.webContents.setZoomFactor(1.2);
        });
        await page.waitForFunction(() => innerWidth < 700);
        await fitsDocument(page);
        await capture(app, 'home-ru-small');
        await app.evaluate(({ BrowserWindow }) => {
          const window = BrowserWindow.getAllWindows()[0];
          window.webContents.setZoomFactor(1);
          window.setSize(1040, 720);
        });
        await page.waitForFunction(() => innerWidth > 900);
      } else await capture(app, `home-${locale}`);
    }
    await app.close();
    app = null;

    const electron = await logOf(root, 'launcher-electron.log');
    assert.equal((electron.match(/electron: window notice=write_watch verdict=old /g) || []).length, 1);
    assert.equal((electron.match(/electron: window notice=rolled_back from=9\.0\.0 to=0\.0\.1 result=saved /g) || []).length, 1);
    assert.match(electron, /electron: window message_shown kind=ended_with_error full_chars=\d+ /);
    assert.match(electron, /electron: settings key=desktop_shortcut result=saved/);
    assert.match(electron, /electron: window closed screen=home seconds=\d+ instance=/);
    assert.doesNotMatch(electron, /electron: args /);
    assert.doesNotMatch(electron, /nx2-parity-|synthetic graphics|[/\\]/);
    const worker = await logOf(root, 'launcher.log');
    assert.match(worker, /worker: old runtimes found=2 removed=2 kept=0/);
    assert.match(worker, /write watch: old \(kernel 6\.1;/);
    assert.match(worker, /worker: rolled back notice shown from=9\.0\.0 to=0\.0\.1/);
    assert.match(worker, /worker: desktop shortcut enabled=False result=updated/);

    await fs.writeFile(path.join(root, 'data', 'electron-preferences.json'),
      '{"locale":"automatic","rolled_back_noticed":"9.0.0"}');
    app = await launch(base, ['--uninstall']);
    page = await app.firstWindow();
    const dialog = page.getByRole('dialog', { name: 'Desinstalar NX2Saria' });
    await dialog.waitFor({ timeout: 15000 });
    assert.equal(await page.locator('#settings-control').isVisible(), true);
    assert.equal(await page.locator('#settings-button').getAttribute('aria-current'), 'page');
    assert.equal(await page.locator('#rolled-back-notice').isHidden(), true);
    assert.equal(await dialog.getByRole('checkbox', { name: 'Remover o jogo compilado' }).isVisible(), true);
    assert.equal(await dialog.getByRole('button', { name: 'Cancelar' }).evaluate(el => el === document.activeElement), true);
    await capture(app, 'uninstall-ready');
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await page.locator('#settings-control').isVisible(), true);
    await page.locator('#select').isEnabled();
    await page.evaluate(async () => {
      await new Promise(resolve => setTimeout(resolve, 0));
      await window.launcher.languageInfo();
    });
    await app.close();
    app = null;
    const second = await logOf(root, 'launcher-electron.log');
    assert.match(second, /electron: args uninstall=accepted from=absent/);
    assert.match(second, /electron: uninstall request=command_line result=dialog/);
    assert.match(second, /electron: uninstall result=cancelled/);
    assert.match(second, /electron: window closed screen=settings seconds=\d+/);
  } finally {
    if (app) await app.close().catch(() => {});
  }
}

async function firstRun(base) {
  const root = await installation(base, { ready: false });
  const folder = path.join(base, 'setup-dumps');
  await fs.mkdir(folder);
  const dump = path.join(folder, 'from-setup.nup');
  execFileSync(interpreter, ['-c', 'import sys; sys.path[:0] = sys.argv[2:]; ' +
    'from worker_install_dump import write_dump; write_dump(sys.argv[1])',
  dump, repo, path.join(repo, 'tests', 'fixtures')]);
  let app = await launch(base, ['--from', folder, '--uninstall=yes']);
  try {
    let page = await app.firstWindow();
    await page.locator('#game-dump-proposal').getByText(dump, { exact: true }).waitFor({ timeout: 15000 });
    assert.equal(await page.getByRole('dialog').count(), 0);
    assert.equal(await page.locator('#kernel-notice').isHidden(), true);
    assert.equal(await page.locator('#play').getAttribute('aria-describedby'), null);
    await page.waitForFunction(() => !document.querySelector('#begin-install').disabled);
    await page.locator('#begin-install').click();
    await page.locator('#cancel-job').waitFor({ timeout: 10000 });
    await app.close();
    app = null;
    const electron = await logOf(root, 'launcher-electron.log');
    assert.match(electron, /electron: args uninstall=invalid from=accepted/);
    assert.match(electron, /electron: window closed screen=first_run seconds=\d+ cancelled=install /);
    assert.doesNotMatch(electron, /setup-dumps|from-setup|[/\\]/);
    for (let tries = 0; !/job install: cancelled/.test(await logOf(root, 'launcher.log')); tries++) {
      assert.ok(tries < 100, 'The cancelled installation did not finish');
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.match(await logOf(root, 'launcher.log'), /dump_search result=found .* from=used/);
  } finally {
    if (app) await app.close().catch(() => {});
  }
}

async function firstRunUninstall(base) {
  const root = await installation(base, { ready: false });
  let app = await launch(base, ['--uninstall', '--from', 'relative']);
  try {
    const page = await app.firstWindow();
    const dialog = page.getByRole('dialog', { name: 'Desinstalar NX2Saria' });
    await dialog.waitFor({ timeout: 15000 });
    assert.equal(await dialog.locator('#uninstall-remove-option').isHidden(), true);
    await capture(app, 'uninstall-first-run');
    const log = await logOf(root, 'launcher-electron.log');
    assert.match(log, /electron: args uninstall=accepted from=invalid/);
    assert.match(log, /electron: uninstall request=command_line result=dialog/);
    await Promise.all([page.waitForEvent('close', { timeout: 15000 }),
      dialog.getByRole('button', { name: 'Desinstalar', exact: true }).click()]);
    for (let tries = 0; await fs.access(path.join(root, 'app')).then(() => true, () => false); tries++) {
      assert.ok(tries < 100, 'Uninstall did not remove the synthetic launcher');
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.match(await logOf(root, 'launcher-electron.log'), /electron: uninstall remove_game=false result=scheduled/);
  } finally {
    if (app) await app.close().catch(() => {});
  }
}

async function main() {
  if (process.platform !== 'linux') return;
  for (const scenario of [notices, firstRun, firstRunUninstall]) {
    const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-parity-'));
    try { await scenario(base); }
    finally { await fs.rm(base, { recursive: true, force: true, maxRetries: 3 }); }
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
