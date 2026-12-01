<!-- translation: lang=zh-Hans source=docs/steam-deck.md source-hash=40c374166e90a1d82506e1200591ad231342bdae reviewed=no -->
<!-- languages -->
[English](../steam-deck.md) · [Português (Brasil)](../pt-BR/steam-deck.md) · [Русский](../ru/steam-deck.md) · **简体中文**

> 本页译自[英文版](../steam-deck.md)。如两者有出入，以英文版为准。
>
> 本译文尚未经母语者审校。欢迎在[问题跟踪器](https://github.com/Larbaco/NX2Saria/issues)中提出修改。
<!-- /languages -->

# Steam Deck

**本项目没有在任何 Steam Deck 上测试过。** 本页按照代码的写法，说明启动器和游戏在 Deck 上运行时会做什么。只有 Deck 才能显示的内容列在最后的[未测试](#未测试)中。如果你在 Deck 上游玩，来自它的日志会很有帮助：请参阅[提交问题](troubleshooting.md#提交问题)。

## 安装

Deck 运行的是 Linux 版本。在桌面模式（Desktop Mode）中：

1. 从[发布页面](https://github.com/Larbaco/NX2Saria/releases)下载 **`NX2Saria-Linux-<version>-x86_64.AppImage`**，按照[安装指南](install.md#linux)使其可执行并启动它。它会把启动器安装到 `~/.local/share/nx2saria`，并添加到应用程序菜单中。
2. 启动器从你的 `.nup` 转储构建游戏，这需要编译器和几个库。缺少它们时，构建会以 `Missing Linux build tools or headers: ...` 停止，并给出各个系统的命令；对于开发者模式下的 SteamOS，它给出的是 `sudo pacman -S --needed clang lld sdl3 opus libvpx dav1d zstd vulkan-headers vulkan-icd-loader`。NX2Saria 不会自行安装系统软件包，而且这条命令在 Deck 上是否足够还没有人试过（[未测试](#未测试)）。
3. 游戏需要其文件夹所在磁盘上约 34 GB 的可用空间，该文件夹默认是 `~/.local/share/nx2saria/game`。

SteamOS 3.8 的内核为 Linux 6.7 或更新版本，这是游戏所需要的（[已知问题](known-issues.md#linux-内核)）。

## 在 Game Mode 中游玩

启动器中的 *Customize Launcher > Add to Steam* 会把游戏以 *The Legend of Zelda: Ocarina of Time (NX2Saria)* 的名称添加到你的 Steam 库中。进行此操作时 Steam 必须是关闭的：这一行会这样提示，否则会以 `Steam is open. Close Steam fully, then select Add to Steam again.` 拒绝。该快捷方式启动游戏时不显示启动器的窗口；游戏尚未构建，或者某个模组需要构建时，会改为打开启动器的窗口。

在 Game Mode 中，启动器会像它的窗口始终位于前台一样接收手柄输入。

## 游戏在 Deck 上的设置

**设备配置。** 游戏通过固件（Valve 的 *Jupiter* 或 *Galileo*）或 Steam 设置的 `SteamDeck=1` 识别 Deck。然后，它会给 `nx2saria.ini` 没有设置的每一项设置以下默认值：

| 设置 | 在 Deck 上 |
|---|---|
| `fullscreen` | `1` |
| `window_size` | `1280x800` |
| `game_aspect` | `window`（屏幕的 16:10） |
| `render_scale` | `game` |
| `vk_present` | `fifo` |
| `fps_limit` | `40` |
| `cores` | `4`（游戏的六个核心共用 Deck 的四个核心） |
| `astc_bc` | `1` |
| `spin_handoff_us` | `30` |

日志会写 `cfg: device profile Steam Deck: defaults for the keys the settings file does not set (NX2SARIA_DEVICE_PROFILE=desktop turns it off)`。在 `nx2saria.ini` 中设置 `device_profile = desktop` 会关闭该配置；`deck` 则在任何机器上打开它。这些只是起点，不是在 Deck 上测得的数值。

**画质预设。** 掌机无论 GPU 如何都会得到 *低* 预设。在 Deck 上，这意味着 3D 场景为 1080 线画面的 40 %、各向异性过滤 4、减少的植被，以及更简单的场景放大滤镜；帧率上限保持设备配置的 40。在日志的 `preset:` 行中可以看到：

```
preset: recommended low: a handheld PC (Steam Deck)
preset: Steam Deck: the GPU clock is left to the system's power management (no peak clock request)
```

*设置 > 显示 > 画面 > 画质预设* 可以选择其他预设（[操作](controls.md#画质预设)）。

## 操作

游戏读取 SDL 提供的手柄，与在任何电脑上一样；日志会在 `input: gamepad "..." in use (...)` 行中写出它的名称。在 Deck 自带的控制上：

- **设置菜单**：同时按 Minus 和 Plus，即 SDL 所说的 back 和 start（在 Deck 上是 View 和 Menu）。
- **性能叠加层**：同时按 L3 和 R3。
- **哪个按键是 A。** “操作”选项卡中的 *按键布局*：*Xbox（A 在下）* 让标有 A 的按键成为游戏的 A；默认的 *Nintendo（A 在右）* 则按位置，与 Switch 一样。
- **按键提示**：在 *按键提示* 一行中选择 *Steam Deck*，游戏中会显示 Deck 的按键标签。重启后生效。
- **陀螺仪瞄准** 适用于 SDL 报告有陀螺仪和加速度计的手柄：日志会写 `input: motion sensors on "..."`，没有时写 `input: "..." has no gyro and accelerometer: ...`。在 Deck 上，这一行说明 Steam 提供给游戏的手柄是否有这些传感器。设置见[操作](controls.md#陀螺仪)。

## 日志

- 游戏的日志：`~/.local/share/nx2saria/game/logs/nx2saria.log`（如果你选择了其他游戏文件夹，则在那里）。
- 启动器的日志：`~/.local/share/nx2saria/data/logs/launcher.log`。

[故障排除](troubleshooting.md#日志)说明了应该附上哪一个。

## 未测试

以下内容本项目都没有在 Deck 上见过：

- 在 SteamOS 上安装构建所需的软件包，以及在 Deck 上构建需要多长时间；
- 使用设备配置和 *低* 预设时的帧率，以及 40 fps 有多稳定；
- Game Mode 中的 Add to Steam 快捷方式；
- Steam Input 提供给游戏的 Deck 自带控制和陀螺仪；
- 游戏运行时的睡眠与唤醒。

欢迎 Deck 玩家在[问题跟踪器](https://github.com/Larbaco/NX2Saria/issues)中反馈。
