const test = require('node:test');
const assert = require('node:assert/strict');
const { parseHandshake } = require('../dist/worker-protocol.js');

test('accepts an exact supported protocol and validated capabilities', () => {
  assert.deepEqual(parseHandshake({ protocol: 1, version: '0.25.0', lock: 'held', capabilities: ['inspect'], update_waiting: false }),
    { protocol: 1, version: '0.25.0', lock: 'held', capabilities: ['inspect'], update_waiting: false });
  assert.equal(parseHandshake({ protocol: 1, version: '0.25.0', lock: 'unavailable', capabilities: ['inspect'], update_waiting: true }).lock, 'unavailable');
});

test('rejects mismatched or malformed worker handshakes', () => {
  for (const value of [null, {}, { protocol: 2, version: '0.25.0', lock: 'held', capabilities: ['inspect'], update_waiting: false },
    { protocol: 1, version: '0.25.0', lock: 'held', capabilities: ['inspect'], update_waiting: 'false' },
    { protocol: 1, version: '0.25.0', lock: 'held', capabilities: [42], update_waiting: false }]) {
    assert.throws(() => parseHandshake(value));
  }
});

test('validates a real worker handshake using the Electron protocol version', () => {
  const fs = require('node:fs');
  const os = require('node:os');
  const path = require('node:path');
  const { spawnSync } = require('node:child_process');
  const { PROTOCOL_VERSION } = require('../dist/worker-protocol.js');
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-worker-node-'));
  try {
    fs.mkdirSync(path.join(root, 'app'));
    fs.mkdirSync(path.join(root, 'data'));
    fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.0.1');
    fs.writeFileSync(path.join(root, 'data', 'launcher.json'), '{}');
    const result = spawnSync(process.platform === 'win32' ? 'python' : 'python3',
      ['-m', 'launcher.worker', '--root', root], { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8',
        input: JSON.stringify({ id: 1, method: 'hello', protocol: PROTOCOL_VERSION }) + '\n', timeout: 15000 });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(parseHandshake(JSON.parse(result.stdout).result).protocol, PROTOCOL_VERSION);
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

test('validates play results and memory estimates without passing extra fields', () => {
  const { parsePlayResult } = require('../dist/worker-protocol.js');
  assert.deepEqual(parsePlayResult({status:'memory', attempt:1, memory:{remaining:100, need:null, unbounded:true}, secret:'hidden'}),
    {status:'memory', attempt:1, memory:{remaining:100, need:null, unbounded:true}});
  const memory = { remaining: 35000, need: 24000, unbounded: false, ram: 8192, commit: false };
  assert.deepEqual(parsePlayResult({ status: 'memory', attempt: 2, memory: { ...memory, private: 'hidden' } }),
    { status: 'memory', attempt: 2, memory });
  assert.throws(() => parsePlayResult({ status: 'memory', attempt: 2, memory: { ...memory, ram: Infinity } }));
  assert.deepEqual(parsePlayResult({status:'started', secret:'hidden'}), {status:'started'});
  assert.deepEqual(parsePlayResult({status:'rebuild_required'}), {status:'rebuild_required'});
  for (const bad of [{status:'unknown'}, {status:'memory',attempt:0,memory:{remaining:1,need:2,unbounded:false}},
    {status:'memory',attempt:1,memory:{remaining:1,need:null,unbounded:false}},
    {status:'memory',attempt:1,memory:{remaining:NaN,need:2,unbounded:false}}]) assert.throws(() => parsePlayResult(bad));
});

test('accepts only the update summary fields exposed to the window', () => {
  const { parseUpdateCheck } = require('../dist/worker-protocol.js');
  assert.deepEqual(parseUpdateCheck({
    status: 'available', version: '1.2.3-rc.1', notes: ['One change'], headers: { Authorization: 'unused' },
  }), { status: 'available', version: '1.2.3-rc.1', notes: ['One change'] });
  assert.deepEqual(parseUpdateCheck({ status: 'available', version: '1.2.3', notes: [], held: true }),
    { status: 'available', version: '1.2.3', notes: [], held: true });
  for (const bad of [{ status: 'available', held: false }, { status: 'up_to_date', held: true }, { status: 'available', held: 1 }]) {
    assert.throws(() => parseUpdateCheck({ version: '1.2.3', notes: [], ...bad }));
  }
  assert.throws(() => parseUpdateCheck({ status: 'available', version: '/outside', notes: [] }));
  assert.throws(() => parseUpdateCheck({ status: 'up_to_date', version: '1', notes: ['x'.repeat(513)] }));
});

test('the hello keeps the version of a continued update only when it is one', () => {
  const hello = { protocol: 1, version: '0.31.0', lock: 'held', capabilities: ['inspect', 'apply_update'], update_waiting: false };
  assert.equal(parseHandshake(hello).continueUpdate, undefined);
  assert.equal('continueUpdate' in parseHandshake(hello), false);
  assert.equal(parseHandshake({ ...hello, continue_update: '0.30.0' }).continueUpdate, '0.30.0');
  for (const bad of ['', '../x', 5, null, 'a b']) assert.throws(() => parseHandshake({ ...hello, continue_update: bad }));
});
