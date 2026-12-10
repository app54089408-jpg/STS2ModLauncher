using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;

namespace Sts2ModLauncherCompanion;

/// <summary>
/// Starts the packaged launcher. Priority:
///   1. STS2ModLauncher.exe  (PyInstaller one-file build, if provided)
///   2. run.bat              (portable script + bundled sts2_mod_launcher.py)
///
/// The launcher files must sit in the SAME directory as this DLL, because the
/// game copies the whole workshop Content/ folder into the mod directory.
/// </summary>
internal static class LauncherHelper
{
    public const string ExeName = "STS2ModLauncher.exe";
    public const string BatName = "run.bat";

    public static string ModDir =>
        Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? AppContext.BaseDirectory;

    public static bool OpenLauncher()
    {
        try
        {
            string modDir = ModDir;
            string exe = Path.Combine(modDir, ExeName);
            string bat = Path.Combine(modDir, BatName);

            string? target = File.Exists(exe) ? exe : File.Exists(bat) ? bat : null;
            if (target is null)
            {
                CompanionLog.Write(
                    "Launcher not found. Expected " + ExeName + " or " + BatName + " in " + modDir);
                return false;
            }

            var psi = new ProcessStartInfo
            {
                FileName = target,
                WorkingDirectory = modDir,
                UseShellExecute = string.Equals(target, bat, StringComparison.OrdinalIgnoreCase)
            };
            psi.ArgumentList.Add("--wait-for-pid=" + Environment.ProcessId);
            if (!psi.UseShellExecute)
            {
                // A game started by the launcher can inherit its expired one-file extraction path.
                psi.Environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1";
            }

            // The launcher waits for this PID to disappear before showing its UI,
            // so it never writes settings.save while the game is still running.

            using var launcher = Process.Start(psi);
            if (launcher is null)
            {
                CompanionLog.Write("Failed to start launcher: no process returned for " + target);
                return false;
            }
            CompanionLog.Write("Started launcher: " + target);
            return true;
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Failed to start launcher: " + ex);
            return false;
        }
    }
}
