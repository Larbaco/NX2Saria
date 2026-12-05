<!-- languages -->
**English** · [Português (Brasil)](pt-BR/troubleshooting.md) · [Русский](ru/troubleshooting.md) · [简体中文](zh-Hans/troubleshooting.md)
<!-- /languages -->

# Troubleshooting

Find what you see below. Each part says what to check, the line of the game's log that shows it, the setting that
helps, and when to open an issue. [Known issues](known-issues.md) lists the problems of the current release that we
already know, with what avoids them: look there too. The [Steam Deck guide](steam-deck.md) has what is particular to
the Deck.

## The logs

- **The game's log** is `logs\nx2saria.log` in the game folder (`logs/nx2saria.log` on Linux). The launcher's *Game
  Folder* row opens that folder. Each start of the game renames the logs before it: the last run's log becomes
  `nx2saria.1.log`, and so on up to `nx2saria.4.log`. After a crash, attach `nx2saria.log` before you start the game
  again, or `nx2saria.1.log` after.
- **The launcher's log** is `data\logs\launcher.log` in the launcher's folder: `%LOCALAPPDATA%\Programs\NX2Saria` on
  Windows, `~/.local/share/nx2saria` on Linux. *Settings > Open Logs Folder* in the launcher opens it. It is the one to
  attach for a problem with installing, updating or building.
- Lines below are quoted as the game writes them; `...` stands for the parts that change. Most lines start with
  `[host] `: search for the text after it.
- The log writes your account's folders and your computer's name short ([log privacy](log-privacy.md)). Still read a
  log before you attach it, and never attach game files or keys.

Settings named here are lines of `nx2saria.ini` in the game folder. The settings menu (F1, or Minus and Plus together
on a gamepad) writes that file; if it is not there yet, a new text file of that name works. A line takes effect at the
next start, or at once with Ctrl+F5 for the settings the menu does not mark *after restart*
([Controls](controls.md#reloading-nx2sariaini)).

## The game closes at start or in the opening cutscene

When the game ends on its own, the launcher's home screen says so, with a code:

- `The game ended with a fatal error (code 70): ...` or another code with the text of the `FATAL:` line near the end
  of the log. Code 70 is an error the game could not go on from; the FATAL line says which, often memory that ran out.
- Code 71: the game crashed. The log ends with a crash report that starts `FATAL: ... at host ...`.
- Code 72: the graphics device was lost: the GPU or its driver stopped. The log has
  `FATAL: vk: the GPU device was lost (seen at: ...)`, and the `vk:` lines before it say what the GPU was doing.

What to check:

1. **Memory on Windows.** When Windows ran out of memory it can promise, the launcher says `Windows ran out of memory
   it can promise (RAM plus page file), ...` and the log has `vk: system commit low: ...` lines before the end. Close
   programs that use a lot of memory, and set the page file as the
   [memory guidance](README-BuildKit.md#playing) says: on 16 GB of RAM, a fixed page file of 32768 MB. Before it gets
   there, the game shows *System memory is almost full, so the game may stop with an out-of-memory error.* when the
   memory stayed almost used up for 20 seconds, and the log has `ram_warn:` lines with the numbers (`ram_warning = 0`
   turns the notice off).
2. **The graphics device was lost (code 72).** Update the graphics driver first. On Linux, read the Radeon items of
   [Known issues](known-issues.md#graphics): on RX 400 and RX 500 cards, *Frame rate limit* at 30 makes the crash
   rarer. On RX 6000 with RADV the game already takes the mesh fallback by itself. `mesh_fallback = 1` makes the game
   draw its mesh programs as compute passes, as it does by itself on Intel cards, on RX 6000 with RADV, and on the Mesa
   releases of Known issues; the log then has a `vk: mesh fallback:` line. Whether that helps is worth saying in your
   issue.
3. **A program that is not part of the game.** When the crash report names a file of another program, the log says
   `... is not part of the game: a recording, overlay or capture program put it into the game. Close that program or
   turn off its Vulkan capture, then start the game again`. For the Vulkan layers of Bandicam and Mirillis Action!
   the log names the program and adds that `vk_layers_off = recording` in `nx2saria.ini` keeps them out of the game,
   with the program still running; the log's `vk: implicit layers` line lists every layer other programs put into the
   game. When the crash is on the thread that talks to RivaTuner Statistics Server, the report says so and `rtss = 0`
   keeps the game from calling it.
4. **The wrong dump.** The build stops with `this is not game version 1.1.1: ...` when the dump is another update:
   install update 1.1.1 on the console and dump the game again.

Open an issue when none of this applies, with `logs/nx2saria.log` of the run that ended. For code 72 on Linux, add
the kernel's lines after the crash (`journalctl -k -b`). After a crash the launcher can also send the log for you: it
asks *Send the log of this crash?* ([session reports](telemetry.md)).

## Black screen, or no picture

- **After changing display settings in the menu.** A change of *Fullscreen*, *Resolution*, *VSync* or *HDR output*
  opens *Keep these display settings?* after Apply; without an answer it goes back by itself after 15 seconds. F11
  switches borderless fullscreen on and off at any time.
- **On the wrong monitor.** `monitor` picks the one the window opens on: `auto` (the default), `primary`, a number, or
  part of the monitor's name. In a terminal opened in the game folder, `.\ocarina.exe --list-monitors` (PowerShell) or
  `./ocarina --list-monitors` (Linux) lists them. With `monitor` set, the log says which one it picks in a
  `gfx: NX2SARIA_MONITOR=... picks monitor ...` line.
- **On the wrong graphics card.** The log names the GPU the game uses in a `vk: using gpu ...` line. By default it
  takes a discrete card first; *Graphics card* in the settings menu, or `gpu_name` (part of the card's name), picks
  another one.
- **HDR.** When the display offers no HDR format, the picture stays SDR and the log says
  `hdr: the display offers no HDR10 format, so the picture stays SDR (...)`. On Windows, turn on *Use HDR* in the
  display settings first.
- **Start with the default settings.** Rename `nx2saria.ini` (to `nx2saria.ini.old`, say; not to `nx2navi.ini`,
  which the game renames back) and start the game: the log says `cfg: no settings file at ...` and every setting takes
  its default. If that helps, put your old lines back a few at a time to find the one that does it.
- **A pause, not a black screen.** The first start after an install, an update or a driver update can pause while
  shaders and pipelines are built ([below](#pauses-when-entering-an-area-or-after-an-update)).

If the picture stays black with the default settings, open an issue with the log. The README says that some
integrated AMD GPUs fail at the title screen; the log of such a PC helps.

## Low frame rate

1. **See where the time goes.** F10 (L3 and R3 together on a gamepad) shows the frame rate, then a full panel with
   the GPU's and processor's load, *GPU frame prep*, *Pipeline waits* and *Shader waits*. Every minute the log writes
   `frametime: ...: ... frames in ... s, mean ... fps, 1% low ... fps, over 25 ms ..., 50 ms ..., 100 ms ...`, with
   the causes of the slow frames on the next line, and the same for the whole run at the end (`frametime: exit: ...`).
2. **The quality preset.** The log says which preset the game picked for your PC and why: `preset: recommended ...:
   ...` and `preset: in use ... (...)`. *Settings > Screen > Picture > Quality preset* sets *Low* or *Medium*; *Scene
   resolution* and *Dynamic resolution* lower the 3D scene's size, *Resolution* the picture's
   ([Controls](controls.md#quality-presets), [Quality presets](presets.md)).
3. **The graphics card.** A laptop with two GPUs must use the discrete one: check the `vk: using gpu ...` line, and
   pick the card in *Graphics card* if it is the integrated one.
4. **Video memory.** When it is full the game shows *Video memory is full, so the game runs slowly.* with what to
   lower, and the log has `vram_warn: notice ...` and `mem_budget: video memory critical, ...` lines.
5. **The frame rate limit.** `fps_limit` is 60 by default. The *Low* preset sets 30 on an integrated GPU and 40 on a
   handheld, and the Steam Deck's profile sets 40; *Frame rate limit* in the menu changes it. A lower limit that the PC
   holds is smoother than a higher one it misses.
6. **On Linux.** A kernel older than 6.7 makes the game much slower: the log says `mem: write watch off: ...` instead
   of `mem: write watch on: ...`. On Mesa 26.2 and 26.3, Radeon cards with mesh shaders (RX 6000 and newer) draw part
   of the scene through the mesh fallback, which costs some frame rate (the `vk: mesh path:` line;
   [Known issues](known-issues.md#graphics)).

Frame rate that drops only in the pause menus on some Windows PCs is followed in
[issue #38](https://github.com/Larbaco/NX2Saria/issues/38): add your log there rather than in a new issue.

## Pauses when entering an area, or after an update

- **Shaders and pipelines.** The first visit to an area, and the first start after an install, an update or a driver
  update, can pause while shaders and pipelines are built; later starts read them from the caches. The log names
  long waits in `vk_pipeline: a pipeline a draw missed was usable after ... ms: ...` lines, and the `frametime:`
  lines count slow frames by cause (`pipeline`, `translation`, `texture` and others).
- **After an update** the launcher builds the shaders it knows ahead of time (*Prepare the Shaders*, with
  `Built ... of ... shaders for your graphics card`), so that play stops for them less often.
- **On NVIDIA**, when the shaders are built again at every start, the driver's shader cache is full:
  [Known issues](known-issues.md#shaders-and-pipelines) says what to set.
- **A map of the pauses.** `stutter_map = 1` makes the game count its pauses by area and write the summary to the log
  every five minutes of play and at the end (`stutter map (exit): ...`). Attach that log to an issue about pauses.
- **Hyrule Field on 16 GB of RAM** can run out of memory: see the [memory guidance](README-BuildKit.md#playing).

## No sound

- **Check the log's `audio:` lines at start.** `audio: SDL device '...' opened, ...` says the sound has a device.
  `audio: no output device (...): mixing without sound` or `audio: SDL audio init failed (...): mixing without sound`
  says it has none: the game goes on, silent.
- **The device.** The game plays on the system's default playback device and follows it when it changes. `audio_device`
  names another one: a number, or part of its name. In a terminal opened in the game folder,
  `.\ocarina.exe --list-audio-devices` (PowerShell) or `./ocarina --list-audio-devices` (Linux) lists them.
  When the one named is not found, the log lists the devices and the game plays on the default
  ([Controls](controls.md#audio-output)).
- **The volume.** *Volume* in the settings menu (`volume`, 100 by default).
- **Only while the window is in the background.** `background_mute = 1` silences the game while its window does not
  have the focus; it is 0 by default. The log's `input: cursor_hide = ..., background_mute = ...` line says which.
- **No sound on purpose.** The environment variable `NX2SARIA_AUDIO=none` turns the sound off
  (`audio: NX2SARIA_AUDIO=none: mixing without a device`).

## The controller does not respond

- **Is it found?** The log says `input: no gamepad (keyboard only until one is connected)` when none is, and
  `input: gamepad "..." in use (...)` for the one the game reads. A gamepad switched on in play is found within a
  second, and the game reads the one pressed last.
- **Found, but not a gamepad.** `input: joystick "..." (...) has no gamepad mapping in SDL: not used (...)` means the
  controller needs an SDL mapping, which the environment variable `SDL_GAMECONTROLLERCONFIG` can give.
- **ZL and ZR.** Triggers count once the controller has reported them at rest for a whole second. A controller that
  reports a trigger held from the start keeps it off; the log says `input: gamepad "...": the ... trigger has read held
  for 10 s ...`.
- **The settings menu is open.** While it is open the game gets no input. F1, or Minus and Plus together, closes it.
- **The wrong buttons.** *Button layout* on the Controls tab decides which face button is the game's A: *Nintendo (A
  right)* by position, *Xbox (A bottom)* or *PlayStation (A bottom)* by label. *Reset all buttons* undoes remapping.
- **Particular controllers.** The Switch 2 Pro Controller on Windows needs a bridge program, and a DualShock 3 on
  Windows needs `ds3 = 1`: [Controls](controls.md#nintendo-switch-2-controllers) has both.
- **Gyro aim.** The log says `input: motion sensors on "..."` for a controller whose gyro the game reads, or
  `input: "..." has no gyro and accelerometer: ...`. *Motion controls* turns it on and off
  ([Controls](controls.md#gyro)).
- **Keyboard and mouse** count only while the game's window is in front.

## The update or the build stopped

- **The launcher's screen** says *The Update Stopped* (while downloading or checking the download) or *The Build
  Stopped*, with the error, and *Nothing in your game folder was changed.* when that is so. Choose *Try Again* first.
  If it stops again, *Copy Report* copies what happened: paste it into an issue with `launcher.log`.
- **The update check failed** (*Could not check*). GitHub's limit of requests answers `GitHub refused the request
  (rate limit); try again ...`; choose the row again later.
- **A download that does not match.** The launcher checks the size and SHA-256 of every file it downloads, and drops
  a file that does not match (`...: sha256 ..., expected ...`). *Try Again* downloads it again.
- **A certificate error.** The launcher's message ends with `Security software that scans encrypted connections
  (HTTPS or SSL scanning) or a proxy may be replacing the certificate: ...`, or names the PC's clock when it is wrong.
- **Disk space.** The game needs about 34 GB on its drive, and the launcher says how much is missing
  (`there is no room for ...`, `... has ... GB free and this build needs ... GB there: ...`).
- **The build tools do not start.** On Windows, `... the build tools are damaged, or security software blocks them`
  means the compiler could not run: see [Antivirus](#the-antivirus-removed-or-blocked-the-game).
- **On Linux, missing packages.** The build stops with `Missing Linux build tools or headers: ...` and the command
  that installs them for your distribution. NX2Saria does not install system packages itself.
- **The game is running.** `Close the game first: the update rebuilds it.`
- **A new version that does not start.** The launcher goes back to the version before it and says `Version ... did
  not start, so NX2Saria went back to ...`; it does not install that version again by itself. Attach `launcher.log`
  and `data\logs\crash.log` to an issue.
- **The launcher was closed during a build.** It says which task did not finish; Play starts the last finished build
  and *Rebuild the Game* finishes the rest.

## The antivirus removed or blocked the game

On Windows the launcher builds the game on your PC. Some security software treats that new program, or the build
tools making it, as suspect.

**What the launcher downloads:**

- updates of the launcher and of its Python runtime, from this project's releases on GitHub, each checked against the
  size and SHA-256 in the release's update manifest;
- the build tools (the compiler and its libraries, about 170 MB) from MSYS2's package server (`repo.msys2.org`, or
  `mirror.msys2.org`), each package checked against the SHA-256 the release lists in `toolchain.lock.json`, and one
  Python package (`zbic`) from PyPI, checked against the SHA-256 PyPI gives for it.

**What it builds on your PC:** `ocarina.exe` in the game folder, from your own dump. No one else has the same file:
it is new, unsigned, and has no reputation a scanner can look up, which is why some scanners hold it back or remove
it. A scanner that blocks the compiler makes the build stop with `... the build tools are damaged, or security
software blocks them`.

**Check what you downloaded.** Every release has `SHA256SUMS.txt` and a provenance attestation signed by GitHub:
[Verify your download](install.md#verify-your-download) shows how to check the setup or the AppImage. `ocarina.exe`
is built on your PC, so it is in no list: what can be checked is the files it was built from.

**Add an exception** only for files you checked. In Windows Security: *Virus & threat protection*, *Manage settings*
under *Virus & threat protection settings*, *Add or remove exclusions*, *Add an exclusion*, *Folder*. Add:

- the launcher's folder, `%LOCALAPPDATA%\Programs\NX2Saria` (the build tools are in its `toolchain` folder; when that
  path holds characters outside your system's code page, they are in `C:\NX2Saria\toolchain` instead);
- the game folder, which the launcher's *Game Folder* row shows.

Other security software has its own way to add a folder: see its documentation.

**When files were removed,** restore them from the scanner's quarantine (in Windows Security, *Protection history*)
after adding the exceptions, then start the game from the launcher. When the game's executable alone is gone and
cannot be restored, the launcher opens on its first screen: *Begin Installation* builds the game again from the files
of the last build (it asks for your dump first when *Game Dump* names none), and `launcher.log` says `compile: the game's executable is missing (ocarina.exe), so it is compiled
again`. If the game still does not start, open an issue with `launcher.log`.

## Opening an issue

Open an issue at https://github.com/Larbaco/NX2Saria/issues. Say which release, operating system, GPU and driver you
use and how to make it happen, and attach:

- `logs/nx2saria.log` of a run that shows the problem (`nx2saria.1.log` once the game has started again);
- `launcher.log` for a problem with installing, updating or building;
- for a wrong picture, a bug capture: F8 in the game saves the place, the picture and the settings
  ([bug captures](bug-capture.md)).

Never attach game files or keys.
