<!-- languages -->
**English** · [Português (Brasil)](pt-BR/known-issues.md) · [Русский](ru/known-issues.md) · [简体中文](zh-Hans/known-issues.md)
<!-- /languages -->

# Known issues

Problems we know of in the current release, and what avoids them. When one is fixed, it leaves this list and the
release notes say so. The [README](../README.md#status-and-known-issues) has the general state of the project, and
[Troubleshooting](troubleshooting.md) goes by what you see when something else goes wrong.

## Linux kernel

- **On Linux, a kernel older than 6.7 makes the game much slower.** The game tracks the memory it wrote with the
  kernel's asynchronous userfaultfd write protection, which came in Linux 6.7. Without it, the game runs at about 1 fps
  where it copies its memory to the GPU; where it shares that memory through udmabuf ([launcher
  guide](launcher.md#linux-guest-memory)) it still runs, but slower and with long stalls. A newer kernel built without
  userfaultfd, or a sandbox that blocks it, does the same. The
  launcher says so on its home screen (*Linux Kernel*), the game shows a notice for a few seconds at start, and the
  game's log names the kernel in a `mem: write watch off: ...` line (`mem: write watch on` when it works). Update the
  system to Linux 6.7 or later; SteamOS 3.8 has it.

## Graphics

- **AMD FSR 3.1 and FSR 4 can show visual glitches on Windows**: black or dark patches and flicker while the camera or
  Link moves when the scene is rendered smaller than the picture, and trails behind moving characters. Bilinear
  upscaling, or the scene at the window's size with no upscaler, avoids the patches. Reported to the original project
  as tangerineturtle1/NX2navi#794, tangerineturtle1/NX2navi#475 and tangerineturtle1/NX2navi#736.
- **FSR 4 on Radeon RX 6000 (RDNA 2)**: AMD's driver offers FSR 4 on these cards and it runs, but it costs far more GPU
  time than on newer cards (about 12 ms a frame at 1440p on an RX 6750 XT). FSR 3.1 is the lighter choice there.
- **On Linux with Mesa 26.2.0 to 26.2.7 or with Mesa 26.3, Radeon cards with mesh shaders (RX 6000 and newer) draw part
  of the scene through the mesh fallback.** The task shaders of those Mesa releases have a fault that ended the game with "the GPU device
  was lost" seconds into a session (seen on an RX 6800S). The game takes the mesh fallback there by itself: grass and
  other such objects cost some frame rate, and appear a moment late the first time they are seen in a run. The log's
  `vk: mesh path:` line says when it does. Mesa 26.2.8 has the fix, and the game draws natively there again; no 26.3
  release has it yet. `mesh_fallback = 0` in `nx2saria.ini` draws natively on any Mesa.
- **On Linux, the game can end with "the GPU device was lost" on Radeon RX 400 and RX 500 cards.** Session reports
  show it on RX 480 and RX 580 with Mesa 26.2 and 26.3, seconds or minutes into a session, and far more often at 45
  frames per second and above than at 30. The cause is not known yet. *Frame rate limit* at 30 makes it rarer. If it
  happens to you, please open an issue with `logs/nx2saria.log` and the kernel's lines after the crash
  (`journalctl -k -b`).

## Frame generation

- **On Linux it is 2x and SDR only.** With HDR on, the menu row says it is off, and why.
- **Fast camera turns close to a wall smear at the edges** in generated frames, and so does Navi's glow. This is usual
  for frame generation when the game renders around 40 fps. A higher rendered frame rate makes it smaller.

## Shaders and pipelines

- **On Windows with AMD's older driver (2.0.279: RX 470, 570, 580, Vega), a PC that ran 0.29.0-rc.5 or rc.6 can crash at
  every start in 0.29.0**, with `amdvlk64.dll` in the crash line, while the game prepares its shaders. The shader cache
  still holds translations those two test builds made, and 0.29.0 uses them until it has translated those shaders again.
  Set `shader_carry = 0` in `nx2saria.ini`, or delete the `shader-cache` folder in the game folder: the next start
  translates the shaders again. From 0.30.0-rc.3 on, the game drops those translations by itself.
- **On Windows with a Radeon RX 5000 or RX 6000, every start builds all the pipelines again** (about 90 s on an
  RX 6700, every time). AMD's driver for those cards compiles a pipeline with dynamic vertex input again at each start.
  `vk_dyn_vertex = 0` in `nx2saria.ini` keeps the pipelines in the cache: after one slower start, the next ones took
  0.3 s on that card. A later version turns it off there by itself.
- **The first start after an install, an update or a driver update, and the first visit to an area, can pause** while
  shaders and pipelines are built. Later starts read them from the caches.
- **On NVIDIA, an update or the first start keeps building the shaders again** (the update stays on "Built ... shaders
  for your graphics card" for many minutes, or every start pauses as after an install) when the driver's shader cache
  is full: the driver then drops older shaders to make room, and the game builds them again. In the NVIDIA Control
  Panel, under Manage 3D settings, set **Shader Cache Size** to 10 GB or Unlimited.
- **A game ended by force** rather than closed may leave the pipeline cache unwritten after the cache was renewed. The
  next run writes it instead.

## Map trackers

- **On the title screen, Ocarina Atlas searches the game's memory** for Link until a save is loaded. The tracker API
  holds this to about two seconds of reading a minute, and the log says once when the limit is reached.

## Building the game

- **On Windows, an update or a rebuild can say that `libc++.dll` was not found.** The faster compiler the launcher
  downloads since 0.28.0 lacks that file, because MSYS2 moved it to a package of its own. Choose OK: the build goes on
  with the other compiler, a little slower. A later version downloads the missing package.

## Starting the game

- **On Linux, one PC has crashed at start since 0.28.0**, in the thread that reads what the graphics driver writes to
  the error output (`sl_drain` in the crash line). A fix is being prepared; if it happens to you, please open an issue
  with `logs/nx2saria.log`.

## Reporting a problem

Open an issue at https://github.com/Larbaco/NX2Saria/issues and attach `logs\nx2saria.log` (`logs/nx2saria.log` on
Linux) from the game folder. [Troubleshooting](troubleshooting.md#opening-an-issue) says what else helps.
