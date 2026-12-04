const assert = require('node:assert/strict');
const test = require('node:test');
const { startupArguments } = require('../dist/command-line');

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
