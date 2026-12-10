# STS2 Mod 启动器

在打开《杀戮尖塔 2》前勾选 Mod、调整加载顺序和切换预设。启动器支持 Windows，伴随组件适配 Steam 版 v0.114.0。

## 从 Steam 的「开始游戏」打开管理器

1. 订阅工坊版并等 Steam 下载完成。用带 Mod 的模式进游戏，按游戏提示信任并启用「STS2 Mod 启动器伴随组件」。
2. 进到主菜单后，在首次设置弹窗点「复制 Steam 启动选项」，点「我知道了」，再确认退出游戏。
3. 在 Steam 库打开《杀戮尖塔 2》的「属性 → 通用 → 启动选项」。保留原参数备份，粘贴刚复制的内容。
4. 以后点「开始游戏」就会先打开管理器。选好 Mod 后点「启动 Mod 版」。关掉管理器可以取消这次启动。

清除复制进去的启动选项即可恢复默认启动。移动或删除伴随组件前，先更新或清除选项。游戏内也可以通过「设置 → 游戏设置 → Modding → 模组设置 → 启动 STS2 Mod 启动器」退出游戏并打开管理器。

## 功能

- Mod 分组、批量勾选、排序、中文名称、别名、备注和 manifest 详情。
- 保存和分享预设。导入时会列出缺项，带工坊编号的条目可以选中后交给 Steam 下载。待下载完成后点「重新扫描并应用」。
- 启动前检查依赖，写入 Mod 设置前备份 `settings.save`。更新记录可离线查看，订阅和下载需联网。
- 在「游戏显示器」选择屏幕。启用伴随组件后，下次进入主菜单时会校正游戏窗口位置和尺寸。所选屏幕断开时暂用主屏。

## 发行文件

| 文件 | 用途 |
| --- | --- |
| `STS2ModLauncher-v1.3-Windows-x64.zip` | Windows 一键包。解压后双击 `STS2ModLauncher.exe`，已内置 64 位 Python 和 Tcl/Tk。使用游戏内入口、Steam 启动选项或显示器校正时，把同包文件放入游戏的 `mods\STS2ModLauncherCompanion\` 并启用伴随组件。 |
| `STS2ModLauncher-v1.3.zip` | 独立脚本版。解压后运行 `run.bat`，需要 64 位 Python 3.10–3.13 和 tkinter。 |

游戏运行时先退出，再在管理器中保存 Mod 选择。配置和备份默认写在启动器旁，目录只读时使用 `%APPDATA%\STS2ModLauncher`。

## 从源码构建

在 Windows 的 PowerShell 中运行。把 `$gameData` 指向当前游戏的 `data_sts2_windows_x86_64` 目录。

```powershell
$gameData = 'C:\SteamLibrary\steamapps\common\Slay the Spire 2\data_sts2_windows_x86_64'
dotnet build .\workshop\src\STS2ModLauncherCompanion\STS2ModLauncherCompanion.csproj -c Release "-p:GameDataDir=$gameData" -o .\build\companion
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name STS2ModLauncher .\sts2_mod_launcher.py
```

伴随组件需要 .NET 9 SDK 和本地游戏的 `sts2.dll`、`GodotSharp.dll`、`0Harmony.dll` 作为编译引用。将构建的 EXE、伴随 DLL、`workshop/mod_manifest.json`、`run.bat`、`sts2_mod_launcher.py` 和另存为「使用说明.txt」的 `README-zh.txt` 放在同一目录即可准备工坊内容。

详细用法见 [README-zh.txt](README-zh.txt)，版本改动见 [CHANGELOG.zh.md](CHANGELOG.zh.md)。
