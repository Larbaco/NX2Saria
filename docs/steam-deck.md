<!-- languages -->
**English** · [Português (Brasil)](pt-BR/steam-deck.md) · [Русский](ru/steam-deck.md) · [简体中文](zh-Hans/steam-deck.md)
<!-- /languages -->

# Steam Deck

**No Steam Deck has been tested by this project.** This page says what the launcher and the game do when they run on
one, as their code is written. What only a Deck can show is listed at the end, under [Not tested](#not-tested). If you
play on a Deck, a log from it helps: see [Opening an issue](troubleshooting.md#opening-an-issue).

## Installing

The Deck runs the Linux release. In Desktop Mode:

1. Download **`NX2Saria-Linux-<version>-x86_64.AppImage`** from the
   [Releases page](https://github.com/Larbaco/NX2Saria/releases), make it executable and start it, as the
   [install guide](install.md#linux) says. It installs the launcher in `~/.local/share/nx2saria` and adds it to the
   Applications menu.
2. The launcher builds the game from your `.nup` dump, which needs a compiler and a few libraries. When they are
   missing, the build stops with `Missing Linux build tools or headers: ...` and the command for each system; for
   SteamOS in developer mode it names
   `sudo pacman -S --needed clang lld sdl3 opus libvpx dav1d zstd vulkan-headers vulkan-icd-loader`. NX2Saria does
   not install system packages itself, and whether that command is enough on a Deck has not been tried
   ([Not tested](#not-tested)).
3. The game needs about 34 GB free on the drive of its folder, which is `~/.local/share/nx2saria/game` by default.

SteamOS 3.8 has a kernel of Linux 6.7 or later, which the game needs ([Known issues](known-issues.md#linux-kernel)).

## Playing in Game Mode

*Customize Launcher > Add to Steam* in the launcher adds the game to your Steam library as *The Legend of Zelda:
Ocarina of Time (NX2Saria)*. Steam must be closed while it does: the row says so, and refuses with
`Steam is open. Close Steam fully, then select Add to Steam again.` otherwise. The shortcut starts the game without
the launcher's window; when the game is not built yet, or a mod needs a build, the launcher's window opens instead.

In Game Mode the launcher takes the gamepad's input as if its window were always in front.

## What the game sets on a Deck

**The device profile.** The game knows a Deck by its firmware (Valve's *Jupiter* or *Galileo*) or by `SteamDeck=1`,
which Steam sets. It then gives these defaults to every setting `nx2saria.ini` does not set:

| Setting | On a Deck |
|---|---|
| `fullscreen` | `1` |
| `window_size` | `1280x800` |
| `game_aspect` | `window` (the screen's 16:10) |
| `render_scale` | `game` |
| `vk_present` | `fifo` |
| `fps_limit` | `40` |
| `cores` | `4` (the game's six cores share the Deck's four) |
| `astc_bc` | `1` |
| `spin_handoff_us` | `30` |

The log says `cfg: device profile Steam Deck: defaults for the keys the settings file does not set
(NX2SARIA_DEVICE_PROFILE=desktop turns it off)`. `device_profile = desktop` in `nx2saria.ini` turns the profile off;
`deck` turns it on anywhere. These are starting points, not values measured on a Deck.

**The quality preset.** A handheld gets the *Low* preset whatever its GPU. On a Deck that is a 3D scene at 40 % of a
1080-line picture, anisotropic filtering 4, reduced foliage and a plainer filter to enlarge the scene; the frame rate
limit stays the profile's 40. The log says, among its `preset:` lines:

```
preset: recommended low: a handheld PC (Steam Deck)
preset: Steam Deck: the GPU clock is left to the system's power management (no peak clock request)
```

*Settings > Screen > Picture > Quality preset* chooses another one ([Controls](controls.md#quality-presets)).

## Controls

The game reads the gamepad SDL presents, as on any PC; the log names it in an `input: gamepad "..." in use (...)`
line. On the Deck's own controls:

- **The settings menu**: Minus and Plus together, the buttons SDL calls back and start (View and Menu on the Deck).
- **The performance overlay**: L3 and R3 together.
- **Which button is A.** *Button layout* on the Controls tab: *Xbox (A bottom)* makes the button labelled A the game's
  A; *Nintendo (A right)*, the default, goes by position as on a Switch.
- **Button prompts**: *Steam Deck* in the *Button prompts* row shows the Deck's labels in the game. It takes effect
  after a restart.
- **Gyro aim** works with a gamepad whose gyro and accelerometer SDL reports: the log says
  `input: motion sensors on "..."`, or `input: "..." has no gyro and accelerometer: ...` when it has none. On a Deck
  that line says whether the gamepad Steam presents to the game has them. [Controls](controls.md#gyro) has the
  settings.

## Logs

- The game's log: `~/.local/share/nx2saria/game/logs/nx2saria.log` (in the game folder you chose, if another).
- The launcher's log: `~/.local/share/nx2saria/data/logs/launcher.log`.

[Troubleshooting](troubleshooting.md#the-logs) says which to attach.

## Not tested

None of this has been seen on a Deck by this project:

- installing the build packages on SteamOS, and how long the build takes on the Deck;
- the frame rate with the device profile and the *Low* preset, and how steady 40 fps is;
- the Add to Steam shortcut in Game Mode;
- the Deck's own controls and gyro as Steam Input presents them to the game;
- sleep and wake while the game runs.

Reports from Deck players are welcome on the [issue tracker](https://github.com/Larbaco/NX2Saria/issues).
