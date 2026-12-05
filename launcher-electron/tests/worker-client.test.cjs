const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { openWorker } = require('../dist/worker-client.js');
const { parseInspection } = require('../dist/inspection.js');

test('worker stays open for inspection and releases its lock on close', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-worker-client-'));
  fs.mkdirSync(path.join(root, 'app'));
  fs.mkdirSync(path.join(root, 'data'));
  fs.writeFileSync(path.join(root, 'app', 'current.txt'), '0.0.1');
  fs.writeFileSync(path.join(root, 'data', 'launcher.json'), '{}');
  let worker;
  try {
    worker = await openWorker(root, process.platform === 'win32' ? 'python' : 'python3', path.resolve(__dirname, '../..'));
    assert.equal(worker.handshake.lock, 'held');
    assert.equal(parseInspection(await worker.request('inspect')).status, 'not_configured');
    await assert.rejects(openWorker(root, process.platform === 'win32' ? 'python' : 'python3', path.resolve(__dirname, '../..')), error => error.code === 'busy');
    await worker.close();
    worker = await openWorker(root, process.platform === 'win32' ? 'python' : 'python3', path.resolve(__dirname, '../..'));
    assert.equal(worker.handshake.lock, 'held');
  } finally {
    if (worker) await worker.close();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('rejects out-of-order events and disables requests', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const script = "setTimeout(() => process.stdout.write(JSON.stringify({event:'game_started',sequence:2,session:1})+'\\n'), 20); process.stdin.resume()";
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  await once(worker, 'disconnect');
  await assert.rejects(worker.request('inspect'), /disconnected/);
  await worker.close();
});

test('rejects an end event for a different session', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const script = "setTimeout(() => { process.stdout.write(JSON.stringify({event:'game_started',sequence:1,session:1})+'\\n'); process.stdout.write(JSON.stringify({event:'game_ended',sequence:2,session:2,update_waiting:false,code:0,alarm:false})+'\\n'); }, 20); process.stdin.resume()";
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  await once(worker, 'disconnect');
  await assert.rejects(worker.request('inspect'), /disconnected/);
  await worker.close();
});

test('a timed-out request disables all further requests', async () => {
  const { spawn } = require('node:child_process');
  const { WorkerClient } = require('../dist/worker-client.js');
  const worker = new WorkerClient(spawn(process.execPath, ['-e', 'process.stdin.resume()']), 100);
  try {
    await assert.rejects(worker.request('play'), /timed out/);
    await assert.rejects(worker.request('inspect'), /disconnected/);
  } finally { await worker.close(); }
});

test('accepts a completed job followed by a game session', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const frames = [
    { event: 'job_started', sequence: 1, session: 1 },
    { event: 'job_ended', sequence: 2, session: 1, result: 'ok', outcome: 'resume' },
    { event: 'game_started', sequence: 3, session: 2 },
    { event: 'game_ended', sequence: 4, session: 2, code: 0, alarm: false, update_waiting: false }
  ];
  const script = `setTimeout(() => { for (const f of ${JSON.stringify(frames)}) process.stdout.write(JSON.stringify(f)+'\\n'); }, 20); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  const seen = [];
  worker.on('event', frame => seen.push(frame.event));
  await new Promise((resolve, reject) => {
    worker.on('event', frame => { if (frame.event === 'game_ended') resolve(); });
    worker.once('disconnect', () => reject(new Error('Unexpected disconnect')));
    setTimeout(() => reject(new Error('Events timed out')), 3000).unref();
  });
  assert.deepEqual(seen, ['job_started', 'job_ended', 'game_started', 'game_ended']);
  await worker.close();
});

test('accepts a sequenced recovery snapshot outside a game or job session', async () => {
  const { spawn } = require('node:child_process');
  const { WorkerClient } = require('../dist/worker-client.js');
  const inspection = { status: 'ready', root: '/synthetic', game_dir: '/synthetic/game', job_marker_present: false,
    game_running: null, hide_while_playing: true, recovery: { state: 'interrupted', kind: 'rebuild', pid: 123 } };
  const frame = { event: 'recovery_changed', sequence: 1, session: 0, inspection };
  const script = `setTimeout(() => process.stdout.write(JSON.stringify(${JSON.stringify(frame)})+'\\n'), 20); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  try {
    const event = await new Promise((resolve, reject) => {
      worker.once('event', resolve);
      worker.once('disconnect', () => reject(new Error('Unexpected disconnect')));
      setTimeout(() => reject(new Error('Events timed out')), 3000).unref();
    });
    assert.deepEqual(event.inspection.recovery, { state: 'interrupted', kind: 'rebuild' });
  } finally { await worker.close(); }
});

test('applies the frame limit to each message when pipes combine messages', async () => {
  const { EventEmitter } = require('node:events');
  const { PassThrough } = require('node:stream');
  const { WorkerClient } = require('../dist/worker-client.js');
  const child = Object.assign(new EventEmitter(), {
    stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(),
  });
  const worker = new WorkerClient(child);
  const seen = [];
  worker.on('event', frame => seen.push(frame.sequence));
  const update = {
    status: 'available', version: '9.0.0',
    notes: Array.from({ length: 20 }, () => '漢'.repeat(360)),
  };
  const frame = sequence => JSON.stringify({ event: 'update_checked', sequence, session: 0, update })
    .replaceAll('漢', String.raw`\u6f22`) + '\n';
  const first = frame(1);
  const second = frame(2);
  assert.ok(first.length < 65536 && second.length < 65536 && first.length + second.length > 65536);
  child.stdout.write(first.slice(0, 20000));
  child.stdout.write(first.slice(20000) + second);
  child.emit('close', 0);
  await worker.close();
  assert.deepEqual(seen, [1, 2]);
});

test('waits for a save transaction beyond the ordinary request timeout', async () => {
  const { spawn } = require('node:child_process');
  const { WorkerClient } = require('../dist/worker-client.js');
  const reply = JSON.stringify(JSON.stringify({ id: 1, result: { status: 'ok' } }) + '\n');
  const script = `process.stdin.once('data', () => setTimeout(() => process.stdout.write(${reply}), 50)); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]), 20);
  try {
    assert.deepEqual(await worker.request('import_save', {}, null), { status: 'ok' });
  } finally { await worker.close(); }
});

test('job frames carry a validated view, keep the older fields working and drop a worker that sends a bad view', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const view = { kind: 'rebuild', title: 'Rebuilding', step: 'lift', fraction: 0.2,
    steps: [{ id: 'lift', title: 'Translate the Code', state: 'running', fraction: 0.4, detail: '4 of 10' }],
    eta: null, lines: ['a line'], error: '' };
  const run = async frames => {
    const script = `setTimeout(() => { for (const f of ${JSON.stringify(frames)}) process.stdout.write(JSON.stringify(f)+'\\n'); }, 20); process.stdin.resume()`;
    const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
    const seen = [];
    worker.on('event', frame => seen.push(frame));
    await Promise.race([once(worker, 'disconnect').then(() => 'disconnect'), new Promise(resolve => setTimeout(() => resolve('timeout'), 400))]);
    await worker.close();
    return seen;
  };
  const good = await run([{ event: 'job_started', sequence: 1, session: 1 },
    { event: 'job_progress', sequence: 2, session: 1, fraction: 0.1, step: 'lift' },
    { event: 'job_progress', sequence: 3, session: 1, ...view },
    { event: 'job_ended', sequence: 4, session: 1, result: 'failed', outcome: 'failed', view }]);
  assert.deepEqual(good.map(frame => frame.event), ['job_started', 'job_progress', 'job_progress', 'job_ended']);
  assert.equal(good[1].view, undefined);
  assert.deepEqual(good[2].view, view);
  assert.deepEqual(good[3].view, view);
  const badProgress = await run([{ event: 'job_started', sequence: 1, session: 1 },
    { event: 'job_progress', sequence: 2, session: 1, ...view, lines: Array(7).fill('x') }]);
  assert.deepEqual(badProgress.map(frame => frame.event), ['job_started']);
  const badEnd = await run([{ event: 'job_started', sequence: 1, session: 1 },
    { event: 'job_ended', sequence: 2, session: 1, result: 'failed', outcome: 'failed', view: { ...view, eta: 0 } }]);
  assert.deepEqual(badEnd.map(frame => frame.event), ['job_started']);
});

test('the hello request carries the update flags only when they were accepted', () => {
  const { helloRequest } = require('../dist/worker-client.js');
  assert.deepEqual(helloRequest(), { protocol: 1 });
  assert.deepEqual(helloRequest({ continueUpdate: null, rolledBack: null }), { protocol: 1 });
  assert.deepEqual(helloRequest({ continueUpdate: '0.29.1', rolledBack: '0.30.0' }), { protocol: 1, continue_update: '0.29.1', rolled_back: '0.30.0' });
  assert.deepEqual(helloRequest({ rolledBack: '0.30.0' }), { protocol: 1, rolled_back: '0.30.0' });
});

test('the installed bootstrap imports from the app alone when the app is the source', t => {
  const { spawnSync } = require('node:child_process');
  const { installedBootstrap } = require('../dist/worker-client.js');
  const python = process.platform === 'win32' ? 'python' : 'python3';
  const version = spawnSync(python, ['-c', 'import sys; print(sys.version_info[0], sys.version_info[1])'], { encoding: 'utf8' });
  if (version.status !== 0) return t.skip('no Python');
  const [major, minor] = version.stdout.trim().split(' ');
  const script = installedBootstrap.replace('(3, 14)', `(${major}, ${minor})`);
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-bootstrap-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const app = path.join(base, 'app', '0.31.0');
  const resources = path.join(base, 'resources');
  for (const folder of [app, resources]) {
    fs.mkdirSync(path.join(folder, 'launcher'), { recursive: true });
    fs.writeFileSync(path.join(folder, 'launcher', '__init__.py'), '');
  }
  fs.writeFileSync(path.join(app, 'launcher', 'worker.py'), "import json, sys\nprint(json.dumps([sys.path[:3], sys.argv[1:], 'app']))\n");
  fs.writeFileSync(path.join(resources, 'launcher', 'worker.py'), "import json, sys\nprint(json.dumps([sys.path[:3], sys.argv[1:], 'resources']))\n");
  const run = source => JSON.parse(spawnSync(python, ['-I', '-c', script, source, app, '--app-version', '0.31.0', '--root', base], { encoding: 'utf8' }).stdout);
  const tools = path.join(app, 'tools');
  const fromApp = run(app);
  assert.deepEqual(fromApp[0].slice(0, 2), [app, tools]);
  assert.deepEqual(fromApp.slice(1), [['--app-version', '0.31.0', '--root', base], 'app']);
  assert.deepEqual(run(resources)[0], [resources, app, tools]);
  assert.equal(run(resources)[2], 'resources');
});

test('gives the hello with a start field the time of the lock wait', () => {
  const { helloRequest, helloTimeout } = require('../dist/worker-client.js');
  assert.equal(helloTimeout(helloRequest()), undefined);
  assert.equal(helloTimeout(helloRequest({ continueUpdate: '0.29.1' })), 30000);
  assert.equal(helloTimeout(helloRequest({ rolledBack: '0.30.0' })), 30000);
});

test('keeps the connection for the events of an update apply, which belong to no session', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const frames = [
    { event: 'job_started', sequence: 1, session: 1 },
    { event: 'update_apply_failed', sequence: 2, session: 0, version: '0.31.0', reason: 'stage_failed' },
    { event: 'job_ended', sequence: 3, session: 1, result: 'ok', outcome: 'complete' },
    { event: 'update_applied', sequence: 4, session: 0, version: '0.31.0', old: '0.30.0', nonce: '0'.repeat(32) }
  ];
  const script = `setTimeout(() => process.stdout.write(${JSON.stringify(frames.map(frame => JSON.stringify(frame) + '\n').join(''))}), 20); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  const seen = [];
  await new Promise((resolve, reject) => {
    worker.on('event', frame => { seen.push(frame.event); if (seen.length === frames.length) resolve(); });
    worker.once('disconnect', () => reject(new Error('disconnected')));
  });
  assert.deepEqual(seen, frames.map(frame => frame.event));
  await worker.close();
  const wrong = new WorkerClient(spawn(process.execPath, ['-e',
    "setTimeout(() => process.stdout.write(JSON.stringify({event:'update_applied',sequence:1,session:1})+'\\n'), 20); process.stdin.resume()"]));
  await once(wrong, 'disconnect');
  await wrong.close();
});

test('events that arrive in the same read as the hello reply reach a listener attached after it', async () => {
  const { spawn } = require('node:child_process');
  const { WorkerClient } = require('../dist/worker-client.js');
  const script = `process.stdin.once('data', data => { const id = JSON.parse(String(data).split('\\n')[0]).id;
    process.stdout.write(JSON.stringify({id, result:{protocol:1,version:'0.31.0',lock:'held',capabilities:['inspect'],update_waiting:false,continue_update:'0.30.0'}})+'\\n' +
      JSON.stringify({event:'job_started',sequence:1,session:1})+'\\n' +
      JSON.stringify({event:'job_progress',sequence:2,session:1,fraction:0.5,step:'lift'})+'\\n'); }); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  const { parseHandshake } = require('../dist/worker-protocol.js');
  worker.handshake = parseHandshake(await worker.request('hello', { protocol: 1 }));
  await new Promise(resolve => setImmediate(resolve));
  const seen = [];
  const attached = new Promise(resolve => worker.on('event', frame => { seen.push(frame.event); if (seen.length === 2) resolve(); }));
  assert.deepEqual(seen, [], 'nothing is delivered inside the call that attaches the listener');
  const lost = new Promise((_, reject) => setTimeout(() => reject(new Error(`only ${seen.join(',') || 'nothing'} arrived`)), 1500).unref());
  await Promise.race([attached, lost]).finally(() => worker.kill());
  assert.deepEqual(seen, ['job_started', 'job_progress']);
  assert.equal(worker.handshake.continueUpdate, '0.30.0');
  await worker.close();
});

test('events that follow the first listener are delivered once and in order, also across a second listener', async () => {
  const { spawn } = require('node:child_process');
  const { WorkerClient } = require('../dist/worker-client.js');
  const frames = [{ event: 'job_started', sequence: 1, session: 1 }, { event: 'job_ended', sequence: 2, session: 1, result: 'ok', outcome: 'complete' },
    { event: 'update_apply_failed', sequence: 3, session: 0, version: '0.31.0', reason: 'apply_failed' }];
  const script = `setTimeout(() => process.stdout.write(${JSON.stringify(frames.map(frame => JSON.stringify(frame) + '\n').join(''))}), 20); process.stdin.resume()`;
  const worker = new WorkerClient(spawn(process.execPath, ['-e', script]));
  const first = [];
  const second = [];
  await new Promise(resolve => {
    worker.on('event', frame => { first.push(frame.event); if (first.length === frames.length) resolve(); });
    worker.on('event', frame => second.push(frame.event));
  });
  assert.deepEqual(first, frames.map(frame => frame.event));
  assert.deepEqual(second, first.slice(0, second.length));
  assert.equal(worker.listenerCount('event'), 2);
  await worker.close();
});

test('an applied event with a bad nonce or version drops the connection, a good one carries its parsed fields', async () => {
  const { spawn } = require('node:child_process');
  const { once } = require('node:events');
  const { WorkerClient } = require('../dist/worker-client.js');
  const run = async frame => {
    const worker = new WorkerClient(spawn(process.execPath, ['-e',
      `setTimeout(() => process.stdout.write(${JSON.stringify(JSON.stringify(frame) + '\n')}), 20); process.stdin.resume()`]));
    const seen = [];
    worker.on('event', received => seen.push(received));
    await Promise.race([once(worker, 'disconnect'), new Promise(resolve => setTimeout(resolve, 300))]);
    await worker.close();
    return seen;
  };
  const good = { event: 'update_applied', sequence: 1, session: 0, version: '0.31.0', old: '0.30.0', nonce: 'a'.repeat(32) };
  const [seen] = await run(good);
  assert.deepEqual(seen.applied, { version: '0.31.0', old: '0.30.0', nonce: 'a'.repeat(32) });
  assert.deepEqual(await run({ ...good, nonce: 'zz' }), []);
  assert.deepEqual(await run({ ...good, old: '../x' }), []);
  assert.deepEqual(await run({ event: 'update_apply_failed', sequence: 1, session: 0, version: '0.31.0', reason: 'busy' }), []);
});
