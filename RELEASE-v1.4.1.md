# STS2 Mod Launcher v1.4.1 · 跨组添加修复 / Add to group fix

**选好 Mod，再选分组。** 之前左侧分组既是筛选条件，又是添加目标，切换后就看不到刚选中的 Mod。现在可以直接从「全部 Mod」、任意分组或搜索结果加入其他组。

1. 点击 Mod 名称选中行，按住 **Ctrl** 多选或 **Shift** 连选。无需勾选「启用」。
2. 点击 **加入分组**，选择目标组，点「加入」或双击。也可直接选择「新建并加入…」。
3. 弹窗只统计新增成员。原分组、选中行、启用状态与加载顺序不变。如果要移动，加入目标组后再从原组移出。

## 下载与升级

- **Windows x64 一键包**：下载 `STS2ModLauncher-v1.4.1-Windows-x64.zip`。退出游戏和启动器，备份后将包内六个文件解压到原目录。保留 `launcher_config.json`、`backups` 和 `preview_cache`。双击 `STS2ModLauncher.exe`，不用另装 Python。
- **[Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3853841565)**：原条目直接更新，路径不变就不用重设启动选项。
- **脚本版**：`STS2ModLauncher-v1.4.1.zip`，需要 64 位 Python 3.10–3.13 和 tkinter。已有 EXE 时，run.bat 会优先使用 EXE，请选一键包升级。
- **完整源码**：`STS2ModLauncher-Source-v1.4.1.zip`，包含启动器、伴随组件源码、构建脚本和测试。三个 ZIP 的校验值见 `SHA256SUMS.txt`。

沿用伴随组件 v0.1.6，目标游戏版本 v0.115.0。Windows 下 60 项测试通过，其中 12 项覆盖分组；另使用隔离配置验证窗口多选、新建、跨组添加、配置重读及打包 EXE 启动。未改游戏启动或写档逻辑。

## English

**Select mods first, then choose the destination.** In All mods, any group or search results, click mod names (Ctrl for multiple rows, Shift for a range). Choose **Add to group**, then double-click a group or use **Create and add…**. Already-added mods are skipped. Your current view, original groups, enabled states and load order stay intact. The On checkboxes control startup, not grouping.

Close the game and launcher before updating. Workshop subscribers can keep their launch options. For a standalone install, extract the Windows x64 ZIP over the program files and keep your config, backups and cache. Python is only required for the script-only ZIP. Companion v0.1.6 is unchanged; target game version: v0.115.0.
