using System;
using System.IO;
using System.Text.Json;
using Godot;
using Microsoft.Win32;

namespace Sts2ModLauncherCompanion;

/// <summary>Shared, persistent and offline language choice for both entry points.</summary>
internal static class LauncherLanguage
{
    private const string FileName = "sts2_launcher_language.json";
    private const string PickerName = "Sts2LauncherLanguagePicker";
    private static string FilePath => Path.Combine(Godot.OS.GetUserDataDir(), FileName);

    public static string ReadMode()
    {
        try
        {
            using JsonDocument doc = JsonDocument.Parse(File.ReadAllText(FilePath));
            if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                doc.RootElement.TryGetProperty("language", out JsonElement value) &&
                value.ValueKind == JsonValueKind.String)
                return LanguageCodes.Normalize(value.GetString());
        }
        catch { /* missing/malformed preference: follow the user's locale */ }
        return "auto";
    }

    private static string? SteamLanguage()
    {
        string? env = System.Environment.GetEnvironmentVariable("SteamLanguage")
            ?? System.Environment.GetEnvironmentVariable("STEAM_LANGUAGE");
        if (!string.IsNullOrEmpty(env))
            return env;
        try
        {
            if (OperatingSystem.IsWindows())
                return Registry.GetValue(@"HKEY_CURRENT_USER\Software\Valve\Steam", "Language", null) as string;
        }
        catch { }
        return null;
    }

    public static bool IsEnglish() => LanguageCodes.Resolve(ReadMode(), GameReflection.ReadLanguage(),
        SteamLanguage(), Godot.OS.GetLocale()) == "en";

    private static void Save(string mode)
    {
        string path = FilePath;
        string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(temp, JsonSerializer.Serialize(new { language = LanguageCodes.Normalize(mode) }));
            File.Move(temp, path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temp))
                File.Delete(temp);
        }
    }

    public static void ShowPicker(Node owner, Action onChanged)
    {
        try { OpenPicker(owner, onChanged); }
        catch (Exception ex) { CompanionLog.Write("Language picker failed: " + ex); }
    }

    private static void OpenPicker(Node owner, Action onChanged)
    {
        if (!GodotObject.IsInstanceValid(owner) || !owner.IsInsideTree() ||
            owner.GetNodeOrNull(PickerName) is not null)
            return;
        var picker = new AcceptDialog
        {
            Name = PickerName,
            Title = "语言 / Language",
            DialogText = "选择 Mod 管理器语言（不改变游戏语言）\nChoose the mod manager language (does not change the game language).\n\n"
                + "自动：跟随游戏、Steam 或系统语言。\nAuto: follow game, Steam or system language.\n\n"
                + "当前 / Current: " + (IsEnglish() ? "English" : "简体中文"),
            DialogAutowrap = true,
            Transient = true,
            Exclusive = true,
            OkButtonText = "关闭 / Close",
        };
        owner.AddChild(picker);
        var auto = picker.AddButton("自动 / Auto");
        var chinese = picker.AddButton("简体中文");
        var english = picker.AddButton("English");

        void Choose(string mode)
        {
            try
            {
                Save(mode);
                onChanged();
                picker.Hide();
                picker.QueueFree();
                CompanionLog.Write("Launcher language preference set: " + mode);
            }
            catch (Exception ex)
            {
                picker.DialogText = "保存语言失败 / Unable to save language preference\n" + ex.Message;
                CompanionLog.Write("Launcher language preference failed: " + ex);
            }
        }
        auto.Pressed += () => Choose("auto");
        chinese.Pressed += () => Choose("zh-CN");
        english.Pressed += () => Choose("en");
        picker.Confirmed += picker.QueueFree;
        picker.Canceled += picker.QueueFree;
        picker.PopupCentered(new Vector2I(640, 300));
    }
}
