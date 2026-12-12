require('../keep-off-desktop.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { _electron } = require('playwright-core');
const { gamebananaFixture } = require('./gamebanana-fixture.cjs');

const views = [
  { id: 'home', button: '#home-button', root: '#view-home', visible: '#view-home' },
  { id: 'saves', button: '#saves-button', root: '#saves-control', visible: '#saves-panel' },
  { id: 'mods', button: '#mods-button', root: '#mods-control', visible: '#mods-panel' },
  { id: 'steam', button: '#steam-button', root: '#steam-control', visible: '#steam-panel' },
  { id: 'appearance', button: '#appearance-button', root: '#appearance-control', visible: '#appearance-panel' },
  { id: 'settings', button: '#settings-button', root: '#settings-control', visible: '#settings-panel' },
];
const readySizes = [
  { width: 1040, height: 720, zoom: 1, fits: true },
  { width: 1280, height: 800, zoom: 1, fits: true },
  { width: 720, height: 500, zoom: 1, fits: false },
  { width: 720, height: 500, zoom: 1.4, fits: false },
];
const firstRunSizes = [readySizes[0], readySizes[1], readySizes[3]];
const russianSizes = [{ width: 720, height: 500, zoom: 1.2, fits: false }];
const railNames = ['Início', 'Saves', 'Mods', 'Steam', 'Personalizar', 'Configurações'];

const heroTexts = {
  none: ['NX2SARIA', 'Escolha sua instalação.', 'Selecione a pasta do launcher, a que contém app e data.'],
  first: ['PRIMEIRA INSTALAÇÃO', 'Vamos preparar o jogo.', 'Confira a pasta do jogo e o dump e use Iniciar instalação.'],
  ready: ['SUA AVENTURA CONTINUA', 'Bem-vindo de volta.', 'Tudo pronto. Use Jogar na barra abaixo.'],
};

async function checkHero(page, label, kind, size) {
  const shown = await page.evaluate(() => ['#hero-eyebrow', '#hero-title', '#hero-intro'].map(selector => {
    const element = document.querySelector(selector);
    return { text: element.textContent, visible: element.getClientRects().length > 0 };
  }));
  assert.deepEqual(shown.map(item => item.text), heroTexts[kind], `${label}: Home texts`);
  assert.equal(shown[1].visible, true, `${label}: Home title visible`);
  if (size.fits) assert.equal(shown[2].visible, true, `${label}: Home intro visible`);
  assert.equal(await page.locator('#package-tag').textContent(), 'DESENVOLVIMENTO', `${label}: header tag`);
  if (size.fits) assert.equal(await page.locator('#package-tag').isVisible(), true, `${label}: header tag visible`);
  assert.equal(await page.locator('#private-note').isHidden(), true, `${label}: private note hidden`);
  assert.equal(await page.getByText('fluxo Python').count(), 0, `${label}: old note gone`);
}

async function prepare(base, { game, mods, none }) {
  const root = path.join(base, 'nx2saria');
  if (none) return root;
  const gameDir = path.join(root, 'game');
  await fs.mkdir(path.join(root, 'data'), { recursive: true });
  await fs.mkdir(path.join(root, 'app'));
  await fs.writeFile(path.join(root, 'app', 'current.txt'), '0.0.1');
  await fs.writeFile(path.join(root, 'data', 'launcher.json'),
    JSON.stringify(game ? { auto_check: false, game_dir: gameDir } : { auto_check: false }));
  const shell = path.join(root, 'shell', 'ab'.repeat(8));
  await fs.mkdir(shell, { recursive: true });
  await fs.writeFile(path.join(shell, 'interface.txt'), '1\n');
  await fs.writeFile(path.join(root, 'shell', 'current.txt'), `${'ab'.repeat(8)}\n`);
  if (!game) return root;
  await fs.mkdir(path.join(gameDir, 'build-cache'), { recursive: true });
  await fs.writeFile(path.join(gameDir, 'build-cache', 'state.json'), '{"kit":"0.0.1","steps":{"compile":{}}}');
  await fs.writeFile(path.join(gameDir, 'ocarina'), 'synthetic executable marker');
  for (let index = 1; index <= mods; index++) {
    const folder = path.join(gameDir, 'mods', `Layout fixture mod ${index} with a long descriptive name`, 'romfs');
    await fs.mkdir(folder, { recursive: true });
    await fs.writeFile(path.join(folder, index <= 2 ? 'shared.txt' : `file-${index}.txt`), `mod ${index}`);
  }
  return root;
}

async function capture(app, page, file, zoom) {
  if (zoom === 1) {
    try {
      await page.screenshot({ path: file });
      return;
    } catch {}
  }
  const encoded = await app.evaluate(async ({ BrowserWindow }) =>
    (await BrowserWindow.getAllWindows()[0].webContents.capturePage()).toPNG().toString('base64'));
  await fs.writeFile(file, Buffer.from(encoded, 'base64'));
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

async function settled(page) {
  await page.evaluate(() => Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {}))));
}

const installedSettings = {
  windows: { path: 'C:\\Users\\Jogador\\AppData\\Local\\Programs\\NX2Saria\\game', show: ['#reports-button', '#uninstall-open', '#settings-launcher-option', '#settings-discord-option',
    '#settings-commit-option', '#settings-desktop-option'], hide: ['#settings-launcher-unavailable', '#settings-udmabuf'] },
  linux: { path: '/home/jogador/.local/share/nx2saria/game', show: ['#reports-button', '#uninstall-open', '#settings-launcher-option', '#settings-discord-option',
    '#settings-udmabuf'], hide: ['#settings-launcher-unavailable', '#settings-commit-option', '#settings-desktop-option'] },
};

async function checkInstalledSettings(page, label) {
  for (const [platform, items] of Object.entries(installedSettings)) {
    const measured = await page.evaluate(({ path, show, hide }) => {
      const region = document.querySelector('#settings-control .view-body');
      const all = [...show, ...hide].map(id => document.querySelector(id));
      const was = all.map(element => element.hidden);
      const udmabuf = document.querySelector('#settings-udmabuf');
      const text = udmabuf.textContent;
      const folder = document.querySelector('#settings-game-dir');
      const shown = folder.textContent;
      folder.textContent = path;
      if (!text) udmabuf.textContent = 'Aplicar correção do udmabuf';
      show.forEach(id => { document.querySelector(id).hidden = false; });
      hide.forEach(id => { document.querySelector(id).hidden = true; });
      const result = { scrollHeight: region.scrollHeight, clientHeight: region.clientHeight,
        cards: Array.from(region.querySelectorAll('.card')).map(card => Math.round(card.getBoundingClientRect().height)) };
      all.forEach((element, index) => { element.hidden = was[index]; });
      udmabuf.textContent = text;
      folder.textContent = shown;
      return result;
    }, items);
    assert.ok(measured.scrollHeight <= measured.clientHeight + 1,
      `${label} installed ${platform}: content region scrollHeight ${measured.scrollHeight} > clientHeight ` +
      `${measured.clientHeight} (cards ${measured.cards.join(', ')})`);
  }
}

async function measure(page) {
  return page.evaluate(() => {
    const rect = selector => {
      const box = document.querySelector(selector)?.getBoundingClientRect();
      return box && { left: box.left, top: box.top, right: box.right, bottom: box.bottom, height: box.height };
    };
    const visible = Array.from(document.querySelectorAll('.view')).filter(el => !el.hidden && el.getClientRects().length);
    const region = visible.length === 1 ? visible[0].querySelector('.view-body') : null;
    const root = document.documentElement;
    const heights = selector => Array.from(document.querySelectorAll(selector))
      .filter(el => el.getClientRects().length).map(el => el.getBoundingClientRect().height);
    return {
      scrollHeight: root.scrollHeight, scrollWidth: root.scrollWidth, innerHeight, innerWidth, scrollY, scrollX,
      play: rect('#play'), status: rect('#status'), install: rect('#begin-install'),
      visibleViews: visible.map(el => el.id),
      current: Array.from(document.querySelectorAll('#views [aria-current="page"]')).map(el => el.id),
      region: region && { scrollHeight: region.scrollHeight, clientHeight: region.clientHeight,
        scrollWidth: region.scrollWidth, clientWidth: region.clientWidth, overflowY: getComputedStyle(region).overflowY },
      targets: { select: heights('#select'), fields: heights('select'),
        modButtons: heights('#mods-list button'), pagination: heights('#mods-pagination button') },
    };
  });
}

function check(label, size, measured, view) {
  assert.ok(measured.scrollHeight <= measured.innerHeight,
    `${label}: document scrollHeight ${measured.scrollHeight} > innerHeight ${measured.innerHeight}`);
  assert.ok(measured.scrollWidth <= measured.innerWidth,
    `${label}: document scrollWidth ${measured.scrollWidth} > innerWidth ${measured.innerWidth}`);
  assert.equal(measured.scrollY, 0, `${label}: window.scrollY ${measured.scrollY}`);
  assert.equal(measured.scrollX, 0, `${label}: window.scrollX ${measured.scrollX}`);
  for (const name of ['play', 'status']) {
    const box = measured[name];
    assert.ok(box.left >= 0 && box.top >= 0 && box.right <= measured.innerWidth && box.bottom <= measured.innerHeight,
      `${label}: #${name} box ${JSON.stringify(box)} outside ${measured.innerWidth}x${measured.innerHeight}`);
  }
  assert.deepEqual(measured.visibleViews, [view.root.slice(1)], `${label}: visible views`);
  assert.deepEqual(measured.current, [view.button.slice(1)], `${label}: aria-current items`);
  assert.ok(measured.region, `${label}: no .view-body in the visible view`);
  assert.ok(measured.region.scrollWidth <= measured.region.clientWidth + 1,
    `${label}: content region scrollWidth ${measured.region.scrollWidth} > clientWidth ${measured.region.clientWidth}`);
  if (size.fits) {
    assert.ok(measured.region.scrollHeight <= measured.region.clientHeight + 1,
      `${label}: content region scrollHeight ${measured.region.scrollHeight} > clientHeight ${measured.region.clientHeight} (overflow-y ${measured.region.overflowY})`);
    for (const [kind, heights] of Object.entries(measured.targets)) {
      for (const height of heights) assert.ok(height >= 39.5, `${label}: ${kind} control ${height}px high`);
    }
  }
}

async function checkNames(page, label) {
  for (const name of railNames) {
    assert.equal(await page.getByRole('button', { name, exact: true }).count(), 1, `${label}: accessible name ${name}`);
  }
  return page.evaluate(() => ({ narrow: innerWidth <= 860,
    hidden: Array.from(document.querySelectorAll('#views .rail-label'), label => {
      const box = label.getBoundingClientRect();
      return box.width <= 1 && box.height <= 1;
    }) }));
}

async function brokenRailWords(page) {
  return page.evaluate(() => {
    const lang = document.documentElement.lang || 'pt-BR';
    const words = new Intl.Segmenter(lang, { granularity: 'word' });
    const broken = [];
    for (const label of document.querySelectorAll('#views .rail-label')) {
      const box = label.getBoundingClientRect();
      if (box.width <= 1 || box.height <= 1) continue;
      const node = label.firstChild;
      if (!node || node.nodeType !== Node.TEXT_NODE) continue;
      const button = label.closest('button').getBoundingClientRect();
      if (label.scrollWidth > label.clientWidth + 1 || box.right > button.right + 0.5) {
        broken.push(`${node.data} (overflows: text ${label.scrollWidth}px, label ${label.clientWidth}px)`);
        continue;
      }
      const top = index => {
        const range = document.createRange();
        range.setStart(node, index);
        range.setEnd(node, index + 1);
        return range.getClientRects()[0]?.top;
      };
      for (const { segment, index, isWordLike } of words.segment(node.data)) {
        if (!isWordLike) continue;
        for (let at = index + 1; at < index + segment.length; at++) {
          if (Math.abs(top(at) - top(at - 1)) > 1) {
            broken.push(`${node.data} (label ${Math.round(box.width)}px, text ${Math.round(label.scrollWidth)}px)`);
            break;
          }
        }
      }
    }
    return broken;
  });
}

async function checkRailWords(shots) {
  const locales = [['pt-BR', 'Configurações'], ['en-US', 'Settings'], ['ru-RU', 'Настройки'], ['zh-Hans', '设置']];
  for (const [locale, settings] of locales) {
    const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-layout-rail-'));
    let app;
    try {
      await prepare(base, { game: true, mods: 0 });
      app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
        env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: locale, NX2SARIA_TELEMETRY_URL: 'none',
          NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory' } });
      const page = await app.firstWindow();
      await page.getByRole('button', { name: settings, exact: true }).waitFor();
      await page.waitForFunction(() => !document.querySelector('#appearance-button').hidden);
      for (const size of readySizes.filter(size => size.fits)) {
        await resize(app, page, size);
        assert.deepEqual(await brokenRailWords(page), [], `${locale} ${size.width}x${size.height}: rail labels broken inside a word or overflowing`);
        if (shots) await capture(app, page, path.join(shots, `rail-${locale}-${size.width}x${size.height}.png`), size.zoom);
      }
    } finally {
      if (app) await app.close().catch(() => {});
      await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
    }
  }
}

async function openView(page, view) {
  if (view.id === 'home') {
    if (!await page.locator('#view-home').isVisible()) await page.locator(view.button).click();
  } else {
    await page.locator(view.button).click();
  }
  await page.locator(view.visible).waitFor({ state: 'visible', timeout: 8000 });
  await settled(page);
}

async function checkToolbar(page, label) {
  const tops = await page.evaluate(() => Array.from(document.querySelectorAll('#mods-panel .toolbar button'))
    .filter(button => button.getClientRects().length)
    .map(button => ({ middle: button.getBoundingClientRect().top + button.getBoundingClientRect().height / 2,
      height: button.getBoundingClientRect().height })));
  assert.equal(tops.length, 4, `${label}: toolbar buttons`);
  assert.ok(Math.max(...tops.map(box => box.middle)) - Math.min(...tops.map(box => box.middle)) < 2,
    `${label}: the mods toolbar is on one row ${JSON.stringify(tops)}`);
  for (const box of tops) assert.ok(box.height >= 39.5, `${label}: toolbar button ${box.height}px high`);
}

async function checkGamebanana(app, page, scope, size, shots, shotName) {
  const mods = views.find(view => view.id === 'mods');
  await openView(page, mods);
  await page.locator('#add-mod-gamebanana').click();
  await page.locator('#gb-ref').fill('1001');
  await page.locator('#gb-search').click();
  await page.locator('#gb-variant-list input').nth(2).waitFor({ timeout: 20000 });
  await page.locator('#gb-file-info').getByText(/3/).first().waitFor({ timeout: 20000 });
  await settled(page);
  const label = `${scope} gamebanana`;
  if (shots) await capture(app, page, path.join(shots, `${shotName}.png`), size.zoom);
  check(label, size, await measure(page), mods);
  const boxes = await page.evaluate(() => {
    const box = selector => document.querySelector(selector).getBoundingClientRect().toJSON();
    return { body: box('#mods-control .view-body'), install: box('#gb-install'), list: box('#gb-variant-list'),
      choices: Array.from(document.querySelectorAll('#gb-variant-list label'), label => label.getBoundingClientRect().toJSON()),
      card: box('.gb-actions') };
  });
  if (size.fits) {
    assert.ok(boxes.install.bottom <= boxes.body.bottom + 1, `${label}: Instalar inside the view`);
    assert.ok(boxes.list.bottom <= boxes.card.top + 1, `${label}: the variant list ends above the Instalar row`);
    assert.ok(boxes.list.height >= 80, `${label}: variant list ${boxes.list.height}px high`);
  }
  await page.locator('#gb-back').click();
  await page.locator('#mods-panel').waitFor({ state: 'visible' });
}

async function suite(name, { locale, game, none, mods = 0, sizes, shots, names, wait, gamebanana }) {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-layout-'));
  let app;
  try {
    const root = await prepare(base, { game, mods, none });
    app = await _electron.launch({ args: ['--no-sandbox', '.'], cwd: path.resolve(__dirname, '..'),
      env: { ...process.env, HOME: base, XDG_DATA_HOME: base, NX2SARIA_TEST_LOCALE: locale, NX2SARIA_TELEMETRY_URL: 'none',
        NX2SARIA_ELECTRON_TEST_SEND_REPORTS: '0', GSETTINGS_BACKEND: 'memory',
        ...(gamebanana && { NX2SARIA_GAMEBANANA_URL: gamebanana }) } });
    const page = await app.firstWindow();
    await page.locator('#views').waitFor();
    await page.waitForFunction(() => !document.documentElement.classList.contains('language-loading'));
    await wait(page);
    for (const size of sizes) {
      await resize(app, page, size);
      const scope = `${name} ${size.width}x${size.height} zoom ${size.zoom}`;
      for (const view of game ? views : views.slice(0, 1)) {
        const label = `${scope} view ${view.id}`;
        await openView(page, view);
        if (view.id === 'mods' && mods) {
          const rows = await page.locator('#mods-list li').count();
          assert.equal(rows, Math.min(mods, 6), `${label}: a full page of mod rows`);
          if (mods > 6) assert.equal(await page.locator('#mods-pagination').isVisible(), true, `${label}: pagination`);
          if (size.fits) await checkToolbar(page, label);
        }
        const measured = await measure(page);
        check(label, size, measured, view);
        if (view.id === 'settings' && size.fits) await checkInstalledSettings(page, label);
        if (view.id === 'home' && locale === 'pt-BR') await checkHero(page, label, none ? 'none' : game ? 'ready' : 'first', size);
        if (!game && !none) {
          assert.equal(await page.locator('#first-run').isVisible(), true, `${label}: first run block`);
          const install = measured.install;
          if (size.fits) assert.ok(install && install.bottom <= measured.innerHeight && install.right <= measured.innerWidth,
            `${label}: #begin-install ${JSON.stringify(install)} outside the viewport`);
        }
        if (shots) await capture(app, page, path.join(shots, `${name}${size.width}x${size.height}-z${size.zoom}-${view.id}.png`), size.zoom);
      }
      if (gamebanana && size.fits) {
        await checkGamebanana(app, page, scope, size, shots, `${name}${size.width}x${size.height}-z${size.zoom}-gamebanana`);
      }
      if (names && game) {
        const rail = await checkNames(page, scope);
        assert.equal(rail.hidden.every(Boolean), rail.narrow, `${scope}: rail labels are visually hidden exactly when collapsed`);
      }
      if (game && await page.locator('#view-home').isHidden()) await page.locator('#home-button').click();
      await page.locator('#view-home').waitFor();
    }
    if (none) return;
    const log = await fs.readFile(path.join(root, 'data', 'logs', 'launcher-electron.log'), 'utf8');
    assert.match(log, /electron: window layout=views/);
    assert.match(log, /electron: window package=development/);
    if (game) assert.match(log, /electron: view open=/);
  } finally {
    if (app) await app.close().catch(() => {});
    await fs.rm(base, { recursive: true, force: true, maxRetries: 3 });
  }
}

async function main() {
  const shots = process.env.NX2SARIA_UI_SHOTS;
  if (shots) await fs.mkdir(shots, { recursive: true });
  const ready = async page => {
    await page.getByRole('button', { name: 'Configurações', exact: true }).waitFor();
    await page.waitForFunction(() => !document.querySelector('#appearance-button').hidden);
  };
  const site = await fs.mkdtemp(path.join(os.tmpdir(), 'nx2-layout-gb-'));
  const gb = await gamebananaFixture(site);
  try {
    await suite('', { locale: 'pt-BR', game: true, mods: 8, sizes: readySizes, shots, names: true, wait: ready,
      gamebanana: gb.url });
  } finally {
    gb.server.close();
    await fs.rm(site, { recursive: true, force: true });
  }
  await suite('firstrun-', { locale: 'pt-BR', game: false, sizes: firstRunSizes, shots, wait: async page => {
    await page.locator('#first-run').waitFor();
    await page.waitForFunction(() => document.querySelector('#game-folder-proposal').textContent &&
      !document.querySelector('#begin-install').hidden);
    await page.evaluate(() => {
      installation.first_run_requirements = { status: 'linux_tools_missing', message: Array.from({ length: 8 },
        (_, n) => `Missing build tool ${n + 1}: install it with the package manager of the system before Begin Installation.`).join('\n') };
      updateControls();
    });
    await page.locator('#first-run-requirements').waitFor();
  } });
  await suite('none-', { locale: 'pt-BR', game: false, none: true, sizes: [readySizes[0], readySizes[2], readySizes[3]], shots, wait: async page => {
    await page.getByText('Nenhuma instalação selecionada', { exact: true }).waitFor({ timeout: 15000 });
  } });
  await checkRailWords(shots);
  await suite('ru-', { locale: 'ru-RU', game: true, mods: 8, sizes: russianSizes, shots, wait: async page => {
    await page.getByRole('button', { name: 'Настройки', exact: true }).waitFor();
    await page.waitForFunction(() => !document.querySelector('#appearance-button').hidden);
  } });
}

main().catch(error => { console.error(error); process.exitCode = 1; });
