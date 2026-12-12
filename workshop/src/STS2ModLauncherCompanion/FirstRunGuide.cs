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
                DialogAutowrap = true,
                Transient = true,
                Exclusive = true,
            };
            menu.AddChild(guide);
            var copy = guide.AddButton("");
            var language = guide.AddButton("语言 / Language");
            bool copied = false;

            void RefreshLanguage()
            {
                bool english = LauncherLanguage.IsEnglish();
                guide.Title = english ? "STS2 Mod Launcher · First-time setup" : "STS2 Mod 启动器 · 首次设置";
                guide.DialogText = english
                    ? "Open the mod manager before every Steam launch\n\n"
                      + "1. Click Copy Steam launch option below, then fully quit the game.\n"
                      + "2. In Steam Library, open the game's Properties → General. Back up your original launch options and paste the copied command.\n"
                      + "3. Click Play in Steam. Choose your mods in the manager, then click Play with mods.\n\n"
                      + "You can also open the manager or change its language from Settings → Modding → Mod Settings, near Installed Mods."
                    : "让 Steam 每次先打开 Mod 管理器\n\n"
                      + "1. 点下面的「复制 Steam 启动选项」，然后完全退出游戏。\n"
                      + "2. 在 Steam 库右键《杀戮尖塔 2》，进入「属性 → 通用」，备份原启动参数后，"
                      + "把复制的内容粘贴到「启动选项」。\n"
                      + "3. 点 Steam 的「开始游戏」。在管理器里选好 Mod，再点「启动 Mod 版」。\n\n"
                      + "游戏内入口在「设置 → 游戏设置」下方的 Modding 行。"
                      + "点「模组设置」后，可在「已下载的模组」附近找到启动器和语言选择按钮。";
                guide.OkButtonText = english ? "Got it" : "我知道了";
                copy.Text = copied
                    ? (english ? "Launch option copied" : "启动选项已复制")
                    : (english ? "Copy Steam launch option" : "复制 Steam 启动选项");
            }
            RefreshLanguage();
            language.Pressed += () => LauncherLanguage.ShowPicker(guide, RefreshLanguage);
            copy.Pressed += () =>
            {
                DisplayServer.ClipboardSet($"\"{exe}\" --steam-entry %command%");
                copied = true;
                RefreshLanguage();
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
            guide.PopupCentered(new Vector2I(800, 390));
            shownThisSession = true;
            CompanionLog.Write("First-run Steam setup guide shown");
        }
        catch (Exception ex)
        {
            CompanionLog.Write("First-run Steam setup guide failed: " + ex);
        }
    }
}
