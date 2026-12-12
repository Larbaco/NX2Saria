'use strict';
// Keeps the launcher's tests off the desktop they were started from.
//
// On Linux, outside CI, loading this file starts the same command again under `xvfb-run -a` without the session's
// DISPLAY, WAYLAND_DISPLAY and XAUTHORITY and with its session bus off, so no test window opens on the desktop of
// whoever ran it, directly or through the desktop's own programs. With no xvfb-run it stops with one line and runs
// nothing: it never falls back to the desktop. Other systems, CI and NX2SARIA_TESTS_REAL_DISPLAY=1 (a run that wants
// the desktop, on purpose) are left as they are. The command it starts carries NX2SARIA_TESTS_XVFB=1, which tells a
// nested guard that this run is already under xvfb-run.
//
// Put `require('../keep-off-desktop.cjs');` first in a script that opens a window, or preload it
// (`node --require ./keep-off-desktop.cjs --test tests/*.test.cjs`): either way the whole command starts again.
const fs = require('node:fs');
const path = require('node:path');

const REAL_DISPLAY = 'NX2SARIA_TESTS_REAL_DISPLAY';
const UNDER_XVFB = 'NX2SARIA_TESTS_XVFB';
// What ties a process to the desktop it was started from.
const DESKTOP = ['DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY'];
// What the command is told instead. Xvfb is an X11 server: saying so keeps a toolkit that prefers Wayland (Chromium's
// "auto", GTK) from looking for the desktop's compositor, which libwayland tries as wayland-0 when WAYLAND_DISPLAY is
// not set. The session bus is the desktop's too: an xdg-open from a test would ask the owner's file manager, over
// D-Bus, to open its window on his screen. The end-to-end tests turn the bus off for the same reason.
const PINNED = {
  XDG_SESSION_TYPE: 'x11', GDK_BACKEND: 'x11', ELECTRON_OZONE_PLATFORM_HINT: 'x11',
  DBUS_SESSION_BUS_ADDRESS: 'disabled:',
};

function onPath(name, env) {
  for (const folder of (env.PATH || '').split(path.delimiter)) {
    if (!folder) continue;
    const file = path.join(folder, name);
    try {
      fs.accessSync(file, fs.constants.X_OK);
      if (fs.statSync(file).isFile()) return file;
    } catch {}
  }
  return null;
}

// What to do with this process: `{ run: true }` to go on as it is, `{ refuse }` to stop with that line, or
// `{ xvfbRun, env }` to start the command again with that program and environment. Changes nothing itself.
function plan({ platform = process.platform, env = process.env, find = onPath } = {}) {
  if (platform !== 'linux' || env.CI || env[REAL_DISPLAY] === '1' || env[UNDER_XVFB] === '1') return { run: true };
  const xvfbRun = find('xvfb-run', env);
  if (!xvfbRun) {
    return { refuse: 'launcher-electron: no xvfb-run, so the tests do not run on this desktop (install xvfb, or ' +
      `set ${REAL_DISPLAY}=1 to use the desktop on purpose)` };
  }
  const inner = { ...env, ...PINNED, [UNDER_XVFB]: '1' };
  for (const name of DESKTOP) delete inner[name];
  return { xvfbRun, env: inner };
}

// `say` writes with write(2): process.stderr would leave a pipe non-blocking for the program that replaces this one,
// and the program would then fail its own writes with EAGAIN.
function keepOffTheDesktop({
  platform = process.platform, env = process.env, find = onPath,
  command = [process.execPath, ...process.execArgv, ...process.argv.slice(1)],
  exec = process.execve && process.execve.bind(process),
  say = line => fs.writeSync(2, `${line}\n`), leave = code => process.exit(code),
} = {}) {
  const decision = plan({ platform, env, find });
  if (decision.run) return;
  if (decision.refuse) {
    say(decision.refuse);
    leave(2);
    return;
  }
  say(`launcher-electron: the tests run under xvfb-run, not on this desktop (${REAL_DISPLAY}=1 keeps the desktop)`);
  try {
    if (!exec) throw new Error('this Node has no process.execve (22.15 or later)');
    exec(decision.xvfbRun, ['xvfb-run', '-a', '--', ...command], decision.env);
  } catch (error) {
    say(`launcher-electron: xvfb-run did not start (${error.message}), so the tests do not run on this desktop`);
    leave(2);
  }
}

module.exports = { plan, keepOffTheDesktop, onPath };
keepOffTheDesktop();
