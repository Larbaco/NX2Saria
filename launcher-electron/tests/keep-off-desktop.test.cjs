const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const guard = require('../keep-off-desktop.cjs');

const GUARD = path.resolve(__dirname, '..', 'keep-off-desktop.cjs');
const linux = { skip: process.platform !== 'linux' && 'needs Linux and a POSIX shell' };
const GOING = 'launcher-electron: the tests run under xvfb-run, not on this desktop ' +
  '(NX2SARIA_TESTS_REAL_DISPLAY=1 keeps the desktop)';
const REFUSED = 'launcher-electron: no xvfb-run, so the tests do not run on this desktop ' +
  '(install xvfb, or set NX2SARIA_TESTS_REAL_DISPLAY=1 to use the desktop on purpose)';
// What the guard says, leaving out anything Node itself writes to stderr (a warning about an experimental API, say).
const ours = text => text.split('\n').filter(line => line.startsWith('launcher-electron:')).join('\n');
const found = () => '/usr/bin/xvfb-run';
const absent = () => null;
// A desktop session as plan() sees it. The processes below get names that lead nowhere instead.
const session = {
  PATH: '/usr/bin', HOME: '/home/player', DISPLAY: ':0', WAYLAND_DISPLAY: 'wayland-0',
  XAUTHORITY: '/home/player/.Xauthority', XDG_SESSION_TYPE: 'wayland',
  DBUS_SESSION_BUS_ADDRESS: 'unix:path=/run/user/1000/bus',
};
const nowhere = {
  DISPLAY: ':not-a-display', WAYLAND_DISPLAY: 'wayland-not-a-display', XAUTHORITY: '/nonexistent/Xauthority',
  XDG_SESSION_TYPE: 'wayland', DBUS_SESSION_BUS_ADDRESS: 'unix:path=/nonexistent/bus',
};

test('on Linux outside CI the command starts again under xvfb-run, away from the session display', () => {
  const env = { ...session };
  const decision = guard.plan({ platform: 'linux', env, find: found });
  assert.equal(decision.xvfbRun, '/usr/bin/xvfb-run');
  for (const name of ['DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY']) assert.ok(!(name in decision.env), name);
  assert.equal(decision.env.NX2SARIA_TESTS_XVFB, '1');
  assert.equal(decision.env.XDG_SESSION_TYPE, 'x11');
  assert.equal(decision.env.GDK_BACKEND, 'x11');
  assert.equal(decision.env.ELECTRON_OZONE_PLATFORM_HINT, 'x11');
  assert.equal(decision.env.DBUS_SESSION_BUS_ADDRESS, 'disabled:', "the session bus is the desktop's too");
  assert.equal(decision.env.HOME, '/home/player');
  assert.deepEqual(env, session, 'the environment it was given stays as it was');
});

test('a shell with no display at all starts again too: the windows need one and xvfb-run gives it', () => {
  const decision = guard.plan({ platform: 'linux', env: { PATH: '/usr/bin' }, find: found });
  assert.equal(decision.xvfbRun, '/usr/bin/xvfb-run');
});

test('without xvfb-run it refuses and says how to go on, instead of using the desktop', () => {
  const decision = guard.plan({ platform: 'linux', env: session, find: absent });
  assert.match(decision.refuse, /no xvfb-run/);
  assert.match(decision.refuse, /NX2SARIA_TESTS_REAL_DISPLAY=1/);
  assert.equal(decision.run, undefined);
  assert.equal(decision.xvfbRun, undefined);
});

test('Windows, macOS, CI, a run that asks for the desktop and a run already under xvfb-run go on as they are', () => {
  const cases = [
    { platform: 'win32', env: session }, { platform: 'darwin', env: session },
    { platform: 'linux', env: { ...session, CI: 'true' } },
    { platform: 'linux', env: { ...session, NX2SARIA_TESTS_REAL_DISPLAY: '1' } },
    { platform: 'linux', env: { ...session, NX2SARIA_TESTS_XVFB: '1' } },
  ];
  for (const { platform, env } of cases) {
    assert.deepEqual(guard.plan({ platform, env, find: absent }), { run: true }, `${platform} ${Object.keys(env).join()}`);
  }
});

test('only NX2SARIA_TESTS_REAL_DISPLAY=1 asks for the desktop, and an empty CI is not CI', () => {
  for (const extra of [{ NX2SARIA_TESTS_REAL_DISPLAY: '0' }, { NX2SARIA_TESTS_REAL_DISPLAY: 'true' },
    { NX2SARIA_TESTS_REAL_DISPLAY: '' }, { CI: '' }]) {
    const decision = guard.plan({ platform: 'linux', env: { ...session, ...extra }, find: found });
    assert.ok(decision.xvfbRun, JSON.stringify(extra));
  }
});

test('the command that starts again is this one, with its flags and arguments', () => {
  const calls = [];
  const said = [];
  guard.keepOffTheDesktop({
    platform: 'linux', env: session, find: found, command: ['/usr/bin/node', '--test', 'a.cjs'],
    exec: (...call) => calls.push(call), say: line => said.push(line), leave: code => assert.fail(`left with ${code}`),
  });
  assert.equal(calls.length, 1);
  const [file, args, env] = calls[0];
  assert.equal(file, '/usr/bin/xvfb-run');
  assert.deepEqual(args, ['xvfb-run', '-a', '--', '/usr/bin/node', '--test', 'a.cjs']);
  assert.equal(env.NX2SARIA_TESTS_XVFB, '1');
  assert.ok(!('DISPLAY' in env));
  assert.deepEqual(said, [GOING]);
});

test('nothing starts again and nothing is said when the run goes on as it is', () => {
  const said = [];
  guard.keepOffTheDesktop({
    platform: 'linux', env: { ...session, CI: 'true' }, find: absent, exec: () => assert.fail('started again'),
    say: line => said.push(line), leave: code => assert.fail(`left with ${code}`),
  });
  assert.deepEqual(said, []);
});

test('the run stops with 2 when it must not use the desktop and cannot start xvfb-run', () => {
  for (const [why, options, pattern] of [
    ['no xvfb-run', { find: absent }, /no xvfb-run/],
    ['exec fails', { find: found, exec() { throw new Error('EACCES'); } }, /did not start \(EACCES\)/],
    ['no execve', { find: found, exec: null }, /no process\.execve/],
  ]) {
    const said = [];
    const left = [];
    guard.keepOffTheDesktop({
      platform: 'linux', env: session, command: ['node'], say: line => said.push(line), leave: code => left.push(code),
      ...options,
    });
    assert.deepEqual(left, [2], why);
    assert.match(said.at(-1), pattern, why);
    assert.match(said.at(-1), /not run on this desktop/, why);
  }
});

const modes = { skip: process.platform === 'win32' && 'file modes do not decide on Windows' };

test('onPath finds an executable file, skipping empty entries, folders and files that cannot run', modes, t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-on-path-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const folder = name => { const made = path.join(dir, name); fs.mkdirSync(made); return made; };
  const [plain, directory, real] = [folder('plain'), folder('directory'), folder('real')];
  fs.writeFileSync(path.join(plain, 'xvfb-run'), '', { mode: 0o644 });
  fs.mkdirSync(path.join(directory, 'xvfb-run'));
  fs.writeFileSync(path.join(real, 'xvfb-run'), '', { mode: 0o755 });
  const PATH = ['', plain, directory, real].join(path.delimiter);
  assert.equal(guard.onPath('xvfb-run', { PATH }), path.join(real, 'xvfb-run'));
  assert.equal(guard.onPath('xvfb-run', { PATH: [plain, directory].join(path.delimiter) }), null);
  assert.equal(guard.onPath('xvfb-run', {}), null);
});

// A stand-in for xvfb-run: it records how it was called, then runs the command on a display of its own, the way
// xvfb-run does. Nothing here starts an X server or connects to one.
function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nx2-keep-off-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const bin = path.join(dir, 'bin');
  const none = path.join(dir, 'none');
  fs.mkdirSync(bin);
  fs.mkdirSync(none);
  const log = path.join(dir, 'xvfb-run.log');
  fs.writeFileSync(path.join(bin, 'xvfb-run'), [
    '#!/bin/sh',
    '{ echo call; printf "%s\\n" "$@"; } >> "$XVFB_RUN_LOG"',
    '[ "$1" = -a ] && [ "$2" = -- ] || exit 64',
    'shift 2',
    'exec env DISPLAY=:77 XAUTHORITY=/tmp/xvfb-run.fake/Xauthority "$@"',
    '',
  ].join('\n'), { mode: 0o755 });
  const probe = path.join(dir, 'probe.cjs');
  fs.writeFileSync(probe, [
    `require(${JSON.stringify(GUARD)});`,
    'const names = ["DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE", "GDK_BACKEND",',
    '  "ELECTRON_OZONE_PLATFORM_HINT", "DBUS_SESSION_BUS_ADDRESS", "NX2SARIA_TESTS_XVFB"];',
    'console.log(JSON.stringify({ env: Object.fromEntries(names.map(name => [name, process.env[name] ?? null])),',
    '  args: process.argv.slice(2) }));',
    'process.exitCode = Number(process.env.PROBE_EXIT || 0);',
    '',
  ].join('\n'));
  const environment = extra => ({
    PATH: `${bin}${path.delimiter}${process.env.PATH}`, HOME: dir, XVFB_RUN_LOG: log, ...extra,
  });
  const start = (extra, args = []) =>
    spawnSync(process.execPath, [probe, ...args], { encoding: 'utf8', env: environment(extra) });
  const calls = () => (fs.existsSync(log) ?
    fs.readFileSync(log, 'utf8').split('\n').filter(line => line === 'call').length : 0);
  return { dir, bin, none, log, probe, environment, start, calls };
}

test('a script started from a desktop shell runs again under xvfb-run, on a display of its own', linux, t => {
  const { start, log, probe } = fixture(t);
  const run = start(nowhere, ['one', '--two']);
  assert.equal(run.status, 0, run.stderr);
  assert.deepEqual(JSON.parse(run.stdout), {
    env: {
      DISPLAY: ':77', WAYLAND_DISPLAY: null, XAUTHORITY: '/tmp/xvfb-run.fake/Xauthority', XDG_SESSION_TYPE: 'x11',
      GDK_BACKEND: 'x11', ELECTRON_OZONE_PLATFORM_HINT: 'x11', DBUS_SESSION_BUS_ADDRESS: 'disabled:',
      NX2SARIA_TESTS_XVFB: '1',
    },
    args: ['one', '--two'],
  });
  assert.equal(ours(run.stderr), GOING);
  assert.deepEqual(fs.readFileSync(log, 'utf8').trim().split('\n'),
    ['call', '-a', '--', process.execPath, probe, 'one', '--two']);
});

test('the exit code of the test is the exit code of the run', linux, t => {
  const { start } = fixture(t);
  assert.equal(start({ ...nowhere, PROBE_EXIT: '7' }).status, 7);
});

test('with no xvfb-run nothing runs: one line, exit code 2, and the test never starts', linux, t => {
  const { probe, none, dir, log } = fixture(t);
  const run = spawnSync(process.execPath, [probe], { encoding: 'utf8', env: { PATH: none, HOME: dir, ...nowhere } });
  assert.equal(run.status, 2);
  assert.equal(run.stdout, '', 'the test did not start');
  assert.equal(ours(run.stderr), REFUSED);
  assert.ok(!fs.existsSync(log));
});

test('CI, NX2SARIA_TESTS_REAL_DISPLAY=1 and a run already under xvfb-run keep the display they were given', linux, t => {
  const { start, calls } = fixture(t);
  for (const extra of [{ CI: 'true' }, { NX2SARIA_TESTS_REAL_DISPLAY: '1' }, { NX2SARIA_TESTS_XVFB: '1' }]) {
    const run = start({ ...nowhere, ...extra });
    assert.equal(run.status, 0, run.stderr);
    assert.equal(JSON.parse(run.stdout).env.DISPLAY, ':not-a-display', JSON.stringify(extra));
    assert.equal(JSON.parse(run.stdout).env.WAYLAND_DISPLAY, 'wayland-not-a-display', JSON.stringify(extra));
    assert.equal(JSON.parse(run.stdout).env.DBUS_SESSION_BUS_ADDRESS, 'unix:path=/nonexistent/bus', JSON.stringify(extra));
    assert.equal(ours(run.stderr), '', JSON.stringify(extra));
  }
  assert.equal(calls(), 0, 'xvfb-run was never called');
});

test('preloaded, it starts a whole node --test run again once, and the test files inside do not', linux, t => {
  const { dir, environment, calls, log } = fixture(t);
  const inner = path.join(dir, 'inner.test.cjs');
  fs.writeFileSync(inner, [
    "const test = require('node:test');",
    "const assert = require('node:assert/strict');",
    "test('it runs on the display xvfb-run gave', () => {",
    "  assert.equal(process.env.DISPLAY, ':77');",
    '  assert.equal(process.env.WAYLAND_DISPLAY, undefined);',
    "  assert.equal(process.env.NX2SARIA_TESTS_XVFB, '1');",
    '});',
    '',
  ].join('\n'));
  const run = spawnSync(process.execPath, ['--require', GUARD, '--test', inner],
    { encoding: 'utf8', env: environment(nowhere), cwd: dir });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.equal(calls(), 1, 'one xvfb-run for the runner, none for the test file');
  assert.deepEqual(fs.readFileSync(log, 'utf8').trim().split('\n'),
    ['call', '-a', '--', process.execPath, '--require', GUARD, '--test', inner]);
});

test('every script of ui-tests that opens a window starts with the guard', () => {
  const folder = path.join(__dirname, '..', 'ui-tests');
  const scripts = fs.readdirSync(folder).filter(name => name.endsWith('-synthetic.cjs'));
  assert.ok(scripts.includes('layout-synthetic.cjs') && scripts.includes('update-e2e-synthetic.cjs'), scripts.join());
  for (const name of scripts) {
    const first = fs.readFileSync(path.join(folder, name), 'utf8').split('\n')[0];
    assert.equal(first, "require('../keep-off-desktop.cjs');", name);
  }
});

test('the rest of ui-tests is two helpers and the one script that opens no window', () => {
  const others = fs.readdirSync(path.join(__dirname, '..', 'ui-tests')).filter(name => !name.endsWith('-synthetic.cjs'));
  // published-crash-offer-synthetic.py drives the worker over its protocol with a stand-in game: no Electron, no Tk.
  assert.deepEqual(others.sort(), ['gamebanana-fixture.cjs', 'published-crash-offer-synthetic.py', 'synthetic-install.cjs']);
});

test('npm test preloads the guard for the whole node --test run', () => {
  const { scripts } = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
  assert.match(scripts.test, /node --require \.\/keep-off-desktop\.cjs --test tests\/\*\.test\.cjs$/);
});
