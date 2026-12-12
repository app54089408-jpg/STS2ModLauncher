using System;
using System.Collections;
using System.Linq;
using System.Reflection;

namespace Sts2ModLauncherCompanion;

/// <summary>
/// Reflection-only helpers for game APIs.
///
/// Why reflection: game types such as SaveManager / SettingsSave / ModSettings /
/// NModdingScreen change between patches. Resolving them by string keeps this
/// companion binary loadable across minor updates, and satisfies the
/// "no hard compile-time dependency on complex game types" requirement.
///
/// The ONLY compile-time game reference is ModInitializerAttribute in
/// CompanionEntry.cs, which the game loader requires.
/// </summary>
internal static class GameReflection
{
    private const BindingFlags AnyInstance =
        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
    private const BindingFlags AnyStatic =
        BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;

    /// <summary>Find a loaded assembly by simple name (case-insensitive).</summary>
    public static Assembly? FindAssembly(string simpleName)
    {
        foreach (Assembly asm in AppDomain.CurrentDomain.GetAssemblies())
        {
            if (string.Equals(asm.GetName().Name, simpleName, StringComparison.OrdinalIgnoreCase))
                return asm;
        }
        try { return Assembly.Load(simpleName); }
        catch { return null; }
    }

    /// <summary>Find a type by full name in any loaded assembly, then by "Name, Assembly".</summary>
    public static Type? FindType(string fullName)
    {
        foreach (Assembly asm in AppDomain.CurrentDomain.GetAssemblies())
        {
            Type? t = asm.GetType(fullName, throwOnError: false, ignoreCase: false);
            if (t is not null) return t;
        }
        try { return Type.GetType(fullName + ", sts2", throwOnError: false, ignoreCase: false); }
        catch { return null; }
    }

    /// <summary>Read a property or field (public or non-public, instance or static).</summary>
    public static object? GetMember(object? target, string name)
    {
        if (target is null) return null;
        Type type = target.GetType();
        try
        {
            PropertyInfo? prop = type.GetProperty(name, AnyInstance | AnyStatic);
            if (prop is not null) return prop.GetValue(target);
        }
        catch { /* ignore and try field */ }
        try
        {
            FieldInfo? field = type.GetField(name, AnyInstance | AnyStatic);
            if (field is not null) return field.GetValue(target);
        }
        catch { /* ignore */ }
        return null;
    }

    /// <summary>Find a method by name and optional parameter count.</summary>
    public static MethodInfo? FindMethod(Type type, string name, int paramCount = -1)
    {
        return type.GetMethods(AnyInstance | AnyStatic)
            .FirstOrDefault(m => m.Name == name && (paramCount < 0 || m.GetParameters().Length == paramCount));
    }

    private static object? ReadSettingsSave()
    {
        Type? type = FindType("MegaCrit.Sts2.Core.Saves.SaveManager");
        object? instance = type?.GetProperty("Instance", AnyStatic)?.GetValue(null)
                        ?? type?.GetField("Instance", AnyStatic)?.GetValue(null);
        return GetMember(instance, "SettingsSave");
    }

    public static string? ReadLanguage()
    {
        try
        {
            object? settings = ReadSettingsSave();
            return (GetMember(settings, "Language") ?? GetMember(settings, "LanguageCode"))?.ToString();
        }
        catch { return null; }
    }

    // Live settings distinguish a user request from the temporary window state
    // during a mode/DPI transition. An unknown member leaves its value unknown.
    public static (bool? Fullscreen, int? Display) ReadVideoSettings()
    {
        try
        {
            object? settings = ReadSettingsSave();
            object? fullscreen = GetMember(settings, "Fullscreen")
                ?? GetMember(settings, "FullScreen")
                ?? GetMember(settings, "IsFullscreen")
                ?? GetMember(settings, "IsFullScreen");
            object? display = GetMember(settings, "TargetDisplay")
                ?? GetMember(settings, "TargetDisplayIndex");
            return (fullscreen is bool enabled ? enabled : null,
                display is int index ? index : null);
        }
        catch
        {
            return (null, null);
        }
    }

    /// <summary>
    /// READ-ONLY access to:
    ///     SaveManager.Instance.SettingsSave.ModSettings.ModList
    ///
    /// This mirrors grassdog0/MTS2 ModTheSpire2Entry.HotManage.cs. It is used
    /// here only for diagnostics (log entry count). DO NOT call Save()/Write()
    /// or mutate this list from the companion: the whole point of the launcher
    /// is that settings.save is edited BEFORE the game starts.
    ///
    /// TODO(v0.115+): verify property names against a newer sts2.dll with
    /// ILSpy if ReadModList() starts returning null.
    /// </summary>
    public static IList? ReadModList()
    {
        try
        {
            object? settingsSave = ReadSettingsSave();
            object? modSettings = GetMember(settingsSave, "ModSettings");
            object? modList = GetMember(modSettings, "ModList");
            return modList as IList;
        }
        catch (Exception ex)
        {
            CompanionLog.Write("ReadModList failed: " + ex);
            return null;
        }
    }
}
