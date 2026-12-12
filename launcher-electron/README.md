# Electron launcher development test

This development build uses a persistent Python worker for inspection, Play, first-run game installation and rebuilds.
It requires the selected launcher installation to have its app and Python runtime. The installed launcher still handles
provisioning and updates. This test build leaves session reports and consent questions with the installed launcher.
Waiting updates are shown but must be applied with the installed launcher. On an abnormal exit, a compatible installed launcher can pick up the crash-log offer marker next time it
opens, while the log still matches that session. Showing and sending the offer remain with the installed launcher.

On Linux, from this directory, run `npm ci` and then `npm start`. Set `NX2SARIA_PYTHON` to a Python interpreter able to
import the launcher dependencies if the default `python3` is not suitable. Select the existing launcher root containing
`data/launcher.json`, not the game folder. Test with the real game only on a copy of an installation.

For a manual test, check discovery and selection, Play twice, hide and restore when enabled, closing the window during a
game, and manually rebuilding. For first run, select an already provisioned launcher without a ready game and verify
the proposed source, destination, disk space, prerequisites and preferences. The Windows ZIP uses Python 3.14 and the build tools from the selected installation. Use the current NX2Saria
installer for a first installation and the installed launcher to update or repair an older one. After testing, copy
`data/logs/launcher-electron.log`, `data/logs/launcher.log` and the game's log to the usual private log folder.
In this test build, only the last session's summary stays available for the installed launcher to send when it
next opens with session reports on.

`npm test` runs the TypeScript tests. `npm run test:ui` opens Electron windows against temporary installations and
synthetic executables; it never runs the real game. On Linux, outside CI, the Node tests (`npm test`, `npm run test:ui`
and each script of `ui-tests`) start themselves again under `xvfb-run -a` (install xvfb) without your session's
`DISPLAY`, `WAYLAND_DISPLAY` and `XAUTHORITY` and with your session bus off, so no window opens on your desktop, not even
one a program like `xdg-open` would ask your desktop for; without xvfb-run they stop with one line and run nothing. Set
`NX2SARIA_TESTS_REAL_DISPLAY=1` to use your desktop on purpose.

The private Linux x86-64 archive runs as `./NX2Saria-Electron-Teste` from its extracted folder and uses the Python
3.14 and tools in the selected AppImage installation. Close the installed launcher first so the worker can
acquire the lock. The archive's Portuguese instructions give the real test steps and log locations.
