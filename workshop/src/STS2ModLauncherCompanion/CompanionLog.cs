using System;
using System.IO;

namespace Sts2ModLauncherCompanion;

/// <summary>
/// Tiny file logger. Never touches settings.save; only appends to a log next to
/// the game executable (or falls back to the temp directory).
/// </summary>
internal static class CompanionLog
{
    private const string FileName = "sts2_launcher_companion.log";

    public static void Write(string message)
    {
        string line = DateTime.UtcNow.ToString("u") + " " + message + Environment.NewLine;
        try
        {
            string? exe = Environment.ProcessPath;
            string directory = string.Equals(Path.GetFileNameWithoutExtension(exe), "SlayTheSpire2",
                StringComparison.OrdinalIgnoreCase)
                ? Path.GetDirectoryName(exe)!
                : AppContext.BaseDirectory;
            File.AppendAllText(Path.Combine(directory, FileName), line);
            return;
        }
        catch
        {
            // Try the temp directory when the game folder is read-only.
        }

        try
        {
            File.AppendAllText(Path.Combine(Path.GetTempPath(), FileName), line);
        }
        catch
        {
            // Logging must never break the mod.
        }
    }
}
