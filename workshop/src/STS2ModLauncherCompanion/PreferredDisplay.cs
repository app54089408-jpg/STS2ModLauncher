using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using Godot;

namespace Sts2ModLauncherCompanion;

internal static class PreferredDisplay
{
    private const string PreferenceFile = "sts2_launcher_display.json";
    private static bool applied;

    public static void ApplyOnce()
    {
        if (applied || !OperatingSystem.IsWindows())
            return;
        applied = true;

        try
        {
            string path = Path.Combine(Godot.OS.GetUserDataDir(), PreferenceFile);
            if (!File.Exists(path))
                return;
            using JsonDocument preference = JsonDocument.Parse(File.ReadAllText(path));
            if (preference.RootElement.ValueKind != JsonValueKind.Object ||
                !preference.RootElement.TryGetProperty("monitor_id", out JsonElement value) ||
                value.ValueKind != JsonValueKind.String || string.IsNullOrEmpty(value.GetString()))
                return;

            int count = DisplayServer.GetScreenCount();
            if (count == 0)
                return;
            int primary = Math.Clamp(DisplayServer.GetPrimaryScreen(), 0, count - 1);
            int selected = FindDisplay(value.GetString()!, count, primary);
            if (selected < 0)
            {
                selected = primary;
                CompanionLog.Write("Preferred display disconnected; using the primary display for this launch");
            }

            PlaceWindow(selected);
            CompanionLog.Write("Game display preference applied on screen " + (selected + 1));
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Game display preference failed: " + ex);
        }
    }

    private static int FindDisplay(string identity, int count, int primary)
    {
        // Godot and Win32 may use different origins. In native desktop coordinates
        // the primary monitor starts at (0, 0); use physical pixels for both APIs.
        Vector2I primaryPosition = DisplayServer.ScreenGetPosition(primary);
        IntPtr previous = SetThreadDpiAwarenessContext(new IntPtr(-4));
        try
        {
            for (int screen = 0; screen < count; screen++)
            {
                Vector2I center = DisplayServer.ScreenGetPosition(screen) - primaryPosition
                    + DisplayServer.ScreenGetSize(screen) / 2;
                var point = new NativePoint { X = center.X, Y = center.Y };
                IntPtr monitor = MonitorFromPoint(point, 0);
                var info = new MonitorInfo { Size = (uint)Marshal.SizeOf<MonitorInfo>() };
                if (monitor == IntPtr.Zero || !GetMonitorInfo(monitor, ref info))
                    continue;

                var device = new DisplayDevice { Size = (uint)Marshal.SizeOf<DisplayDevice>() };
                EnumDisplayDevices(info.Name!, 0, ref device, 1); // EDD_GET_DEVICE_INTERFACE_NAME
                string? connected = string.IsNullOrEmpty(device.Identity) ? info.Name : device.Identity;
                if (string.Equals(connected, identity, StringComparison.OrdinalIgnoreCase))
                    return screen;
            }
            return -1;
        }
        finally
        {
            if (previous != IntPtr.Zero)
                SetThreadDpiAwarenessContext(previous);
        }
    }

    private static void PlaceWindow(int screen)
    {
        DisplayServer.WindowMode mode = DisplayServer.WindowGetMode();
        bool fullscreen = mode is DisplayServer.WindowMode.Fullscreen or DisplayServer.WindowMode.ExclusiveFullscreen;
        Rect2I usable = DisplayServer.ScreenGetUsableRect(screen);
        Rect2I target = fullscreen
            ? new Rect2I(DisplayServer.ScreenGetPosition(screen), DisplayServer.ScreenGetSize(screen))
            : usable;
        Rect2I actual = fullscreen
            ? new Rect2I(DisplayServer.WindowGetPosition(), DisplayServer.WindowGetSize())
            : new Rect2I(DisplayServer.WindowGetPositionWithDecorations(), DisplayServer.WindowGetSizeWithDecorations());
        if (DisplayServer.WindowGetCurrentScreen() == screen && target.Encloses(actual))
            return;

        // Re-enter fullscreen only once the ordinary window is entirely on the
        // destination monitor, so Windows can recalculate the mode at its DPI.
        if (mode != DisplayServer.WindowMode.Windowed)
            DisplayServer.WindowSetMode(DisplayServer.WindowMode.Windowed);
        DisplayServer.WindowSetCurrentScreen(screen);
        Vector2I size = DisplayServer.WindowGetSize();
        Vector2I frame = DisplayServer.WindowGetSizeWithDecorations() - size;
        Vector2I available = usable.Size - frame;
        Vector2I fitted = FitWithin(size, available);
        if (fitted != size)
            DisplayServer.WindowSetSize(fitted);

        Vector2I clientOffset = DisplayServer.WindowGetPosition() - DisplayServer.WindowGetPositionWithDecorations();
        Vector2I frameSize = DisplayServer.WindowGetSizeWithDecorations();
        Vector2I margin = (usable.Size - frameSize) / 2;
        DisplayServer.WindowSetPosition(usable.Position + clientOffset
            + new Vector2I(Math.Max(0, margin.X), Math.Max(0, margin.Y)));
        if (mode != DisplayServer.WindowMode.Windowed)
            DisplayServer.WindowSetMode(mode);
    }

    private static Vector2I FitWithin(Vector2I size, Vector2I available)
    {
        double scale = Math.Min(1.0, Math.Min((double)Math.Max(1, available.X) / Math.Max(1, size.X),
            (double)Math.Max(1, available.Y) / Math.Max(1, size.Y)));
        return new Vector2I(Math.Max(1, (int)(size.X * scale)), Math.Max(1, (int)(size.Y * scale)));
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativePoint { public int X, Y; }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct MonitorInfo
    {
        public uint Size;
        public NativeRect Bounds, WorkArea;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string? Name;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct DisplayDevice
    {
        public uint Size;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string? Name;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string? Description;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string? Identity;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string? Key;
    }

    [DllImport("user32.dll")]
    private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromPoint(NativePoint point, uint flags);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "GetMonitorInfoW", ExactSpelling = true)]
    private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "EnumDisplayDevicesW", ExactSpelling = true)]
    private static extern bool EnumDisplayDevices(string device, uint index, ref DisplayDevice info, uint flags);
}
