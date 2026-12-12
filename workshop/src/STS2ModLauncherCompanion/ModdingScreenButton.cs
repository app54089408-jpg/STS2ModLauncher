using System;
using Godot;

namespace Sts2ModLauncherCompanion;

/// <summary>
/// Injects a Godot Button into the official Modding screen.
/// Target nodes/methods are located by reflection so no game type is required
/// at compile time. Only Godot engine primitives are used directly.
/// </summary>
internal static class ModdingScreenButton
{
    private const string ButtonNodeName = "Sts2LauncherCompanionButton";
    private const string RowNodeName = "Sts2LauncherCompanionActions";

    /// <param name="screen">The NModdingScreen instance supplied by Harmony __instance.</param>
    /// <param name="source">Which patch fired (for logging).</param>
    public static void TryAdd(Node screen, string source)
    {
        try
        {
            if (screen.FindChild(ButtonNodeName, recursive: true, owned: false) is Button existing)
            {
                RefreshLanguage(existing);
                return; // already injected by _Ready or OnSubmenuOpened
            }

            var title = screen.FindChild("InstalledModsTitle", recursive: true, owned: false) as Control;
            var getMods = screen.FindChild("GetModsButton", recursive: true, owned: false) as Control;
            var parent = title?.GetParent() as Control
                ?? getMods?.GetParent() as Control
                ?? screen.FindChild("ModsBorder", recursive: true, owned: false) as Control
                ?? screen as Control;
            if (parent is null)
            {
                CompanionLog.Write("ModdingScreen parent not found (" + source + ")");
                return;
            }

            var button = new Button
            {
                Name = ButtonNodeName,
                CustomMinimumSize = new Vector2(260, 48),
                MouseFilter = Control.MouseFilterEnum.Stop,
                ZIndex = 100
            };
            RefreshLanguage(button);
            var language = new Button
            {
                Name = "Sts2LauncherLanguageButton",
                Text = "语言 / Language",
                TooltipText = "切换 Mod 管理器语言 / Change the manager language",
                CustomMinimumSize = new Vector2(120, 48),
                MouseFilter = Control.MouseFilterEnum.Stop,
                ZIndex = 100,
            };
            var row = new HBoxContainer
            {
                Name = RowNodeName,
                CustomMinimumSize = new Vector2(380, 48),
                MouseFilter = Control.MouseFilterEnum.Pass,
                SizeFlagsHorizontal = Control.SizeFlags.ShrinkBegin,
                ZIndex = 100,
            };

            button.Pressed += () =>
            {
                if (LauncherHelper.OpenLauncher())
                    QuitGame(screen);
            };
            language.Pressed += () => LauncherLanguage.ShowPicker(screen, () => RefreshLanguage(button));
            row.AddChild(button);
            row.AddChild(language);
            parent.AddChild(row);
            // The v0.114.0 title and Workshop buttons sit above the panel.
            var anchor = title ?? getMods;
            if (parent is not Container)
            {
                row.Size = row.GetCombinedMinimumSize();
                row.Position = anchor is not null
                    ? new Vector2(anchor.Position.X, anchor.Position.Y - row.GetCombinedMinimumSize().Y - 8f)
                    : new Vector2(16f, 16f);
            }
            row.Show();
            CompanionLog.Write("Launcher button added from " + source + " under " + parent.GetPath()
                + " (with language selector)");
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Button injection failed from " + source + ": " + ex);
        }
    }

    private static void RefreshLanguage(Button button)
    {
        bool english = LauncherLanguage.IsEnglish();
        button.Text = english ? "Open STS2 Mod Launcher" : "启动 STS2 Mod 启动器";
        button.TooltipText = english ? "Quit the game and open STS2 Mod Launcher" : "退出游戏并打开 STS2 Mod Launcher";
    }

    private static void QuitGame(Node screen)
    {
        try
        {
            SceneTree? tree = screen.GetTree();
            if (tree is not null)
            {
                CompanionLog.Write("Quitting game so the launcher can edit settings safely");
                tree.Quit(0);
            }
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Quit game failed: " + ex);
        }
    }
}
