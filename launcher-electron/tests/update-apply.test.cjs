const test = require('node:test');
const assert = require('node:assert/strict');
const { applyRequestVersion, cardShown, parseApplyFailure, parseApplyResult, parseUpdateApplied, validVersion } = require('../dist/update-apply.js');

const NONCE = 'a1b2c3d4e5f60718293a4b5c6d7e8f90';

test('the apply request takes only a version written as the worker reads one', () => {
  for (const good of ['0.31.0', 'v1.2', '1.2.3-rc.1', '1.2.3+build.5', '12', '1'.repeat(64)]) assert.equal(applyRequestVersion(good), good);
  for (const bad of [undefined, null, 31, {}, [], '', ' 0.31.0', '0.31.0 ', '0.31.0\n', '../0.31.0', '/etc', 'C:\\x', '0.31.0; rm', '-1', 'v', '1.', '1..2', '1'.repeat(65), '1.2.3-', '１.２']) {
    assert.equal(applyRequestVersion(bad), null, String(bad));
  }
  assert.equal(validVersion('0.31.0'), true);
  assert.equal(validVersion(42), false);
});

test('an apply result carries only the fields of its status', () => {
  assert.deepEqual(parseApplyResult({ status: 'applied', version: '0.31.0', old: '0.30.0', nonce: NONCE, extra: 'x' }),
    { status: 'applied', version: '0.31.0', old: '0.30.0', nonce: NONCE });
  assert.deepEqual(parseApplyResult({ status: 'waiting', version: '0.31.0' }), { status: 'waiting' });
  for (const status of ['game_running', 'busy', 'recovery_pending', 'not_staged', 'failed', 'unavailable']) {
    assert.deepEqual(parseApplyResult({ status, secret: 'x' }), { status });
  }
  for (const bad of [null, [], 'applied', {}, { status: 'other' }, { status: 'applied' }, { status: 'applied', version: '0.31.0', old: '0.30.0' },
    { status: 'applied', version: '0.31.0', old: '0.30.0', nonce: NONCE.toUpperCase() },
    { status: 'applied', version: '0.31.0', old: '0.30.0', nonce: NONCE.slice(1) },
    { status: 'applied', version: '../x', old: '0.30.0', nonce: NONCE },
    { status: 'applied', version: '0.31.0', old: '', nonce: NONCE }]) {
    assert.throws(() => parseApplyResult(bad), undefined, JSON.stringify(bad));
  }
});

test('the applied and failed events keep a version, the old one and a known reason', () => {
  assert.deepEqual(parseUpdateApplied({ event: 'update_applied', version: '0.31.0', old: '0.30.0', nonce: NONCE }),
    { version: '0.31.0', old: '0.30.0', nonce: NONCE });
  assert.throws(() => parseUpdateApplied({ version: '0.31.0', old: '0.30.0', nonce: 'x' }));
  assert.deepEqual(parseApplyFailure({ version: '0.31.0', reason: 'stage_failed', more: 1 }), { version: '0.31.0', reason: 'stage_failed' });
  assert.deepEqual(parseApplyFailure({ version: '0.31.0', reason: 'apply_failed' }), { version: '0.31.0', reason: 'apply_failed' });
  for (const bad of [null, {}, { version: '0.31.0', reason: 'busy' }, { version: '', reason: 'stage_failed' }, { reason: 'stage_failed' }]) {
    assert.throws(() => parseApplyFailure(bad), undefined, JSON.stringify(bad));
  }
});

test('the card state the window reports is one of the known names with an optional version', () => {
  assert.deepEqual(cardShown('ready', '0.31.0'), { state: 'ready', version: '0.31.0' });
  assert.deepEqual(cardShown('rebuilding', ''), { state: 'rebuilding', version: '' });
  for (const [state, version] of [['other', '0.31.0'], [undefined, ''], ['ready', 'x/y'], ['ready', 3], ['ready', undefined], [{}, '']]) {
    assert.equal(cardShown(state, version), null, `${state} ${version}`);
  }
});
