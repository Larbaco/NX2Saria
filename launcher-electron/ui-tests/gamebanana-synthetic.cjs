const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs/promises');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');

const SIZES = [
  { name: '1040x720', width: 1040, height: 720, zoom: 1 },
  { name: '720x500-z1.4', width: 720, height: 500, zoom: 1.4 },
];

function zip(file, members) {
  execFileSync('python3', ['-c',
    "import json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1],'w'); [z.writestr(n,d) for n,d in json.loads(sys.argv[2])]; z.close()",
    file, JSON.stringify(members)]);
}

async function fixture(base) {
  const site = path.join(base, 'site');
  await fs.mkdir(site);
  const files = {
    11: { members: [['Alpha/romfs/a.bin', 'a'], ['Beta/romfs/b.bin', 'b'], ['Gamma/exefs/p.ips', 'IPS32'], ['Gamma/romfs/c.bin', 'c'],
      ['Setup.exe', 'MZ']] },
    12: { members: [['Solo/romfs/s.bin', 's']], check: ['warn', 'clean'] },
    21: { members: [['Slow/romfs/z.bin', 'z']], delay: 4000 },
    31: { members: [['readme.txt', 'nothing the game reads']] },
  };
  for (const [id, entry] of Object.entries(files)) {
    entry.file = path.join(site, `f${id}.zip`);
    zip(entry.file, entry.members);
    entry.data = await fs.readFile(entry.file);
  }
  const entryFor = id => {
    const { data, check = ['ok', 'clean'] } = files[id];
    return { _idRow: Number(id), _sFile: `f${id}.zip`, _nFilesize: data.length, _sMd5Checksum: crypto.createHash('md5').update(data).digest('hex'),
      _tsDateAdded: 1790000000, _sVersion: '1.0', _sDescription: `option ${id}`, _sAnalysisResult: check[0], _sAvResult: check[1],
      _sDownloadUrl: `https://gamebanana.com/dl/${id}` };
  };
  const pages = {
    1001: { name: 'Blue Tunic Pack', files: [11, 12] },
    1002: { name: 'Slow Download', files: [21] },
    1003: { name: 'Only Documents', files: [31] },
  };
  const requests = [];
  const server = http.createServer((request, response) => {
    requests.push(request.url);
    const page = request.url.match(/^\/apiv11\/Mod\/(\d+)\/ProfilePage$/);
    const list = request.url.match(/^\/apiv11\/File\/(\d+)\/RawFileList$/);
    const download = request.url.match(/^\/dl\/(\d+)$/);
    const archive = request.url.match(/^\/files\/f(\d+)\.zip$/);
    if (page && pages[page[1]]) {
      const entry = pages[page[1]];
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify({ _idRow: Number(page[1]), _sName: entry.name, _aGame: { _idRow: 26242, _sName: 'Other Game' },
        _aSubmitter: { _sName: 'Someone' }, _sVersion: '2.1', _tsDateUpdated: 1790000000,
        _sProfileUrl: `https://gamebanana.com/mods/${page[1]}`, _aFiles: entry.files.map(entryFor) }));
    } else if (list && files[list[1]]) {
      response.end(files[list[1]].members.map(([name]) => name).join('\n'));
    } else if (download && files[download[1]]) {
      response.writeHead(302, { Location: `/files/f${download[1]}.zip` });
      response.end();
    } else if (archive && files[archive[1]]) {
      const entry = files[archive[1]];
      const send = () => { response.setHeader('Content-Length', entry.data.length); response.end(entry.data); };
      if (entry.delay) setTimeout(send, entry.delay); else send();
    } else {
      response.writeHead(404);
      response.end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return { server, requests, url: `http://127.0.0.1:${server.address().port}/apiv11/` };
}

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

async function main() {
  const shots = process.env.NX2SARIA_UI_SHOTS;
  if (shots) await fs.mkdir(shots, { recursive: true });
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-gamebanana-'));
  const root = path.join(base, 'nx2saria');
  const game = path.join(root, 'game');
  const gbFixture = await fixture(base);
  let app;
  try {
    await fs.mkdir(path.join(root, 'app'), { recursive: true });
    await fs.mkdir(path.join(root, 'data'));
    await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
    await fs.writeFile(path.join(root, 'data', 'launcher.json'), JSON.stringify({ auto_check: false, game_dir: game }));
    await fs.mkdir(path.join(game, 'build-cache'), { recursive: true });
    await fs.writeFile(path.join(game, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
    await fs.writeFile(path.join(game, 'ocarina'), 'synthetic executable marker');
    const existing = path.join(game, 'mods', 'Existing', 'romfs');
    await fs.mkdir(existing, { recursive: true });
    await fs.writeFile(path.join(existing, 'e.bin'), 'e');
    const modsDir = path.join(game, 'mods');
    const onDisk = async name => (await fs.readdir(modsDir)).some(entry => entry === name || entry.endsWith(` - ${name}`));

    app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: 'pt-BR', NX2SARIA_TELEMETRY_URL: 'none',
        NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', NX2SARIA_GAMEBANANA_URL: gbFixture.url, GSETTINGS_BACKEND: 'memory' } });
    const page = await app.firstWindow();
    const result = text => page.locator('#mods-result').getByText(text).waitFor({ timeout: 20000 });
    const message = text => page.locator('#gb-message').getByText(text).waitFor({ timeout: 20000 });
    const shoot = async name => {
      if (!shots) return;
      for (const size of SIZES) {
        await resize(app, page, size);
        await page.evaluate(() => Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {}))));
        const encoded = await app.evaluate(async ({ BrowserWindow }) =>
          (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64'));
        await fs.writeFile(path.join(shots, `gamebanana-${name}-${size.name}.png`), Buffer.from(encoded, 'base64'));
      }
      await resize(app, page, SIZES[0]);
    };
    const noScroll = async label => {
      const fits = await page.evaluate(() => ({ h: document.documentElement.scrollHeight <= innerHeight,
        w: document.documentElement.scrollWidth <= innerWidth }));
      assert.deepEqual(fits, { h: true, w: true }, `${label}: the document never scrolls`);
    };

    await page.getByRole('button', { name: 'Mods', exact: true }).click({ timeout: 20000 });
    await page.getByRole('checkbox', { name: 'Existing', exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Adicionar do GameBanana' }).first().isVisible(), true);

    const remove = page.getByRole('button', { name: 'Remover Existing', exact: true });
    await remove.click();
    const dialog = page.locator('#mod-remove-dialog');
    await dialog.waitFor({ state: 'visible' });
    assert.equal(await page.locator('#mod-remove-heading').textContent(), 'Remover Existing?');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'mod-remove-cancel', 'Cancelar has the focus');
    await shoot('remove');
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await onDisk('Existing'), true, 'Escape keeps the mod');
    await remove.click();
    await page.locator('#mod-remove-cancel').click();
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await onDisk('Existing'), true, 'Cancelar keeps the mod');
    await remove.click();
    await page.locator('#mod-remove-confirm').click();
    await result('Removido: Existing.');
    assert.equal(await onDisk('Existing'), false, 'Remover deletes the folder');
    await page.getByText('Nenhum mod instalado.', { exact: true }).waitFor();
    await noScroll('after removing');

    await page.locator('#add-mod-gamebanana').click();
    await page.locator('#gb-panel').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#mods-panel').isHidden(), true, 'the list is replaced while the panel is open');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'gb-ref');
    await page.keyboard.press('Escape');
    await page.locator('#mods-panel').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#gb-panel').isHidden(), true, 'Escape returns to the list');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'add-mod-gamebanana');
    await page.locator('#add-mod-gamebanana').click();
    await page.locator('#gb-back').click();
    await page.locator('#mods-panel').waitFor({ state: 'visible' });
    await page.locator('#add-mod-gamebanana').click();

    await page.locator('#gb-ref').fill('https://example.com/mods/1');
    await page.locator('#gb-search').click();
    await message(/Não foi possível consultar o GameBanana: .*no GameBanana link/);
    assert.equal(await page.locator('#gb-result').isHidden(), true);

    await page.locator('#gb-ref').fill('1003');
    await page.keyboard.press('Enter');
    await page.locator('#gb-name').getByText('Only Documents').waitFor({ timeout: 20000 });
    await page.locator('#gb-file-info').getByText(/não dá para adicioná-lo/).waitFor();
    assert.equal(await page.locator('#gb-install').isDisabled(), true, 'nothing the game reads: no install');

    await page.locator('#gb-ref').fill('https://gamebanana.com/mods/1001');
    await page.locator('#gb-search').click();
    await page.locator('#gb-name').getByText('Blue Tunic Pack').waitFor({ timeout: 20000 });
    await page.locator('#gb-file-info').getByText(/Ele contém 3 variantes/).waitFor();
    assert.match(await page.locator('#gb-author').textContent(), /Por Someone, versão 2\.1, atualizado em 20\d\d-\d\d-\d\d\. https:\/\/gamebanana\.com\/mods\/1001/);
    assert.match(await page.locator('#gb-file-info').textContent(), /1 arquivo\(s\) de programa ficam de fora/);
    assert.equal(await page.locator('#gb-variant-list input').count(), 3);
    assert.deepEqual(await page.locator('#gb-variant-list input').evaluateAll(boxes => boxes.map(box => box.checked)), [true, false, false],
      'the first variant is the default choice');
    assert.equal(await page.locator('#gb-file option').count(), 2);
    assert.equal(await page.locator('#gb-install').isEnabled(), true);
    assert.match(await page.locator('#gb-variant-list').textContent(), /Gamma.*contém código/);
    await shoot('panel');
    await noScroll('panel open');

    const alpha = page.getByRole('checkbox', { name: /^Alpha/ });
    const beta = page.getByRole('checkbox', { name: /^Beta/ });
    const gamma = page.getByRole('checkbox', { name: /^Gamma/ });
    await alpha.uncheck();
    assert.equal(await page.locator('#gb-install').isDisabled(), true, 'nothing chosen: no install');
    await gamma.check();
    const warning = page.locator('#gb-warning-dialog');
    await page.locator('#gb-install').click();
    await warning.waitFor({ state: 'visible' });
    assert.match(await page.locator('#gb-warning-text').textContent(), /muda o código do jogo/);
    assert.match(await page.locator('#gb-warning-text').textContent(), /Gamma: .*code patch/);
    assert.doesNotMatch(await page.locator('#gb-warning-text').textContent(), /verificação do próprio GameBanana/);
    assert.equal(await page.evaluate(() => document.activeElement.id), 'gb-warning-cancel');
    assert.equal(await onDisk('Gamma'), false, 'nothing is installed before the player agrees');
    assert.equal(gbFixture.requests.some(url => url.startsWith('/dl/')), false, 'nothing is downloaded before the player agrees');
    await shoot('code-warning');
    await page.keyboard.press('Escape');
    await warning.waitFor({ state: 'hidden' });
    await page.locator('#gb-install').click();
    await warning.waitFor({ state: 'visible' });
    await page.locator('#gb-warning-cancel').click();
    await warning.waitFor({ state: 'hidden' });
    assert.equal(await onDisk('Gamma'), false);
    await page.locator('#gb-install').click();
    await page.locator('#gb-warning-confirm').click();
    await result(/Mod adicionado: .*Gamma\. Ele contém código e está ligado/);
    assert.equal(await onDisk('Gamma'), true);
    assert.equal(await page.locator('#gb-panel').isHidden(), true, 'the list returns when the install ends');
    assert.equal(await page.getByRole('checkbox', { name: /Gamma$/ }).isChecked(), true, 'a code mod is installed switched on');
    assert.equal(await page.locator('#status').textContent(), 'Mod instalado');
    assert.equal(await page.locator('#cancel-job').isHidden(), true);

    await page.locator('#add-mod-gamebanana').click();
    await page.locator('#gb-ref').fill('1001');
    await page.locator('#gb-search').click();
    await page.locator('#gb-name').getByText('Blue Tunic Pack').waitFor({ timeout: 20000 });
    await alpha.check();
    await beta.check();
    await gamma.uncheck();
    await page.locator('#gb-install').click();
    await result(/Mod adicionado: .*Alpha, .*Beta\./);
    assert.equal(await warning.isVisible(), false, 'no warning for a checked file without code');
    assert.equal(await onDisk('Alpha') && await onDisk('Beta'), true, 'two variants become two mods');

    await page.locator('#add-mod-gamebanana').click();
    await page.locator('#gb-ref').fill('1001');
    await page.locator('#gb-search').click();
    await page.locator('#gb-name').getByText('Blue Tunic Pack').waitFor({ timeout: 20000 });
    await page.locator('#gb-file').selectOption('1');
    await page.locator('#gb-file-info').getByText(/não passou \(warn, clean\)/).waitFor({ timeout: 20000 });
    await page.locator('#gb-file-info').getByText(/Ele contém 1 game file\./).waitFor({ timeout: 20000 });
    await page.locator('#gb-install').click();
    await warning.waitFor({ state: 'visible' });
    assert.match(await page.locator('#gb-warning-text').textContent(), /A verificação do próprio GameBanana para este arquivo não passou \(warn, clean\)/);
    assert.doesNotMatch(await page.locator('#gb-warning-text').textContent(), /muda o código do jogo/);
    assert.equal(await onDisk('Blue Tunic Pack'), false);
    await shoot('unchecked-warning');
    await page.locator('#gb-warning-confirm').click();
    await result(/Mod adicionado: Blue Tunic Pack\./);
    assert.equal(await onDisk('Blue Tunic Pack'), true);

    await page.locator('#add-mod-gamebanana').click();
    await page.locator('#gb-ref').fill('1002');
    await page.locator('#gb-search').click();
    await page.locator('#gb-name').getByText('Slow Download').waitFor({ timeout: 20000 });
    await page.locator('#gb-install').click();
    await page.locator('#cancel-job').waitFor({ state: 'visible', timeout: 10000 });
    assert.equal(await page.locator('#status').textContent(), 'Instalando o mod do GameBanana…');
    assert.equal(await page.locator('#cancel-job').textContent(), 'Cancelar instalação do mod');
    assert.equal(await page.locator('#play').isDisabled(), true, 'Play waits for the install');
    assert.equal(await page.locator('#rebuild').isDisabled(), true);
    assert.equal(await page.locator('#gb-install').isDisabled(), true);
    await noScroll('install running');
    await page.locator('#cancel-job').click();
    await page.locator('#status').getByText('Instalação do mod cancelada').waitFor({ timeout: 20000 });
    await page.locator('#gb-message').getByText(/Nada foi adicionado/).waitFor();
    assert.equal(await onDisk('Slow'), false, 'a cancelled install adds nothing');
    assert.equal(await page.locator('#cancel-job').isHidden(), true);
    await page.locator('#gb-install').waitFor({ state: 'visible' });
    await page.waitForFunction(() => !document.querySelector('#gb-install').disabled);
    await page.keyboard.press('Escape');
    await page.locator('#mods-panel').waitFor({ state: 'visible' });

    await page.getByRole('button', { name: 'Remover Blue Tunic Pack', exact: true }).click();
    await page.locator('#mod-remove-confirm').click();
    await result('Removido: Blue Tunic Pack.');
    assert.equal(await onDisk('Blue Tunic Pack'), false);
    assert.equal(await page.locator('#mods-list li').count(), 3);

    const log = await fs.readFile(path.join(root, 'data', 'logs', 'launcher-electron.log'), 'utf8');
    assert.match(log, /electron: mods remove result=removed/);
    assert.match(log, /electron: mods gamebanana lookup result=ok/);
    assert.match(log, /electron: mods gamebanana lookup result=error/);
    assert.match(log, /electron: mods gamebanana file result=ok/);
    assert.match(log, /electron: mods gamebanana install result=started confirmed=yes/);
    assert.match(log, /electron: mods gamebanana install result=started confirmed=no/);
    assert.match(log, /electron: mods gamebanana install ended outcome=complete targets=1 code=yes/);
    assert.match(log, /electron: mods gamebanana install ended outcome=complete targets=2 code=no/);
    assert.match(log, /electron: mods gamebanana install ended outcome=cancelled targets=0 code=no/);
    assert.doesNotMatch(log, /Gamma|Alpha|Blue Tunic|Someone|nx2-gamebanana-/);
    const gameLog = await fs.readFile(path.join(game, 'logs', 'nx2saria.log'), 'utf8').catch(() => '');
    if (gameLog) assert.match(gameLog, /mods: removed Existing/);
  } finally {
    if (app) await app.close().catch(() => {});
    gbFixture.server.close();
    await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
