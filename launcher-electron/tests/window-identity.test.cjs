const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const { appUserModelId, windowIcon } = require('../dist/window-identity');

const repository = path.resolve(__dirname, '../..');

test('the window takes the same app user model id as the Tk launcher', () => {
  const winsys = fs.readFileSync(path.join(repository, 'launcher', 'winsys.py'), 'utf8');
  assert.ok(winsys.includes(`SetCurrentProcessExplicitAppUserModelID('${appUserModelId}')`));
});

test('the window icon is the one the application folder carries', () => {
  assert.equal(windowIcon(repository), path.join(repository, 'runtime', 'nx2saria.ico'));
  assert.equal(windowIcon(__dirname), null);
});
