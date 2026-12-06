const assert = require('node:assert/strict');
const test = require('node:test');
const { startupArguments, updateArguments, playWindowArgument } = require('../dist/command-line');

test('reads the uninstall flag and one absolute dump folder', () => {
  assert.deepEqual(startupArguments([], 'linux'), { uninstall: 'absent', from: null, fromState: 'absent' });
  assert.deepEqual(startupArguments(['--no-sandbox', '.', '--uninstall', '--from', '/dumps here'], 'linux'),
    { uninstall: 'accepted', from: '/dumps here', fromState: 'accepted' });
  assert.deepEqual(startupArguments(['--from=C:\\dumps'], 'win32'),
    { uninstall: 'absent', from: 'C:\\dumps', fromState: 'accepted' });
});

test('refuses values on the uninstall flag and unusable dump folders', () => {
  assert.equal(startupArguments(['--uninstall=yes'], 'linux').uninstall, 'invalid');
  assert.equal(startupArguments(['--uninstall', '--uninstall=1'], 'linux').uninstall, 'invalid');
  assert.equal(startupArguments(['--uninstaller'], 'linux').uninstall, 'absent');
  for (const args of [['--from'], ['--from='], ['--from', 'relative'], ['--from', '--uninstall'],
    ['--from', '/one', '--from', '/two'], ['--from=/a\nb'], ['--from', '/' + 'a'.repeat(4096)]]) {
    const result = startupArguments(args, 'linux');
    assert.equal(result.from, null, args.join(' '));
    assert.equal(result.fromState, 'invalid', args.join(' '));
  }
  assert.equal(startupArguments(['--from', '\\dumps'], 'win32').fromState, 'invalid');
});

test('reads the update flags in both spellings and ignores the Tk offer flag', () => {
  assert.deepEqual(updateArguments([]), { continueUpdate: null, continueUpdateState: 'absent', rolledBack: null, rolledBackState: 'absent' });
  assert.deepEqual(updateArguments(['--no-sandbox', '.', '--continue-update', '0.29.1', '--rolled-back=v0.30.0-rc.1+b2', '--offer-electron']),
    { continueUpdate: '0.29.1', continueUpdateState: 'accepted', rolledBack: 'v0.30.0-rc.1+b2', rolledBackState: 'accepted' });
  assert.deepEqual(updateArguments(['--continue-update=1.0']),
    { continueUpdate: '1.0', continueUpdateState: 'accepted', rolledBack: null, rolledBackState: 'absent' });
  assert.deepEqual(updateArguments(['--offer-electron']), updateArguments([]));
  assert.deepEqual(startupArguments(['--continue-update', '1.0', '--rolled-back', '0.9'], 'linux'), startupArguments([], 'linux'));
});

test('refuses missing, repeated, malformed and oversized versions', () => {
  for (const args of [['--continue-update'], ['--continue-update='], ['--continue-update', '--rolled-back', '1.0'], ['--continue-update', 'one'],
    ['--continue-update', '1.0', '--continue-update', '1.1'], ['--continue-update=1.0\n'], ['--continue-update', '../1.0'],
    ['--continue-update', '1.0 ; rm'], ['--continue-update', '1.' + '0'.repeat(80)], ['--continue-update', '']]) {
    const result = updateArguments(args);
    assert.equal(result.continueUpdate, null, args.join(' '));
    assert.equal(result.continueUpdateState, 'invalid', args.join(' '));
  }
  const rolled = updateArguments(['--rolled-back', 'x', '--continue-update', '0.1']);
  assert.deepEqual([rolled.rolledBack, rolled.rolledBackState, rolled.continueUpdate], [null, 'invalid', '0.1']);
  assert.equal(updateArguments(['--rolled-backs', '1.0']).rolledBackState, 'absent');
});

test('reads the play window reason in both spellings and refuses any other', () => {
  assert.deepEqual(playWindowArgument([]), { reason: null, state: 'absent' });
  assert.deepEqual(playWindowArgument(['--no-sandbox', '.', '--play-window', 'mods_build']), { reason: 'mods_build', state: 'accepted' });
  assert.deepEqual(playWindowArgument(['--play-window=no_game']), { reason: 'no_game', state: 'accepted' });
  assert.deepEqual(playWindowArgument(['--play']), { reason: null, state: 'absent' });
  for (const args of [['--play-window'], ['--play-window='], ['--play-window', 'other'], ['--play-window', '--uninstall'],
    ['--play-window', 'no_game', '--play-window=mods_build'], ['--play-window=mods_build\n']]) {
    assert.deepEqual(playWindowArgument(args), { reason: null, state: 'invalid' }, args.join(' '));
  }
  assert.deepEqual(startupArguments(['--play-window', 'mods_build'], 'linux'), startupArguments([], 'linux'));
  assert.deepEqual(updateArguments(['--play-window', 'mods_build']), updateArguments([]));
});
