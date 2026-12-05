const assert = require('node:assert/strict');
const test = require('node:test');
const { parseGbFile, parseGbInstall, parseGbLookup, parseModInstallEnd, parseModRemove } = require('../dist/gamebanana-protocol');

const file = { id: 7, name: 'a.zip', size: 10, version: '1', added: null, description: '', checked_ok: true, checked: ['ok', 'clean'] };
const page = { id: 1, name: 'Mod', author: 'A', version: '1', updated: 5, url: 'https://gamebanana.com/mods/1',
  gone: false, rated: false, elsewhere: false, files: [file] };
const layout = { file_id: 7, programs: 1, roots: [{ path: 'A', name: 'A', what: '1 game file', has_code: false }] };
const modsPage = { page: 0, pages: 1, count: 0, items: [] };
const { parseModsPage } = require('../dist/mods-protocol');

test('accepts a lookup and refuses a layout of another file or a file index out of range', () => {
  assert.equal(parseGbLookup({ status: 'ok', page, file_index: 0, layout }).page.files[0].id, 7);
  assert.deepEqual(parseGbLookup({ status: 'error', message: 'no link' }), { status: 'error', message: 'no link' });
  assert.throws(() => parseGbLookup({ status: 'ok', page, file_index: 1, layout }));
  assert.throws(() => parseGbLookup({ status: 'ok', page, file_index: 0, layout: { ...layout, file_id: 8 } }));
  assert.throws(() => parseGbLookup({ status: 'ok', page: { ...page, files: [{ ...file, checked: ['ok'] }] }, file_index: 0, layout }));
  assert.throws(() => parseGbLookup({ status: 'ok', page: { ...page, name: 'x'.repeat(300) }, file_index: 0, layout }));
  assert.throws(() => parseGbLookup({ status: 'ok', page: { ...page, gone: 1 }, file_index: 0, layout }));
});

test('accepts a page without files and a missing layout', () => {
  const empty = parseGbLookup({ status: 'ok', page: { ...page, files: [] }, file_index: 0, layout: null });
  assert.equal(empty.layout, null);
});

test('validates file layouts and install answers', () => {
  assert.equal(parseGbFile({ status: 'ok', layout }).layout.roots.length, 1);
  assert.throws(() => parseGbFile({ status: 'ok', layout: { ...layout, roots: [{ path: 'A' }] } }));
  assert.deepEqual(parseGbInstall({ status: 'started', extra: 1 }), { status: 'started' });
  assert.deepEqual(parseGbInstall({ status: 'needs_confirmation', reasons: ['code', 'unchecked'] }).reasons, ['code', 'unchecked']);
  assert.throws(() => parseGbInstall({ status: 'needs_confirmation', reasons: ['code', 'code'] }));
  assert.throws(() => parseGbInstall({ status: 'needs_confirmation', reasons: ['other'] }));
  assert.equal(parseGbInstall({ status: 'refused', reason: 'no_choice' }).reason, 'no_choice');
  assert.throws(() => parseGbInstall({ status: 'refused', reason: '../x' }));
});

test('validates removal answers and install ends', () => {
  assert.equal(parseModRemove({ status: 'removed', name: 'A', kept: ['A.zip'], page: modsPage }).kept[0], 'A.zip');
  assert.equal(parseModRemove({ status: 'removed', name: 'A', page: null }).page, null);
  assert.equal(parseModRemove({ status: 'game_running', name: 'A' }).status, 'game_running');
  assert.throws(() => parseModRemove({ status: 'removed', name: 'A', page: { ...modsPage, pages: 0 } }));
  assert.throws(() => parseModRemove({ status: 'other', name: 'A' }));
  assert.deepEqual(parseModInstallEnd({ outcome: 'complete', targets: ['A', 'B'], code: true, page: modsPage }),
    { outcome: 'complete', targets: ['A', 'B'], code: true, detail: undefined });
  assert.throws(() => parseModInstallEnd({ outcome: 'resume' }));
  assert.throws(() => parseModInstallEnd({ outcome: 'failed', targets: 'A' }));
});

test('validates the update of a mod row', () => {
  const row = { name: 'A', enabled: true, usable: true, waiting: false, files: 1, patches: 0, cheats: false,
    other_version: 0, problem: '', overlaps: [] };
  const offered = { id: 2, label: 'Dark', version: '2', size: 3, checked: ['ok', null] };
  const update = { why: 'new_file', author: 'A', url: 'https://gamebanana.com/mods/1', files: [offered] };
  const parse = value => parseModsPage({ page: 0, pages: 1, count: 1, items: [{ ...row, ...value }] }).items[0];
  assert.equal(parse({}).update, undefined);
  assert.deepEqual(parse({ update }).update, update);
  assert.equal(parse({ update: { ...update, why: 'gone', files: [] } }).update.why, 'gone');
  assert.throws(() => parse({ update: { ...update, files: [] } }));
  assert.throws(() => parse({ update: { ...update, why: 'gone' } }));
  assert.throws(() => parse({ update: { ...update, why: 'other' } }));
  assert.throws(() => parse({ update: { ...update, files: Array(9).fill(offered) } }));
  assert.throws(() => parse({ update: { ...update, files: [{ ...offered, checked: ['ok'] }] } }));
});
