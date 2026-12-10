using System;
using System.IO;
using Godot;

namespace Sts2ModLauncherCompanion;

internal static class FirstRunGuide
{
    private const string MarkerName = "sts2_launcher_steam_guide.txt";
    private static bool shownThisSession;

    public static void TryShow(Node menu)
    {
        if (shownThisSession || !GodotObject.IsInstanceValid(menu) || !menu.IsInsideTree())
            return;

        try
        {
            string exe = Path.Combine(LauncherHelper.ModDir, LauncherHelper.ExeName);
            if (!File.Exists(exe))
            {
                CompanionLog.Write("Packaged EXE not found; first-run Steam guide skipped");
                return;
            }

            string marker = Path.Combine(Godot.OS.GetUserDataDir(), MarkerName);
            if (File.Exists(marker) && string.Equals(File.ReadAllText(marker), exe, StringComparison.OrdinalIgnoreCase))
                return;

            var guide = new AcceptDialog
            {
                Title = "STS2 Mod 启动器 · 首次设置",
                DialogText = "让 Steam 每次先打开 Mod 管理器\n\n"
                    + "1. 点下面的「复制 Steam 启动选项」，然后退出游戏。\n"
                    + "2. 在 Steam 库右键《杀戮尖塔 2》，进入「属性 → 通用」，"
                    + "把复制的内容粘贴到「启动选项」。\n"
                    + "3. 点 Steam 的「开始游戏」。在管理器里选好 Mod，再点「启动 Mod 版」。\n\n"
                    + "游戏内入口在「设置 → 游戏设置」下方的 Modding 行。"
                    + "点「模组设置」后，可在「已下载的模组」上方找到启动器按钮。",
                DialogAutowrap = true,
                Transient = true,
                Exclusive = true,
                OkButtonText = "我知道了",
            };
            menu.AddChild(guide);
            var copy = guide.AddButton("复制 Steam 启动选项");
            copy.Pressed += () =>
            {
                DisplayServer.ClipboardSet($"\"{exe}\" --steam-entry %command%");
                copy.Text = "启动选项已复制";
                CompanionLog.Write("First-run Steam launch option copied");
            };
            guide.Confirmed += () =>
            {
                try
                {
                    File.WriteAllText(marker, exe);
                }
                catch (Exception ex)
                {
                    CompanionLog.Write("First-run guide acknowledgement failed: " + ex);
                }
                guide.QueueFree();
            };
            guide.Canceled += guide.QueueFree;
            guide.PopupCentered(new Vector2I(760, 360));
            shownThisSession = true;
            CompanionLog.Write("First-run Steam setup guide shown");
        }
        catch (Exception ex)
        {
            CompanionLog.Write("First-run Steam setup guide failed: " + ex);
        }
    }
}
