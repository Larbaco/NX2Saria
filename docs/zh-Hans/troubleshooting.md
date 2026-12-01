<!-- translation: lang=zh-Hans source=docs/troubleshooting.md source-hash=ad6b54da35dec245fa546d3a834e9786d158f15e reviewed=no -->
<!-- languages -->
[English](../troubleshooting.md) · [Português (Brasil)](../pt-BR/troubleshooting.md) · [Русский](../ru/troubleshooting.md) · **简体中文**

> 本页译自[英文版](../troubleshooting.md)。如两者有出入，以英文版为准。
>
> 本译文尚未经母语者审校。欢迎在[问题跟踪器](https://github.com/Larbaco/NX2Saria/issues)中提出修改。
<!-- /languages -->

# 故障排除

在下面找到你看到的现象。每一部分都说明要检查什么、游戏日志中显示它的那一行、能起作用的设置，以及何时提交问题（issue）。[已知问题](known-issues.md)列出了当前版本中我们已经知道的问题以及避免它们的方法：也请看看那里。[Steam Deck 指南](steam-deck.md)介绍了 Deck 特有的内容。

## 日志

- **游戏的日志**是游戏文件夹中的 `logs\nx2saria.log`（Linux 上为 `logs/nx2saria.log`）。启动器的 *Game Folder* 一行会打开该文件夹。游戏每次启动都会重命名之前的日志：上一次运行的日志变为 `nx2saria.1.log`，依此类推，直到 `nx2saria.4.log`。崩溃后，请在再次启动游戏之前附上 `nx2saria.log`，之后则附上 `nx2saria.1.log`。
- **启动器的日志**是启动器文件夹中的 `data\logs\launcher.log`：Windows 上为 `%LOCALAPPDATA%\Programs\NX2Saria`，Linux 上为 `~/.local/share/nx2saria`。启动器中的 *Settings > Open Logs Folder* 会打开它。安装、更新或构建出问题时，要附上的就是它。
- 下面引用的行与游戏写出的一致；`...` 代表会变化的部分。大多数行以 `[host] ` 开头：请搜索它后面的文字。
- 日志会把你的账户文件夹和计算机名写成缩写形式（[日志隐私](../log-privacy.md)（英文））。即便如此，附上日志之前也请先读一遍，并且绝不要附上游戏文件或密钥。

这里提到的设置都是游戏文件夹中 `nx2saria.ini` 的行。设置菜单（F1，或在手柄上同时按 Minus 和 Plus）会写入这个文件；如果它还不存在，新建一个同名的文本文件即可。一行设置在下次启动时生效；对于菜单没有标为 *重启后生效* 的设置，按 Ctrl+F5 会立即生效（[操作](controls.md#重新加载-nx2sariaini)）。

## 游戏在启动时或开场过场动画中关闭

游戏自行结束时，启动器的主界面会说明这一点，并附带一个代码：

- `The game ended with a fatal error (code 70): ...` 或其他代码，并附上日志末尾附近 `FATAL:` 行的文字。代码 70 表示游戏无法继续的错误；FATAL 行会说明是哪种，常见的是内存耗尽。
- 代码 71：游戏崩溃。日志以一份以 `FATAL: ... at host ...` 开头的崩溃报告结束。
- 代码 72：图形设备丢失：GPU 或其驱动程序停止了响应。日志中有 `FATAL: vk: the GPU device was lost (seen at: ...)`，其前面的 `vk:` 行说明了 GPU 当时在做什么。

要检查的内容：

1. **Windows 上的内存。** 当 Windows 用完了它能承诺的内存时，启动器会显示 `Windows ran out of memory it can promise (RAM plus page file), ...`，日志末尾之前会有 `vk: system commit low: ...` 行。请关闭占用大量内存的程序，并按照[内存建议](../README-BuildKit.md#playing)（英文）设置页面文件：16 GB 内存时，使用 32768 MB 的固定页面文件。
2. **图形设备丢失（代码 72）。** 先更新显卡驱动程序。在 Linux 上，请阅读[已知问题](known-issues.md#图形)中关于 Radeon 的条目：在 RX 400 和 RX 500 显卡上，把 *帧率上限* 设为 30 可以让崩溃更少发生。`mesh_fallback = 1` 让游戏以计算通道绘制其 mesh 程序，就像它在 Intel 显卡和已知问题中所列的 Mesa 版本上自动做的那样；日志中随后会出现一行 `vk: mesh fallback:`。这是否有帮助，值得在你的问题中说明。
3. **不属于游戏的程序。** 当崩溃报告指出另一个程序的文件时，日志会写 `... is not part of the game: a recording, overlay or capture program put it into the game. Close that program or turn off its Vulkan capture, then start the game again`。当崩溃发生在与 RivaTuner Statistics Server 通信的线程上时，报告会说明这一点，`rtss = 0` 可以让游戏不再调用它。
4. **转储不对。** 当转储来自其他更新时，构建会以 `this is not game version 1.1.1: ...` 停止：请在主机上安装 1.1.1 更新，然后重新转储游戏。

以上都不适用时，请提交问题，并附上结束的那次运行的 `logs/nx2saria.log`。Linux 上的代码 72，请附上崩溃之后的内核日志行（`journalctl -k -b`）。崩溃后，启动器也可以替你发送日志：它会询问 *Send the log of this crash?*（[会话报告](telemetry.md)）。

## 黑屏或没有画面

- **在菜单中更改显示设置之后。** 更改 *全屏*、*分辨率*、*垂直同步* 或 *HDR 输出* 后，Apply 会打开 *Keep these display settings?*；如果不作回答，15 秒后会自动恢复。F11 随时可以打开或关闭无边框全屏。
- **在错误的显示器上。** `monitor` 选择窗口在哪个显示器上打开：`auto`（默认）、`primary`、一个编号，或显示器名称的一部分。在游戏文件夹中打开的终端里，`.\ocarina.exe --list-monitors`（PowerShell）或 `./ocarina --list-monitors`（Linux）会列出它们。设置了 `monitor` 时，日志会在 `gfx: NX2SARIA_MONITOR=... picks monitor ...` 行中说明选中了哪一个。
- **在错误的显卡上。** 日志在 `vk: using gpu ...` 行中写出游戏使用的 GPU。默认情况下它优先使用独立显卡；设置菜单中的 *显卡*，或 `gpu_name`（显卡名称的一部分），可以选择另一块。
- **HDR。** 当显示器不提供 HDR 格式时，画面保持 SDR，日志会写 `hdr: the display offers no HDR10 format, so the picture stays SDR (...)`。在 Windows 上，请先在显示设置中打开 *使用 HDR*。
- **以默认设置启动。** 重命名 `nx2saria.ini`（例如改为 `nx2saria.ini.old`；不要改成 `nx2navi.ini`，游戏会把它改回来）然后启动游戏：日志会写 `cfg: no settings file at ...`，所有设置都取默认值。如果这样有用，就把旧的行一次放回几行，找出引起问题的那一行。
- **是停顿，不是黑屏。** 安装、更新或驱动程序更新后的首次启动，可能会在构建着色器和管线时停顿（[见下文](#进入区域时或更新后出现停顿)）。

如果使用默认设置画面仍然是黑的，请附上日志提交问题。README 提到某些 AMD 集成显卡会在标题画面失败；这类电脑的日志很有帮助。

## 帧率低

1. **看看时间花在哪里。** F10（手柄上同时按 L3 和 R3）先显示帧率，再显示完整面板，其中有 GPU 和处理器的负载、*GPU 帧准备*、*管线等待* 和 *着色器等待*。日志每分钟写一次 `frametime: ...: ... frames in ... s, mean ... fps, 1% low ... fps, over 25 ms ..., 50 ms ..., 100 ms ...`，下一行是慢帧的原因，结束时还会写整次运行的同样内容（`frametime: exit: ...`）。
2. **画质预设。** 日志会说明游戏为你的电脑选了哪个预设以及原因：`preset: recommended ...: ...` 和 `preset: in use ... (...)`。*设置 > 显示 > 画面 > 画质预设* 可以选择 *低* 或 *中*；*场景分辨率* 和 *动态分辨率* 降低 3D 场景的尺寸，*分辨率* 降低画面的尺寸（[操作](controls.md#画质预设)，[画质预设](../presets.md)（英文））。
3. **显卡。** 有两块 GPU 的笔记本电脑必须使用独立显卡：检查 `vk: using gpu ...` 行，如果是集成显卡，就在 *显卡* 中选择另一块。
4. **显存。** 显存满时，游戏会显示 *显存已满，游戏因此变慢。* 以及应降低哪些设置，日志中会有 `vram_warn: notice ...` 和 `mem_budget: video memory critical, ...` 行。
5. **帧率上限。** `fps_limit` 默认为 60。*低* 预设在集成显卡上设为 30，在掌机上设为 40，Steam Deck 的设备配置设为 40；菜单中的 *帧率上限* 可以更改它。电脑能稳住的较低上限，比达不到的较高上限更流畅。
6. **在 Linux 上。** 早于 6.7 的内核会让游戏慢很多：日志写的是 `mem: write watch off: ...` 而不是 `mem: write watch on: ...`。在 Mesa 26.2 和 26.3 上，带 mesh 着色器的 Radeon 显卡（RX 6000 及更新型号）会通过 mesh fallback 绘制部分场景，这会损失一些帧率（`vk: mesh path:` 行；[已知问题](known-issues.md#图形)）。

在部分 Windows 电脑上只在暂停菜单中掉帧的问题，正在 [问题 #38](https://github.com/Larbaco/NX2Saria/issues/38) 中跟进：请把你的日志加到那里，而不要新开问题。

## 进入区域时或更新后出现停顿

- **着色器和管线。** 首次进入某个区域，以及安装、更新或驱动程序更新后的首次启动，可能会在构建着色器和管线时停顿；之后的启动会从缓存中读取它们。日志在 `vk_pipeline: a pipeline a draw missed was usable after ... ms: ...` 行中写出较长的等待，`frametime:` 行按原因统计慢帧（`pipeline`、`translation`、`texture` 等）。
- **更新之后**，启动器会提前构建它已知的着色器（*Prepare the Shaders*，显示 `Built ... of ... shaders for your graphics card`），这样游戏因此停下的次数会更少。
- **在 NVIDIA 上**，如果每次启动都重新构建着色器，说明驱动程序的着色器缓存已满：[已知问题](known-issues.md#着色器和管线)说明了要设置什么。
- **停顿地图。** `stutter_map = 1` 让游戏按区域统计停顿，并在每五分钟游戏时间和结束时把汇总写入日志（`stutter map (exit): ...`）。关于停顿的问题，请附上这样的日志。
- **16 GB 内存时的 Hyrule Field** 可能会内存不足：请参阅[内存建议](../README-BuildKit.md#playing)（英文）。

## 没有声音

- **检查日志开头的 `audio:` 行。** `audio: SDL device '...' opened, ...` 表示声音有输出设备。`audio: no output device (...): mixing without sound` 或 `audio: SDL audio init failed (...): mixing without sound` 表示没有：游戏会继续运行，但没有声音。
- **设备。** 游戏在系统默认的播放设备上播放，并在它改变时跟随。`audio_device` 可以指定另一个：一个编号，或名称的一部分。在游戏文件夹中打开的终端里，`.\ocarina.exe --list-audio-devices`（PowerShell）或 `./ocarina --list-audio-devices`（Linux）会列出它们。找不到指定的设备时，日志会列出各个设备，游戏在默认设备上播放（[操作](controls.md#音频输出)）。
- **音量。** 设置菜单中的 *音量*（`volume`，默认 100）。
- **只在窗口位于后台时。** `background_mute = 1` 会在游戏窗口没有焦点时让游戏静音；默认为 0。日志中的 `input: cursor_hide = ..., background_mute = ...` 行说明了当前是哪种。
- **有意关闭声音。** 环境变量 `NX2SARIA_AUDIO=none` 会关闭声音（`audio: NX2SARIA_AUDIO=none: mixing without a device`）。

## 手柄没有反应

- **找到了吗？** 没有找到任何手柄时，日志写 `input: no gamepad (keyboard only until one is connected)`；对于游戏正在读取的手柄，写 `input: gamepad "..." in use (...)`。游戏中打开的手柄会在一秒内被找到，游戏读取最后按下的那一个。
- **找到了，但不是作为手柄。** `input: joystick "..." (...) has no gamepad mapping in SDL: not used (...)` 表示该控制器需要一个 SDL 映射，环境变量 `SDL_GAMECONTROLLERCONFIG` 可以提供。
- **ZL 和 ZR。** 扳机要在控制器报告其处于静止状态满一秒后才会生效。从一开始就报告扳机被按住的控制器会让它保持无效；日志会写 `input: gamepad "...": the ... trigger has read held for 10 s ...`。
- **设置菜单是打开的。** 菜单打开时，游戏收不到任何输入。F1，或同时按 Minus 和 Plus，可以关闭它。
- **按键不对。** “操作”选项卡中的 *按键布局* 决定哪个正面按键是游戏的 A：*Nintendo（A 在右）* 按位置，*Xbox（A 在下）* 或 *PlayStation（A 在下）* 按标签。*重置所有按键* 可以撤销重新映射。
- **特殊的控制器。** Windows 上的 Switch 2 Pro 手柄需要一个桥接程序，Windows 上的 DualShock 3 需要 `ds3 = 1`：[操作](controls.md#nintendo-switch-2-手柄)中都有说明。
- **陀螺仪瞄准。** 对于游戏能读取陀螺仪的控制器，日志写 `input: motion sensors on "..."`，否则写 `input: "..." has no gyro and accelerometer: ...`。*体感操作* 可以打开或关闭它（[操作](controls.md#陀螺仪)）。
- **键盘和鼠标** 只在游戏窗口位于前台时有效。

## 更新或构建中止

- **启动器的界面** 会显示 *The Update Stopped*（下载或校验下载时）或 *The Build Stopped*，附上错误，并在确实如此时显示 *Nothing in your game folder was changed.*。请先选择 *Try Again*。如果再次中止，*Copy Report* 会复制发生的情况：把它和 `launcher.log` 一起贴到问题中。
- **检查更新失败**（*Could not check*）。GitHub 的请求次数限制会返回 `GitHub refused the request (rate limit); try again ...`；稍后再选择这一行。
- **下载不匹配。** 启动器会检查它下载的每个文件的大小和 SHA-256，并丢弃不匹配的文件（`...: sha256 ..., expected ...`）。*Try Again* 会重新下载。
- **证书错误。** 启动器的消息以 `Security software that scans encrypted connections (HTTPS or SSL scanning) or a proxy may be replacing the certificate: ...` 结尾，或者在电脑时钟不对时指出这一点。
- **磁盘空间。** 游戏在其所在磁盘上需要约 34 GB，启动器会说明还缺多少（`there is no room for ...`、`... has ... GB free and this build needs ... GB there: ...`）。
- **构建工具无法启动。** 在 Windows 上，`... the build tools are damaged, or security software blocks them` 表示编译器无法运行：请参阅[杀毒软件](#杀毒软件删除或拦截了游戏)。
- **在 Linux 上缺少软件包。** 构建会以 `Missing Linux build tools or headers: ...` 停止，并给出在你的发行版上安装它们的命令。NX2Saria 不会自行安装系统软件包。
- **游戏正在运行。** `Close the game first: the update rebuilds it.`
- **新版本无法启动。** 启动器会回到之前的版本，并显示 `Version ... did not start, so NX2Saria went back to ...`；它不会再自动安装那个版本。请把 `launcher.log` 和 `data\logs\crash.log` 附到问题中。
- **构建期间启动器被关闭。** 它会说明哪项任务没有完成；Play 启动最后一次完成的构建，*Rebuild the Game* 完成剩下的部分。

## 杀毒软件删除或拦截了游戏

在 Windows 上，启动器在你的电脑上构建游戏。一些安全软件会把这个新程序，或者生成它的构建工具，视为可疑。

**启动器下载的内容：**

- 启动器及其 Python 运行时的更新，来自本项目在 GitHub 上的发布，每一个都按发布的更新清单中的大小和 SHA-256 校验；
- 构建工具（编译器及其库，约 170 MB），来自 MSYS2 的软件包服务器（`repo.msys2.org` 或 `mirror.msys2.org`），每个软件包都按发布在 `toolchain.lock.json` 中列出的 SHA-256 校验；以及一个来自 PyPI 的 Python 包（`zbic`），按 PyPI 为它给出的 SHA-256 校验。

**它在你的电脑上构建的内容：** 游戏文件夹中的 `ocarina.exe`，由你自己的转储构建。没有其他人有同一个文件：它是新的、没有签名，也没有可供杀毒软件查询的信誉，这就是一些杀毒软件会拦下或删除它的原因。拦截编译器的杀毒软件会让构建以 `... the build tools are damaged, or security software blocks them` 停止。

**检查你下载的文件。** 每个发布都有 `SHA256SUMS.txt` 和一份由 GitHub 签名的来源证明：[验证下载](install.md#验证下载)说明了如何检查安装程序或 AppImage。`ocarina.exe` 是在你的电脑上构建的，因此不在任何列表中：能检查的是构建它所用的那些文件。

**只为你检查过的文件添加排除项。** 在 Windows 安全中心中：*病毒和威胁防护*，*“病毒和威胁防护”设置* 下的 *管理设置*，*添加或删除排除项*，*添加排除项*，*文件夹*。添加：

- 启动器的文件夹 `%LOCALAPPDATA%\Programs\NX2Saria`（构建工具在其中的 `toolchain` 文件夹里；当该路径含有系统代码页以外的字符时，构建工具改放在 `C:\NX2Saria\toolchain`）；
- 游戏文件夹，即启动器的 *Game Folder* 一行显示的文件夹。

其他安全软件有各自添加文件夹的方法：请参阅其文档。

**如果文件已被删除**，请在添加排除项之后，从杀毒软件的隔离区中恢复它们（在 Windows 安全中心中为 *保护历史记录*），然后从启动器启动游戏。如果只有游戏的可执行文件丢失且无法恢复，启动器会打开其第一个界面：*Begin Installation* 会用上一次构建的文件重新构建游戏（如果 *Game Dump* 中没有指定转储，会先要求你选择），`launcher.log` 中会写 `compile: the game's executable is missing (ocarina.exe), so it is compiled again`。如果游戏仍然无法启动，请附上 `launcher.log` 提交问题。

## 提交问题

请在 https://github.com/Larbaco/NX2Saria/issues 提交问题。说明你使用的版本、操作系统、GPU 和驱动程序，以及如何复现，并附上：

- 出现问题的那次运行的 `logs/nx2saria.log`（游戏再次启动后则为 `nx2saria.1.log`）；
- 安装、更新或构建出问题时，附上 `launcher.log`；
- 画面不对时，附上错误捕获：在游戏中按 F8 会保存位置、画面和设置（[错误捕获](../bug-capture.md)（英文））。

绝不要附上游戏文件或密钥。
