using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;

namespace Sts2ModLauncherCompanion;

/// <summary>Only the manager's own language; no game/Steam setting is changed.</summary>
internal static class LanguageCodes
{
    private static readonly HashSet<string> Chinese = new(StringComparer.Ordinal)
    {
        "zhs", "zht", "chs", "cht", "schinese", "tchinese", "chinese",
        "simplifiedchinese", "traditionalchinese"
    };
    private static readonly HashSet<string> Other = new(StringComparer.Ordinal)
    {
        "english", "japanese", "koreana", "korean", "german", "french", "spanish",
        "russian", "portuguese", "brazilian", "italian", "polish", "turkish",
        "thai", "vietnamese", "ukrainian", "dutch", "swedish", "norwegian",
        "danish", "finnish", "hungarian", "romanian", "czech", "indonesian",
        "arabic", "bulgarian", "greek", "latam"
    };

    public static string Normalize(string? value) => value is "zh-CN" or "en" ? value : "auto";

    public static string? FromCode(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
            return null;
        string code = value.Trim().ToLowerInvariant().Replace('_', '-');
        if (Chinese.Contains(code) || code == "zh" || code.StartsWith("zh-", StringComparison.Ordinal))
            return "zh-CN";
        if (Other.Contains(code) || Regex.IsMatch(code, "^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$"))
            return "en";
        return null;
    }

    public static string Resolve(string? mode, string? game, string? steam, string? system)
    {
        string pref = Normalize(mode);
        return pref != "auto" ? pref : FromCode(game) ?? FromCode(steam) ?? FromCode(system) ?? "en";
    }
}
