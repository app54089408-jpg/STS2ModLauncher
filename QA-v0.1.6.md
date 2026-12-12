# v1.4 / v0.1.6 本地验收记录

2026-12-11 至 12-12，Windows x64，真实 Steam v0.115.0（5b7e59a8）。
最终发行使用经过实机运行的 Revision 3 伴随 DLL 及居中弹窗修订后的 EXE，原设置已恢复。

| 测试 | 结果 | 证据 |
|---|---|---|
| A 游戏内 Modding 按钮 | PASS 实机 | Harmony 成功 patch NModdingScreen._Ready / OnSubmenuOpened / NMainMenu._Ready。按钮位于 Installed Mods 上方。 |
| B 点击按钮退出及打开 EXE | PASS 实机 | 首轮真实游戏正常退出，独立冻结 EXE 出现，无缺 Python 报错；隔离 PID 等待测试通过。 |
| C 配置/备份数据安全 | PASS 实机与隔离 | 初期版本在实际 Mod 旁生成配置。发现游戏扫描该 JSON 会误作 manifest；最终版将已安装组件数据迁往用户目录，真实冻结 EXE 的模拟工坊迁移验证通过，独立 ZIP 保持便携。 |
| D 分组、翻译、排序、详情等 | PASS 实机部分/隔离 | 35 条真实 Mod 扫描、中文名、工坊封面、搜索、来源筛选、更新确认、居中弹窗和显示器选择实机通过。分组全选、排序、深浅色、分享码、依赖、备注等隔离与自动化测试通过。 |
| E 启动 Mod 版、写档与真实加载 | PASS 实机 | 初轮仅加载本地伴随组件；最终轮按管理器选择写入本地伴随组件 + LoadOrderManager，新增真实备份，日志 Loaded 2 mods (35 total)。游戏退出时重复 ID 的状态合并见限制。 |
| F 日志 | PASS 实机 | 反射读取 ModList 35 条；补丁、按钮、退出及启动均有真实日志；最终全屏记录零失败。 |
| Steam 启动前入口与取消 | PASS 实机/隔离 | Steam 开始游戏先打开真实 EXE；取消启动实际有效。最终 EXE 在干净 PATH 2.28 秒打开，关闭后模拟存档未变。 |
| 全屏定位 | PASS 实机 | 主屏启动、主→副→主、关闭全屏、恢复全屏、副屏预选直接启动；两块显示器客户区与 DWM 边界严格匹配 2560×1440。 |
| 兼容 LoadOrderManager v0.4.0 | PASS 实机 | 两个 Mod 实际加载，Modding 页的启动器与加载顺序按钮同时可见。 |
| 弹窗居中 | PASS 实机/隔离 | 最终 EXE 的更新提醒、显示器选择在主窗口中央，副屏选项可正常选择；实际 Tk 主屏/负坐标副屏计量中心误差约 1px，六类自定义对话框、嵌套抓取与确认输入测试通过。 |
| 分发与无 Python | PASS 隔离 | Windows x64 内置 Python 3.10、Tcl/Tk、Pillow；脚本版三文件，空 PATH 时明确报缺 Python，不静默失败。 |
| 自动回归 | PASS | 43 项 Python（含 3 项真实 Windows Tk 测试）和 33 项 C# 几何检查；C# 真实游戏程序集编译 0 错误、0 警告。 |
| 恢复 | PASS 实机 | Steam 启动选项恢复原工坊路径；原 settings.save SHA-256 字节一致，原显示器/引导配置恢复，测试组件归档并移出 Mods。 |

## 真实日志关键行（UTC）

```
2026-12-11 10:16:21Z Patched NModdingScreen._Ready
2026-12-11 10:16:21Z Patched NModdingScreen.OnSubmenuOpened
2026-12-11 10:16:21Z Patched NMainMenu._Ready
2026-12-11 10:16:21Z ModList entries (read-only): 34
2026-12-11 10:20:43Z Launcher button added from NModdingScreen reflection patch under /root/Game/RootSceneContainer/MainMenu/Submenus/ModdingScreen/ModsBorder
2026-12-11 10:20:53Z Quitting game so the launcher can edit settings safely
2026-12-12 01:55:25Z STS2ModLauncherCompanion 0.1.6 initializing (build target v0.115.0; revision 3)
2026-12-12 01:55:25Z Patched NModdingScreen._Ready
2026-12-12 01:55:25Z Patched NModdingScreen.OnSubmenuOpened
2026-12-12 01:55:25Z Patched NMainMenu._Ready
2026-12-12 01:55:25Z ModList entries (read-only): 35
2026-12-12 01:55:25Z Initialization done
2026-12-11 14:39:24Z Game display preference verified (startup) on screen 2: requested Fullscreen, expected DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, actual DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, engine mode Windowed, engine size (2558, 1440), native measured True, borderless True, outer DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, visible DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, mapped client DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, DPI 120
2026-12-11 14:40:13Z Game display preference verified (game display change) on screen 1: requested Fullscreen, expected DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, actual DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, engine mode Windowed, engine size (2131, 1200), native measured True, borderless True, outer DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, visible DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, mapped client DisplayBounds { X = -2560, Y = 0, Width = 2558, Height = 1440 }, DPI 120
2026-12-11 14:40:56Z Game display preference verified (game display change) on screen 2: requested Fullscreen, expected DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, actual DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, engine mode Windowed, engine size (2558, 1440), native measured True, borderless True, outer DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, visible DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, mapped client DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, DPI 120
2026-12-11 14:41:44Z Game display preference verified (game display change) on screen 2: requested Fullscreen, expected DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, actual DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, engine mode Windowed, engine size (2558, 1440), native measured True, borderless True, outer DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, visible DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, mapped client DisplayBounds { X = 0, Y = 0, Width = 2560, Height = 1440 }, DPI 120
2026-12-12 01:55:45Z Game display preference verified (startup) on screen 1: requested Fullscreen, expected DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, actual DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, engine mode Windowed, engine size (2131, 1200), native measured True, borderless True, outer DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, visible DisplayBounds { X = -2560, Y = 0, Width = 2560, Height = 1440 }, mapped client DisplayBounds { X = -2560, Y = 0, Width = 2558, Height = 1440 }, DPI 120
2026-12-12 01:56:18Z Launcher button added from NModdingScreen reflection patch under /root/Game/RootSceneContainer/MainMenu/Submenus/ModdingScreen/ModsBorder
```

游戏日志：`[INFO]  --- RUNNING MODDED! --- Loaded 2 mods (35 total)`。
旧 Revision 2 副屏坐标转换报告 2558px；Revision 3 的直接客户区及 DWM 均为 2560px，旧 mapped client 仍可能报告 2558px。DPI 字段为 Windows API 返回的 120，而非 120% 缩放比例。

## 已知限制与未覆盖场景

- 本地与工坊同 ID 重复安装时，管理器实际写档正确、选中来源确实加载；游戏自身在 UI 和退出保存时可能合并重复状态（实机两条同 ID 记录均被游戏写为 false，唯一 ID 的 LoadOrderManager 正常保留 true）。管理器保留选择，下次启动前重新写入。建议仅保留一个安装来源。并非 PID 等待导致的写入竞争。
- 早期测试组件目录有 launcher_config.json，游戏将其误作 manifest 并记录 JSON 解析错误。最终 EXE 的安装存储迁移在真实冻结 EXE 的隔离工坊目录验证，旧文件归档；若旧安装只读则保留源文件。真实订阅目录的自动更新后迁移需要在发行后观察。
- 不声称全部 Mod 组合、独占全屏、物理拔插显示器、所有 DPI/分辨率都已实机覆盖。工坊真实订阅/更新请求未在发布前触发。
- 实测和隔离使用场景分别注明；完整包含本机路径的日志与备份只在本机保留，不进入公开发行包。

## Revision 5 语言选择补充验收

- 自动语言按游戏语言、Steam 语言、系统区域依次回退；手动中英文优先。中文代码、其他语种英文回退、无效偏好、损坏 JSON 均覆盖。
- 实际 Tk 窗口即时切换中文 → English → Auto；验证分组、搜索、内置/同名自定义预设、Mod 勾选、顺序和 settings.save 字节不变。
- 48 项 Python（含真实 Tk）和 33 项几何、9 项语言规则测试通过。游戏内语言选择使用同一独立偏好文件；最终 DLL 运行验收见下方。
- 最终实机由用户按验收清单确认：游戏内语言按钮与中英文切换、外部启动器和 Steam 启动流程均通过；脚本核对本次新版初始化、语言选择、启动与退出日志、实际测试文件哈希及原始配置恢复。此项为用户实测确认，非自动 UI 测试。
