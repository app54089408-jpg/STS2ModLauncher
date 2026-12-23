STS2 Mod Launcher 使用说明（启动器 v1.4.1 / 伴随组件 v0.1.6）
================================

English quick start
-------------------
Grouping: in All mods or any group, click a mod name (Ctrl or Shift for multiple rows), then Add to group. Choose a destination and click Add, or choose “Create and add…” for a new group. The On checkbox controls launch, not grouping. Adding mods keeps their existing groups.

Windows x64: extract the package and open STS2ModLauncher.exe (Python/Tcl/Tk included). With the Workshop companion enabled, click Copy Steam launch option in the first-run guide and fully quit the game. In Steam Library → Properties → General, save your old launch options and paste the copied command. Play opens the manager; choose mods, then Play with mods. Clear the copied option to restore normal Steam startup. Language: Auto / 简体中文 / English at the top of the manager or in Settings → Modding. Auto follows game, then Steam/Windows language; no network or account login required. Mod authors' text remains unchanged. Standalone script package requires 64-bit Python 3.10–3.13 with tkinter.

一、这是干什么的
STS2 Mod Launcher 是《杀戮尖塔 2》(Slay the Spire 2) 的 Mod 启动管理器。
它可以在启动游戏前，用一个图形界面勾选要启用的 Mod、管理 Mod 分组、保存预设、调整加载顺序，并把选择写入游戏的 settings.save，然后启动 Steam 进入游戏。
Windows 一键包包含 EXE、伴随 DLL、manifest、Python 源码、run.bat 与本说明。工坊版使用同样六个文件。独立脚本版只有 run.bat、sts2_mod_launcher.py、README-zh.txt。个人配置、备份和封面缓存会在本机生成，不随包分发。

二、怎么使用
1. 把本压缩包解压到一个你有写入权限的文件夹（建议不要放在系统盘受保护目录）。
2. Windows 一键包双击 STS2ModLauncher.exe 即可。run.bat 若发现随包 EXE 会优先运行它；脚本版则检查 Python 后运行脚本。无需为一键包单独安装 Python。
3. 在列表里勾选本次要启用的 Mod，按需设置分组/预设/顺序后，点右下角“启动 Mod 版”或“启动原版”。
   点“启动原版”会关闭全部 Mod；点“启动 Mod 版”会按当前勾选写入游戏设置。

从 Steam 的「开始游戏」先打开管理器
1. 在游戏里启用带 STS2ModLauncher.exe 的工坊伴随 Mod，进到主菜单后，在首次设置弹窗点「复制 Steam 启动选项」，确认后退出游戏。以后也可在管理器中点「Steam 启动入口」→「复制启动选项」。
2. 在 Steam 库右键 Slay the Spire 2，打开「属性 → 通用 → 启动选项」。保留一份原有启动参数，再粘贴复制的内容。Steam 默认的游戏命令由末尾的 %command% 提供。
3. 以后点 Steam 的「开始游戏」会先打开管理器。选完 Mod 后点启动；关闭管理器可取消这次启动。清除这条启动选项即可恢复 Steam 的默认行为。
4. 设置中的 EXE 路径需要一直可用。移动或删除 Mod 文件夹前，请更新或清除 Steam 启动选项。第一次从未启动过游戏时，先运行一次以生成 settings.save。

语言选项：管理器右上角或游戏内 Modding 页中的「语言 / Language」可设自动、简体中文、English。自动优先跟随游戏语言，缺失时使用 Steam/Windows 语言；不按下载服务器或 IP 猜测。手动选择单独保存，切换界面不改游戏 settings.save、Mod 勾选、预设或作者简介。

三、运行环境要求
- Windows 一键包及工坊 EXE 不需要另装 Python。仅三文件独立脚本版需要 64 位 Python 3.10 – 3.13，安装时请包含 tkinter（Tcl/Tk）并加入 PATH。
- run.bat 会检查常见安装目录和 PATH，选择符合要求的 Python。如果找不到，窗口会显示错误并停下来。请安装符合要求的版本，启用 Tcl/Tk，并把 python.exe 所在目录加入 PATH。
- 随伴随 Mod 发布的 STS2ModLauncher.exe 已包含 64 位 Python、Tcl/Tk 和 Pillow，可以直接运行。
- 脚本版不要求 Pillow，但建议在 Python 环境安装 Pillow（python -m pip install Pillow），以读取 JPEG、WebP、BMP 等封面；没有 Pillow 时仅支持 PNG 和 GIF。
- 程序首次运行需要能找到游戏的 settings.save（请先正常启动一次游戏，让游戏生成该文件）。
- 本程序只支持 Windows。

四、功能说明
1. Mod 分组（默认三类，可新建/重命名/删除，也可自行把 Mod 加入或移出分组）：
   - 皮肤外观：纯外观、立绘、动画等，一般不影响对局规则。
   - 影响联机（需同步）：会改变对局或联机体验，联机时需玩家同步启用。分组是辅助分类，不代表联机兼容性验证。
   - 本地工具与内容：单机工具、辅助库、内容扩展等。
   点击左侧分组名可筛选列表，并可“全选本组 / 取消本组”。
   加入分组：在“全部 Mod”或任意组中点击 Mod 名称选中行（Ctrl 多选、Shift 连选），点“加入分组”，在弹窗中选择目标组后点“加入”，也可双击目标组。不要先切换左侧分组。“启用”复选框用于控制启动，与选中行不同。
   点“新建并加入…”可直接创建分组并加入所选 Mod。“将新增”只统计尚未在目标组中的 Mod。添加不会移出原组，也不会改变启用状态和加载顺序。
   需要移动时，先加入目标组，再从原组中选中相应行点“移出分组”；该操作只移除当前组的归属，不删除 Mod。
2. 预设：顶部“预设”下拉框可切换预设，支持“应用预设 / 保存当前为预设 / 新建预设 / 删除预设”。
   内置预设包括：纯原版、顾问（纯净）、本地工具全开、皮肤外观全开、影响联机全套、当前已启用。
3. 加载顺序：选中列表行，在列表下方「加载顺序」使用上移、下移、置顶、置底、依赖排序或恢复游戏顺序；顺序会保存在配置里，写回 settings.save 时按此顺序排列。
4. 自动翻译开关与改译名：顶部勾选“自动翻译名称”可将内置字典识别的常见英文名称显示为中文，未收录的名称尝试词汇替换；点“改译名”可手动修改某个 Mod 的显示名称，自定义译名会优先生效。
5. 启动前自动备份 settings.save：每次点“启动 Mod 版 / 启动原版”写入设置前，程序会自动把当前的 settings.save 备份到启动器数据目录的 backups 文件夹，备份文件名带时间戳。
6. 预设分享：调整勾选和顺序后点“复制预设分享码”。导入后会列出缺项。新版分享码也包含已识别的工坊条目编号，可以下载全部工坊缺项，或按住 Ctrl 多选后点「下载所选」。Steam 下载完成后点「重新扫描并应用」。旧码可继续导入，本地 Mod 或缺编号的旧码需要自行安装相应文件。
7. Mod 详情：点击列表行，在右侧查看 Mod 封面、manifest 的说明、版本和前置。封面可点击放大；优先显示 Mod 自带的预览图，其次是 Steam 工坊封面及本地缓存。没有封面或离线且无缓存时，会显示占位提示，不会阻塞勾选与启动。点“编辑别名 / 备注”保存个人标注，别名优先显示。
8. 依赖检查：启动 Mod 版前会提示未安装或未勾选的前置。可以取消并补齐前置，也可以确认继续。
9. 启动变更日志：检测到游戏进程后保存本地快照，后续比较 manifest 版本和同目录 DLL、PCK 的文件大小、修改时间。离线可查看本地新增、更新和移除记录。
10. 更新提醒：每次打开管理器时检查本地变更和 Steam 已知的待更新状态。「我知道了」记住本次版本；「下次提醒」保留本次提示；「立即更新工坊项」把待更新条目交给 Steam；「关闭自动提醒」会一直生效，直到重新勾选「自动提醒更新」。离线可看本地变更，下载和订阅需要 Steam 在线。
11. 游戏显示器：在启动器点「游戏显示器」，选择主屏、副屏或「跟随游戏设置」。启用伴随 Mod 后，下次进入游戏主菜单时按所选屏幕校正窗口。全屏修复会校验实际客户区是否完整覆盖目标屏幕，并在游戏内切换显示器后重新检查，避免露出桌面或跨屏。窗口模式保持玩家选择，不强制全屏。屏幕暂时断开时先用主屏，重新连接后再次启动即可回到原先所选屏幕。
12. 界面：三栏工作区，搜索、状态筛选、详情列与封面预览。可即时切换深色 / 浅色 / 跟随系统，记住外观偏好，保留当前勾选和顺序。

五、重要提醒
- 使用前请先完全退出游戏再操作；游戏正在运行时启动会被程序拦截，否则设置可能被游戏覆盖。
- DLL 类 Mod 无法热加载：修改 Mod 启用状态或加载顺序后，需要重启游戏才能生效。
- 不要和 ModTheSpire2 同时管理 Mod 列表，两者同时写 settings.save 可能互相覆盖，导致加载异常。
- 如果启动后 Mod 没生效、顺序错乱或游戏设置异常，请先退出游戏，到本目录 backups 文件夹里按时间找到最近的 settings.save 备份，用它恢复游戏的 settings.save；也可以重新运行启动器选择“纯原版/启动原版”。
- 本程序通过 Steam 传入的游戏命令或 Steam 客户端运行游戏，不修改游戏本体文件。启动前写入 Mod 列表，显示器偏好保存在用户设置目录。
- 独立解压版可写时，launcher_config.json、backups 和 preview_cache 保存在启动器旁边；只读时使用 %APPDATA%\STS2ModLauncher。已安装的本地伴随组件和工坊组件使用该用户目录下的独立子目录，工坊版为 workshop-3853841565；避免游戏把配置 JSON 当作 manifest。首次运行迁移仍存在的旧配置、备份和缓存，不覆盖已有新版配置。旧配置经验证后归档为 launcher_config.json.migrated（只读目录则保留原文件）。升级前仍建议备份。


六、升级与验证
- v1.4.1 修复跨组添加，沿用 v0.1.6 伴随组件及原配置格式。使用本地测试数据验证了中英文界面、跨组多选、直接新建、取消、去重和保存后重读。未改动游戏启动与写档流程。
- v1.4 / v0.1.6 针对 v0.115.0 构建，通过真实 Steam 启动、双屏精确全屏、普通窗口切换、Modding 按钮与 LoadOrderManager 共存测试；43 项 Python（含实际 Windows 弹窗测试）和 33 项 C# 检查通过。
- 从旧版升级：完全退出游戏和启动器，再替换发行包中的六个程序文件。保留原 launcher_config.json、backups 和预览缓存；无需重新导入原有预设，现有 Steam 启动选项在 EXE 路径不变时也无需重设。
- 如果移动到另一个文件夹，删除或修改 Steam 的旧启动选项，防止路径失效。
    
外观选项（新版工作区）：窗口右上角可即时切换「深色 / 浅色 / 跟随系统」。浅色采用柔和灰绿白；程序记住偏好，切换不会改变当前 Mod 配置。跟随系统仅读取 Windows 的应用主题颜色设置。原有配置没有外观字段时使用深色。


升级说明：正常工坊更新不需要重新设置 Steam 启动选项。本地和工坊若存在同 ID 的重复 Mod，选中一个来源会自动关闭另一个；旧版启用记录按游戏当前来源迁移。

新版所有主要弹窗居中于管理器，兼容左侧负坐标屏幕，不遮出可用区域。工坊正常更新不必重新设置 Steam 启动路径。
注意：本地和工坊同 ID 重复安装时，管理器只选择一个来源；游戏自身可能在退出时合并其勾选状态，管理器在下一次启动前会重新应用所选来源。建议只保留一个版本。
