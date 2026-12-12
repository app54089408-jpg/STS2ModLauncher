using System;
using System.Collections;
using System.Reflection;
using System.Threading.Tasks;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Modding;

namespace Sts2ModLauncherCompanion;

/// <summary>
/// Entry point of the workshop companion mod.
///
/// The game loader only needs the ModInitializerAttribute; everything else
/// (SaveManager, NModdingScreen, ModSettings ...) is resolved by reflection.
///
/// Built against: Slay the Spire 2 v0.115.0 (sts2.dll in data_sts2_windows_x86_64).
/// Reference: grassdog0/MTS2 ModTheSpire2Entry.HotManage.cs
/// </summary>
[ModInitializer(nameof(Initialize))]
public static class CompanionEntry
{
    private const string HarmonyId = "sts2.modlauncher.companion";
    private const string ScreenTypeName = "MegaCrit.Sts2.Core.Nodes.Screens.ModdingScreen.NModdingScreen";
    private const string MenuTypeName = "MegaCrit.Sts2.Core.Nodes.Screens.MainMenu.NMainMenu";

    public static void Initialize()
    {
        try
        {
            CompanionLog.Write("STS2ModLauncherCompanion 0.1.6 initializing (build target v0.115.0; revision 5, language selection)");

            var harmony = new Harmony(HarmonyId);
            PatchModdingScreen(harmony);
            PatchMainMenu(harmony);

            // Diagnostic only: never writes to settings.save.
            IList? modList = GameReflection.ReadModList();
            CompanionLog.Write("ModList entries (read-only): " + (modList?.Count.ToString() ?? "unavailable"));

            CompanionLog.Write("Initialization done");
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Initialize failed: " + ex);
        }
    }

    /// <summary>
    /// Patch NModdingScreen._Ready and OnSubmenuOpened using MethodInfo obtained
    /// via reflection. The postfix takes object __instance, which Harmony can
    /// inject because object is assignable from the real screen type.
    /// </summary>
    private static void PatchModdingScreen(Harmony harmony)
    {
        Type? screenType = GameReflection.FindType(ScreenTypeName);
        if (screenType is null)
        {
            CompanionLog.Write(ScreenTypeName + " not found; button injection skipped");
            return;
        }

        MethodInfo? postfix = typeof(CompanionEntry).GetMethod(
            nameof(OnModdingScreenReady), BindingFlags.Static | BindingFlags.NonPublic);
        if (postfix is null)
        {
            CompanionLog.Write("Postfix method not found");
            return;
        }

        foreach (string methodName in new[] { "_Ready", "OnSubmenuOpened" })
        {
            MethodInfo? target = GameReflection.FindMethod(screenType, methodName);
            if (target is null)
            {
                CompanionLog.Write("NModdingScreen." + methodName + " not found");
                continue;
            }
            try
            {
                harmony.Patch(target, postfix: new HarmonyMethod(postfix));
                CompanionLog.Write("Patched NModdingScreen." + methodName);
            }
            catch (Exception ex)
            {
                CompanionLog.Write("Patch NModdingScreen." + methodName + " failed: " + ex);
            }
        }
    }

    private static void PatchMainMenu(Harmony harmony)
    {
        Type? menuType = GameReflection.FindType(MenuTypeName);
        MethodInfo? target = menuType is null ? null : GameReflection.FindMethod(menuType, "_Ready", 0);
        if (target is null)
        {
            CompanionLog.Write("NMainMenu._Ready not found; first-run guide skipped");
            return;
        }

        try
        {
            harmony.Patch(target, postfix: new HarmonyMethod(typeof(CompanionEntry), nameof(OnMainMenuReady)));
            CompanionLog.Write("Patched NMainMenu._Ready");
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Patch NMainMenu._Ready failed: " + ex);
        }
    }

    private static void OnMainMenuReady(object __instance)
    {
        if (__instance is Node menu)
            Callable.From(() =>
            {
                if (!GodotObject.IsInstanceValid(menu) || !menu.IsInsideTree())
                    return;
                _ = ShowMainMenuTools(menu);
            }).CallDeferred();
    }

    private static async Task ShowMainMenuTools(Node menu)
    {
        await PreferredDisplay.ApplyOnce();
        if (GodotObject.IsInstanceValid(menu) && menu.IsInsideTree())
            FirstRunGuide.TryShow(menu);
    }

    private static void OnModdingScreenReady(object __instance)
    {
        if (__instance is not Node screen)
            return;

        Callable.From(() =>
        {
            if (GodotObject.IsInstanceValid(screen) && screen.IsInsideTree())
                ModdingScreenButton.TryAdd(screen, "NModdingScreen reflection patch");
        }).CallDeferred();
    }
}
