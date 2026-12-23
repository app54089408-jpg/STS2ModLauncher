# STS2 Mod Launcher

在 Steam 点「开始游戏」，先选 Mod，再进入《杀戮尖塔 2》。支持 Windows x64、简体中文和 English，伴随组件的目标游戏版本为 Steam v0.115.0。

[Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3853841565) · [下载 Windows 版](https://github.com/app54089408-jpg/STS2ModLauncher/releases/latest) · [本次更新](RELEASE-v1.4.1.md) · [English](#english-quick-start)

## v1.4.1：选好 Mod，再选分组

左侧分组只负责筛选。现在从「全部 Mod」、任意分组或搜索结果，都能直接把选中的 Mod 加入其他组，不必先切组。

1. **点 Mod 名称选中行**。按住 Ctrl 多选，按住 Shift 连选。「启用」勾选框控制游戏加载，不用为了分组去勾选。
2. 点 **加入分组**，选择目标组并点「加入」，也可以双击目标组。想建新组就点「新建并加入…」。
3. 「将新增」不计重复成员。添加保留原分组、选中行、启用状态和加载顺序。要把 Mod 移到另一组，添加后再从原组点「移出分组」。

![加入分组：选择目标并查看新增数量](screenshots/STS2ModLauncher-v1.4.1-Groups-ZH.png)

沿用 v1.4 的配置格式和伴随组件 v0.1.6。升级时先退出游戏和管理器，保留个人配置及备份；原路径不变就不用重设 Steam 启动选项。

## 如何使用

### 工坊版：从 Steam 的「开始游戏」打开管理器

1. 订阅工坊 Mod、等待下载完成，用带 Mod 的模式进入游戏，按游戏提示信任并启用「STS2 Mod 启动器伴随组件」。
2. 首次进入主菜单时，在引导弹窗点「复制 Steam 启动选项」，确认并完全退出游戏。
3. 打开 Steam 库中该游戏的「属性 → 通用 → 启动选项」。先备份原有启动参数，再粘贴复制的内容。
4. 以后点击 Steam 的「开始游戏」就会先打开 Mod 管理器。确认 Mod 后点「启动 Mod 版」，关闭管理器可以取消这次启动。

游戏内入口位于「设置 → 游戏设置 → Modding → 模组设置 → 启动 STS2 Mod 启动器」。请完全退出游戏后再写入设置。清除复制进去的 Steam 启动选项可恢复默认启动。移动或取消订阅伴随组件前，请先更新或清除该启动选项。

### 独立下载

Windows x64 一键包解压到完整目录后双击 EXE，Python、Tcl/Tk 和图片读取依赖已在构建时打入 EXE，无需重复安装。若需要游戏内按钮、首次引导和显示器校正，另外在游戏的 `mods\STS2ModLauncherCompanion\` 放置同包六个文件并启用伴随组件。已有配置和备份应保留。脚本版也可独立运行，前提见发行文件表。

## 完整功能

- **启动入口与存档安全**：Steam 启动前管理；游戏内一键打开；启动 Mod 版和原版；等待游戏退出，防止运行中写档，自动备份 `settings.save`。
- **语言**：右上角或游戏内 Modding 页可选自动、简体中文、English；自动按游戏语言、Steam 语言、Windows 区域顺序离线判断，手选优先。仅切换管理器界面，不改变游戏语言、作者 Mod 简介、预设 ID、备注或加载顺序。
- **Mod 分组与排序**：识别工坊、本地 Mod，默认「本地工具与内容 / 皮肤外观 / 影响联机（需同步）」三组。自定义组、批量选择、上下移动、置顶置底、依赖排序、恢复游戏顺序。
- **预设与分享**：保存、应用或删除预设，生成分享码，导入时列出缺项；带工坊编号的缺项可选择一部分或全部交给 Steam 订阅下载，然后重扫应用。兼容旧分享码。
- **名称与详情**：常见名称本地译名、手动改译名、独立别名、备注、manifest 说明、版本、前置依赖。新版增加封面预览和放大功能。
- **封面与界面**：原创深蓝灰/暖金色主题；优先读取本地图片，缺失时查询 Steam 工坊封面并缓存，离线优先显示缓存，无图时显示占位。官方 EXE 构建包含 Pillow，支持 PNG、JPEG、WebP、GIF、BMP。
- **更新提醒与变更日志**：自动提示新更新或工坊待下载状态，可确认本次、下次再提醒、立即交给 Steam 更新或关闭自动提醒；上次启动以来的本地版本和文件变更可离线查询。
- **依赖检查**：启动前提示已勾选 Mod 的未安装或未启用前置。允许玩家补齐或确认继续。
- **显示器与全屏**：管理器选择目标屏幕，伴随组件负责入游戏校正，所选屏幕断开时暂用主屏。新版严格校验全屏是否完整覆盖目标显示器，并检查游戏内切屏后的窗口状态；不强制窗口模式变成全屏。实测两块 2560×1440 显示器之间切换、从副屏直接启动及普通窗口/全屏恢复均通过。

## 发行文件（Windows 构建后生成）

| 文件 | 内容与用途 |
| --- | --- |
| `STS2ModLauncher-v1.4.1-Windows-x64.zip` | Windows 一键包，六文件；EXE 内置 Python、Tcl/Tk 和 Pillow。 |
| `STS2ModLauncher-v1.4.1.zip` | 三文件脚本版，使用 run.bat；需要 64 位 Python 3.10–3.13、tkinter，推荐额外安装 Pillow。 |
| `workshop-v0.1.6/content/` | 工坊六个文件，可作为本地安装测试内容。 |

独立解压版的配置、备份和封面缓存默认写在启动器旁，只读时使用 `%APPDATA%\STS2ModLauncher`。已安装在游戏本地 Mod 目录或工坊目录的版本改用该用户目录下按安装来源区分的子目录（工坊版为 `workshop-3853841565`），避免游戏把配置 JSON 误当 manifest。首次运行会迁移仍存在的旧配置、备份及封面缓存，并保留原文件的归档；建议升级前备份。显示器偏好仍在游戏用户数据目录。发行包不包含任何个人数据。

## 从源码构建

1. 在 Windows 安装 64 位 Python 3.10–3.13（含 Tcl/Tk）、.NET 9 SDK。
2. 如果缺少打包依赖，运行 `python -m pip install Pillow pyinstaller`。
3. 双击 `build_windows.cmd`，或在 PowerShell 中指定游戏目录：

```powershell
python .\build_windows.py --game-dir 'D:\SteamLibrary\steamapps\common\Slay the Spire 2'
```

构建器先执行 Python 回归测试和全屏矩形检查，再用本地游戏的 `sts2.dll`、`GodotSharp.dll`、`0Harmony.dll` 编译伴随组件，打包 EXE，并校验 ZIP 文件清单和 SHA-256。游戏原文件、存档与 Steam 设置不会被构建器修改；也不会自动上传。请在 `dist` 查看产物和检查随包许可声明。

详细操作见 [README-zh.txt](README-zh.txt)，版本记录见 [CHANGELOG.zh.md](CHANGELOG.zh.md)，本次修复和验证见 [RELEASE-v1.4.1.md](RELEASE-v1.4.1.md)。此前 v1.4 的游戏内验收记录保留在 [QA-v0.1.6.md](QA-v0.1.6.md)。

**兼容性提醒：** 如果同一 Mod 同时以本地与工坊来源存在，管理器启动前只启用选中的一个来源。当前游戏本身可能在 UI 和退出保存阶段合并同 ID 的状态，管理器会记住选中的来源并在下一次启动前重新写入；建议只保留一个安装来源。联机兼容性须由玩家确认。

## 界面预览

深色模式：

![深色模式](screenshots/STS2ModLauncher-v1.4-Dark-Theme.png)

浅色模式：

![浅色模式](screenshots/STS2ModLauncher-v1.4-Light-Theme.png)

居中更新提醒：

![更新提醒](screenshots/STS2ModLauncher-v1.4-Update-Notice.png)

显示器选择：

![显示器选择](screenshots/STS2ModLauncher-v1.4-Display-Selection.png)

### English quick start

**v1.4.1: Add to group** now asks for the destination without changing your current view. Click mod names in All mods, any group or search results. Use Ctrl or Shift for multiple rows. Click **Add to group**, then double-click a destination or choose **Create and add…**. The count excludes existing members. Original groups, enabled states and load order are preserved.

![Select a destination and see how many mods will be added](screenshots/STS2ModLauncher-v1.4.1-Groups-EN.png)

STS2 Mod Launcher is a pre-launch mod manager for Slay the Spire 2 on Windows x64. The launcher supports Simplified Chinese and English. Use the Language selector at the top of the manager or in the in-game Modding page. Auto follows the game language, then Steam/Windows. Manual selection is remembered. Subscribe to the companion on Steam Workshop, start the game with mods enabled, then copy the launch option from the first-run guide. Fully quit the game and paste the copied option in Steam Library → Properties → General → Launch Options (save your previous options first). Play will open the manager before starting the game. The standalone Windows ZIP includes its own Python/Tcl/Tk runtime; no separate installation is required. See the [complete bilingual feature overview](workshop/Workshop-Description.txt).

English mode:

![English mode](screenshots/STS2ModLauncher-v1.4-English.png)
