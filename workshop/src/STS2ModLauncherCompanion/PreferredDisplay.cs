using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading.Tasks;
using Godot;
using WindowMode = Godot.DisplayServer.WindowMode;

namespace Sts2ModLauncherCompanion;

internal static class PreferredDisplay
{
    private const string PreferenceFile = "sts2_launcher_display.json";
    private const uint NoZOrder = 0x0004;
    private const uint NoActivate = 0x0010;
    private const uint NoOwnerZOrder = 0x0200;
    private const uint NoSendChanging = 0x0400;
    private const long CaptionOrResizeFrame = 0x00C40000;
    private const int ExtendedFrameBounds = 9;
    private static Task? startup;

    private readonly record struct Placement(int Screen, WindowMode Mode);
    private readonly record struct NativeGeometry(IntPtr Handle, DisplayBounds Monitor,
        DisplayBounds Outer, DisplayBounds Client, DisplayBounds? MappedClient,
        DisplayBounds? Visible, bool Borderless, uint Dpi);
    private readonly record struct Observation(
        Placement Target, int ActualScreen, WindowMode ActualMode,
        DisplayBounds Expected, DisplayBounds Actual, Vector2I EngineSize,
        NativeGeometry? Native);

    public static Task ApplyOnce()
    {
        if (!OperatingSystem.IsWindows() || Engine.GetMainLoop() is not SceneTree tree)
            return Task.CompletedTask;
        return startup ??= Initialize(tree);
    }

    private static async Task Initialize(SceneTree tree)
    {
        try
        {
            // The game's first video setting and DPI events must settle first.
            await Delay(tree, 0.35);
            int count = DisplayServer.GetScreenCount();
            if (count <= 0)
                return;
            int primary = PrimaryScreen(count);
            var video = GameReflection.ReadVideoSettings();
            CompanionLog.Write($"Live video settings: fullscreen {video.Fullscreen?.ToString() ?? "unknown"}, "
                + $"display {video.Display?.ToString() ?? "unknown"}");
            WindowMode actualMode = DisplayServer.WindowGetMode();
            string? identity = ReadPreference();
            int screen = identity is null
                ? ValidScreen(video.Display, count, CurrentScreen(count))
                : FindDisplay(identity, count, primary);
            if (screen < 0)
            {
                screen = primary;
                CompanionLog.Write("Preferred display disconnected; using the primary display for this launch");
            }

            Placement? pending = null;
            Observation? failed = null;
            WindowMode desired = DesiredMode(actualMode, video.Fullscreen);
            if (actualMode != WindowMode.Minimized && (identity is not null || IsFullscreen(desired)))
            {
                var target = new Placement(screen, desired);
                if (IsFullscreen(desired))
                    pending = target;
                if (!await CorrectPlacement(tree, target, "startup") && IsFullscreen(desired))
                {
                    failed = Capture(target);
                }
            }
            else if (IsFullscreen(desired))
            {
                pending = new Placement(screen, desired);
            }

            // Read again: a correction can itself make the game update the
            // live video settings. Don't treat that as another user request.
            _ = ObserveWindows(tree, GameReflection.ReadVideoSettings(), pending, failed);
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Game display preference failed: " + ex);
        }
    }

    private static async Task ObserveWindows(SceneTree tree, (bool? Fullscreen, int? Display) video,
        Placement? requested, Observation? failed)
    {
        Observation? previousMismatch = null;
        Placement? lastVerified = failed.HasValue ? null : requested;
        try
        {
            while (GodotObject.IsInstanceValid(tree))
            {
                await Delay(tree, 0.70);
                int count = DisplayServer.GetScreenCount();
                if (count <= 0)
                    continue;

                var currentVideo = GameReflection.ReadVideoSettings();
                WindowMode actualMode = DisplayServer.WindowGetMode();
                bool screenChanged = currentVideo.Display.HasValue && currentVideo.Display != video.Display;
                bool fullscreenChanged = currentVideo.Fullscreen.HasValue && currentVideo.Fullscreen != video.Fullscreen;
                video = currentVideo;
                if (screenChanged || fullscreenChanged)
                {
                    WindowMode desired = DesiredMode(actualMode, video.Fullscreen);
                    requested = IsFullscreen(desired)
                        ? new Placement(ValidScreen(video.Display, count, CurrentScreen(count)), desired)
                        : null;
                    previousMismatch = null;
                    failed = null;
                    lastVerified = null;
                }

                // After startup, follow in-game display changes. Don't keep
                // pulling the player back to the launcher's saved monitor.
                if (actualMode == WindowMode.Minimized || !DisplayServer.WindowIsFocused())
                {
                    previousMismatch = null;
                    continue;
                }
                WindowMode desiredMode = DesiredMode(actualMode, video.Fullscreen);
                if (requested is null && !IsFullscreen(desiredMode))
                {
                    previousMismatch = null;
                    failed = null;
                    lastVerified = null;
                    continue;
                }

                Placement next = requested ?? new Placement(CurrentScreen(count), desiredMode);
                next = next with { Screen = ValidScreen(next.Screen, count, PrimaryScreen(count)) };
                if (CheckPlacement(next))
                {
                    if (lastVerified != next || previousMismatch.HasValue || failed.HasValue)
                    {
                        if (!await StableFullscreen(tree, next))
                            continue;
                        LogPlacement(next, "game display change");
                        lastVerified = next;
                    }
                    requested = next;
                    previousMismatch = null;
                    failed = null;
                    continue;
                }

                // Two matching observations filter out normal, transient
                // changes. Failed identical geometry is not retried forever.
                Observation mismatch = Capture(next);
                if (previousMismatch != mismatch)
                {
                    previousMismatch = mismatch;
                    continue;
                }
                if (failed == mismatch)
                    continue;

                bool corrected = await CorrectPlacement(tree, next, "game display change");
                var after = GameReflection.ReadVideoSettings();
                // Don't discard a new player request received while the async
                // correction was settling.
                if (after.Fullscreen == false || (after.Display.HasValue && after.Display != video.Display
                    && after.Display != next.Screen))
                {
                    video = after;
                    requested = after.Fullscreen == false ? null
                        : new Placement(ValidScreen(after.Display, count, CurrentScreen(count)), next.Mode);
                    previousMismatch = null;
                    failed = null;
                    lastVerified = null;
                    continue;
                }
                video = after;
                requested = next;
                failed = corrected ? null : Capture(next);
                lastVerified = corrected ? next : null;
                previousMismatch = null;
            }
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Display observer failed: " + ex);
        }
    }

    private static async Task Delay(SceneTree tree, double seconds)
    {
        await tree.ToSignal(tree.CreateTimer(seconds, true, false, true), SceneTreeTimer.SignalName.Timeout);
    }

    private static string? ReadPreference()
    {
        try
        {
            string path = Path.Combine(Godot.OS.GetUserDataDir(), PreferenceFile);
            if (!File.Exists(path))
                return null;
            using JsonDocument preference = JsonDocument.Parse(File.ReadAllText(path));
            if (preference.RootElement.ValueKind == JsonValueKind.Object
                && preference.RootElement.TryGetProperty("monitor_id", out JsonElement value)
                && value.ValueKind == JsonValueKind.String)
            {
                string? identity = value.GetString();
                return string.IsNullOrWhiteSpace(identity) ? null : identity;
            }
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Display preference could not be read: " + ex.Message);
        }
        return null;
    }

    private static int PrimaryScreen(int count) => Math.Clamp(DisplayServer.GetPrimaryScreen(), 0, count - 1);

    private static int ValidScreen(int? screen, int count, int fallback)
        => screen.HasValue && screen.Value >= 0 && screen.Value < count ? screen.Value : fallback;

    private static int CurrentScreen(int count)
        => ValidScreen(DisplayServer.WindowGetCurrentScreen(), count, PrimaryScreen(count));

    private static bool IsFullscreen(WindowMode mode)
        => mode is WindowMode.Fullscreen or WindowMode.ExclusiveFullscreen;

    private static WindowMode DesiredMode(WindowMode actual, bool? fullscreen)
    {
        if (fullscreen == true && !IsFullscreen(actual))
            return WindowMode.Fullscreen;
        if (fullscreen == false && IsFullscreen(actual))
            return WindowMode.Windowed;
        return actual;
    }

    private static DisplayBounds Bounds(Rect2I rectangle)
        => new(rectangle.Position.X, rectangle.Position.Y, rectangle.Size.X, rectangle.Size.Y);

    private static DisplayBounds Bounds(NativeRect rectangle)
        => new(rectangle.Left, rectangle.Top, rectangle.Right - rectangle.Left, rectangle.Bottom - rectangle.Top);

    private static Observation Capture(Placement target)
    {
        bool fullscreen = IsFullscreen(target.Mode);
        DisplayBounds expected = Bounds(fullscreen
            ? new Rect2I(DisplayServer.ScreenGetPosition(target.Screen), DisplayServer.ScreenGetSize(target.Screen))
            : DisplayServer.ScreenGetUsableRect(target.Screen));
        Vector2I size = DisplayServer.WindowGetSize();
        DisplayBounds actual = Bounds(fullscreen
            ? new Rect2I(DisplayServer.WindowGetPosition(), size)
            : new Rect2I(DisplayServer.WindowGetPositionWithDecorations(), DisplayServer.WindowGetSizeWithDecorations()));

        // Win32's actual client rectangle detects gaps and DPI errors even if
        // the engine's logical position hasn't been updated yet.
        NativeGeometry? native = null;
        if (fullscreen && TryReadNativeGeometry(target.Screen, out NativeGeometry geometry))
        {
            native = geometry;
            expected = geometry.Monitor;
            actual = geometry.Client;
        }
        return new Observation(target, DisplayServer.WindowGetCurrentScreen(),
            DisplayServer.WindowGetMode(), expected, actual, size, native);
    }

    private static bool CheckPlacement(Placement target)
    {
        Observation state = Capture(target);
        if (state.ActualMode == WindowMode.Minimized)
            return false;
        if (IsFullscreen(target.Mode))
            return state.Expected.AcceptsFullscreen(state.Actual, state.Native.HasValue,
                state.Native?.Borderless == true, IsFullscreen(state.ActualMode), state.ActualScreen == target.Screen,
                state.EngineSize == DisplayServer.ScreenGetSize(target.Screen),
                target.Mode == WindowMode.ExclusiveFullscreen, state.ActualMode == WindowMode.ExclusiveFullscreen,
                state.Native?.Visible);
        if (state.ActualScreen != target.Screen || state.ActualMode != target.Mode)
            return false;
        if (target.Mode == WindowMode.Maximized)
            return true; // Windows owns the maximized border and taskbar area.

        return state.Expected.Accepts(state.Actual, false);
    }

    private static async Task<bool> CorrectPlacement(SceneTree tree, Placement target, string reason)
    {
        bool needsRestore = false;
        try
        {
            for (int attempt = 1; attempt <= 2; attempt++)
            {
                int count = DisplayServer.GetScreenCount();
                if (count <= 0)
                    return false;
                target = target with { Screen = ValidScreen(target.Screen, count, PrimaryScreen(count)) };
                if (CheckPlacement(target) && (!IsFullscreen(target.Mode) || await StableFullscreen(tree, target)))
                {
                    LogPlacement(target, reason);
                    return true;
                }
                if (DisplayServer.WindowGetMode() == WindowMode.Minimized)
                    return false;

                if (IsFullscreen(target.Mode))
                {
                    if (await CorrectFullscreen(tree, target))
                    {
                        LogPlacement(target, reason);
                        return true;
                    }
                    break;
                }

                // Set the mode and move the window on distinct frames. Windows
                // posts DPI/resize notifications which otherwise arrive after
                // fullscreen has already been restored.
                needsRestore = target.Mode != WindowMode.Windowed;
                if (DisplayServer.WindowGetMode() != WindowMode.Windowed)
                    DisplayServer.WindowSetMode(WindowMode.Windowed);
                await Delay(tree, 0.15);
                if (DisplayServer.WindowGetMode() == WindowMode.Minimized)
                    return false;

                count = DisplayServer.GetScreenCount();
                if (count <= 0)
                    return false;
                target = target with { Screen = ValidScreen(target.Screen, count, PrimaryScreen(count)) };
                DisplayServer.WindowSetCurrentScreen(target.Screen);
                await Delay(tree, 0.15);
                if (DisplayServer.WindowGetMode() == WindowMode.Minimized)
                    return false;
                await PositionOrdinaryWindow(tree, target.Screen);
                await Delay(tree, 0.15);

                if (DisplayServer.WindowGetMode() == WindowMode.Minimized)
                    return false;
                if (needsRestore)
                    DisplayServer.WindowSetMode(target.Mode);
                needsRestore = false;
                await Delay(tree, 0.45);
                if (CheckPlacement(target))
                {
                    LogPlacement(target, reason);
                    return true;
                }
            }

            Observation final = Capture(target);
            CompanionLog.Write($"Display placement failed ({reason}): screen {target.Screen + 1}, "
                + $"requested {target.Mode}, expected {final.Expected}, actual {final.Actual}, "
                + $"mode {final.ActualMode}, engine size {final.EngineSize}, "
                + NativeDiagnostic(final));
            return false;
        }
        catch (Exception ex)
        {
            CompanionLog.Write("Display correction failed (" + reason + "): " + ex);
            return false;
        }
        finally
        {
            try
            {
                if (needsRestore && DisplayServer.WindowGetMode() != WindowMode.Minimized)
                    DisplayServer.WindowSetMode(target.Mode);
            }
            catch (Exception ex)
            {
                CompanionLog.Write("Display mode restore failed: " + ex.Message);
            }
        }
    }

    private static async Task<bool> StableFullscreen(SceneTree tree, Placement target)
    {
        if (!CheckPlacement(target))
            return false;
        await Delay(tree, 0.35);
        return CheckPlacement(target);
    }

    private static async Task<bool> CorrectFullscreen(SceneTree tree, Placement target)
    {
        // Ordinary borderless fullscreen can be corrected without recreating
        // the window or re-entering the engine's DPI/mode transition.
        if (target.Mode == WindowMode.Fullscreen)
        {
            if (await CorrectNativeFullscreen(tree, target))
                return true;
            Observation state = Capture(target);
            if (state.Native?.Borderless == true && state.Expected.IsNear(state.Actual, 12))
                return false; // Don't restart a rounding cycle with WindowSetMode.
        }

        if (DisplayServer.WindowGetMode() == WindowMode.Minimized)
            return false;
        // A decorated window or wrong mode still needs the game engine's
        // normal mode/screen transition. Only attempt it once per correction.
        if (DisplayServer.WindowGetCurrentScreen() != target.Screen)
            DisplayServer.WindowSetCurrentScreen(target.Screen);
        if (DisplayServer.WindowGetMode() != target.Mode)
            DisplayServer.WindowSetMode(target.Mode);
        await Delay(tree, 0.70);
        if (await StableFullscreen(tree, target))
            return true;
        return target.Mode == WindowMode.Fullscreen && await CorrectNativeFullscreen(tree, target);
    }

    private static async Task<bool> CorrectNativeFullscreen(SceneTree tree, Placement target)
    {
        if (DisplayServer.WindowGetMode() is WindowMode.ExclusiveFullscreen or WindowMode.Minimized
            || !TryReadNativeGeometry(target.Screen, out NativeGeometry geometry) || !geometry.Borderless)
            return false;
        if (await StableFullscreen(tree, target))
            return true;
        if (!TryReadNativeGeometry(target.Screen, out geometry) || !geometry.Borderless)
            return false;
        if (!geometry.Monitor.TryOuterForClient(geometry.Outer, geometry.Client, out DisplayBounds baseline)
            || !geometry.Monitor.IsNear(baseline, 32))
            return false;

        IntPtr hwnd = geometry.Handle;
        DisplayBounds monitor = geometry.Monitor;
        DisplayBounds request = baseline;
        var attempted = new HashSet<DisplayBounds>();
        var initialVideo = GameReflection.ReadVideoSettings();
        for (int attempt = 1; attempt <= 8; attempt++)
        {
            if (DisplayServer.WindowGetMode() is WindowMode.ExclusiveFullscreen or WindowMode.Minimized
                || !geometry.Borderless || geometry.Handle != hwnd || geometry.Monitor != monitor
                || !attempted.Add(request))
                return false;
            // A genuine change while settling should be handled by the next
            // observer pass, rather than fighting the player.
            var video = GameReflection.ReadVideoSettings();
            if (video.Fullscreen == false || (initialVideo.Display.HasValue && video.Display.HasValue
                && video.Display != initialVideo.Display && video.Display != target.Screen))
                return false;
            if (!TrySetNativeBounds(hwnd, request))
                return false;
            await Delay(tree, 0.35);
            if (!TryReadNativeGeometry(target.Screen, out geometry))
                return false;
            CompanionLog.Write($"Native borderless correction {attempt}: expected {monitor}, "
                + $"requested outer {request}, measured client {geometry.Client}, outer {geometry.Outer}, "
                + $"visible {geometry.Visible}, mapped client {geometry.MappedClient}, DPI {geometry.Dpi}");
            if (await StableFullscreen(tree, target))
                return true;
            if (!TryReadNativeGeometry(target.Screen, out geometry) || geometry.Monitor != monitor
                || !monitor.TryNextOuterForClient(baseline, request, geometry.Client, attempted, out request))
                return false;
        }
        return false;
    }

    private static string NativeDiagnostic(Observation state)
        => $"native measured {state.Native.HasValue}, borderless {state.Native?.Borderless == true}, "
            + $"outer {state.Native?.Outer}, visible {state.Native?.Visible}, "
            + $"mapped client {state.Native?.MappedClient}, DPI {state.Native?.Dpi}";

    private static void LogPlacement(Placement target, string reason)
    {
        Observation state = Capture(target);
        CompanionLog.Write($"Game display preference verified ({reason}) on screen {target.Screen + 1}: "
            + $"requested {target.Mode}, expected {state.Expected}, actual {state.Actual}, "
            + $"engine mode {state.ActualMode}, engine size {state.EngineSize}, "
            + NativeDiagnostic(state));
    }

    private static async Task PositionOrdinaryWindow(SceneTree tree, int screen)
    {
        Rect2I usable = DisplayServer.ScreenGetUsableRect(screen);
        Vector2I size = DisplayServer.WindowGetSize();
        Vector2I frame = DisplayServer.WindowGetSizeWithDecorations() - size;
        Vector2I fitted = FitWithin(size, usable.Size - frame);
        if (fitted != size)
        {
            DisplayServer.WindowSetSize(fitted);
            await Delay(tree, 0.10);
        }
        Vector2I clientOffset = DisplayServer.WindowGetPosition() - DisplayServer.WindowGetPositionWithDecorations();
        Vector2I margin = (usable.Size - DisplayServer.WindowGetSizeWithDecorations()) / 2;
        DisplayServer.WindowSetPosition(usable.Position + clientOffset
            + new Vector2I(Math.Max(0, margin.X), Math.Max(0, margin.Y)));
    }

    private static Vector2I FitWithin(Vector2I size, Vector2I available)
    {
        double scale = Math.Min(1.0, Math.Min((double)Math.Max(1, available.X) / Math.Max(1, size.X),
            (double)Math.Max(1, available.Y) / Math.Max(1, size.Y)));
        return new Vector2I(Math.Max(1, (int)(size.X * scale)), Math.Max(1, (int)(size.Y * scale)));
    }

    private static int FindDisplay(string identity, int count, int primary)
    {
        IntPtr previous = SetThreadDpiAwarenessContext(new IntPtr(-4));
        try
        {
            for (int screen = 0; screen < count; screen++)
            {
                if (!TryGetMonitor(screen, primary, out MonitorInfo info))
                    continue;
                var device = new DisplayDevice { Size = (uint)Marshal.SizeOf<DisplayDevice>() };
                EnumDisplayDevices(info.Name!, 0, ref device, 1);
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

    private static bool TryGetMonitor(int screen, int primary, out MonitorInfo info)
    {
        // Win32 places the primary monitor at the desktop origin.
        Vector2I center = DisplayServer.ScreenGetPosition(screen) - DisplayServer.ScreenGetPosition(primary)
            + DisplayServer.ScreenGetSize(screen) / 2;
        var point = new NativePoint { X = center.X, Y = center.Y };
        IntPtr monitor = MonitorFromPoint(point, 0);
        info = new MonitorInfo { Size = (uint)Marshal.SizeOf<MonitorInfo>() };
        return monitor != IntPtr.Zero && GetMonitorInfo(monitor, ref info);
    }

    private static bool TryReadNativeGeometry(int screen, out NativeGeometry geometry)
    {
        geometry = default;
        IntPtr previous = SetThreadDpiAwarenessContext(new IntPtr(-4));
        if (previous == IntPtr.Zero)
            return false;
        try
        {
            int count = DisplayServer.GetScreenCount();
            if (count <= 0 || screen >= count || !TryGetMonitor(screen, PrimaryScreen(count), out MonitorInfo info))
                return false;
            IntPtr hwnd = new(DisplayServer.WindowGetNativeHandle(DisplayServer.HandleType.WindowHandle));
            var window = new WindowInfo { Size = (uint)Marshal.SizeOf<WindowInfo>() };
            if (hwnd == IntPtr.Zero || !GetWindowInfo(hwnd, ref window))
                return false;
            // GetWindowInfo gives a client rectangle already in screen
            // coordinates, avoiding a logical-to-physical round trip through
            // GetClientRect and two ClientToScreen calls on mixed-DPI windows.
            // Keep the old measurement as evidence, and compare the compositor's
            // unvirtualized visible bounds independently.
            DisplayBounds? mapped = null;
            if (GetClientRect(hwnd, out NativeRect rect))
            {
                var topLeft = new NativePoint { X = rect.Left, Y = rect.Top };
                var bottomRight = new NativePoint { X = rect.Right, Y = rect.Bottom };
                if (ClientToScreen(hwnd, ref topLeft) && ClientToScreen(hwnd, ref bottomRight))
                    mapped = new DisplayBounds(topLeft.X, topLeft.Y,
                        bottomRight.X - topLeft.X, bottomRight.Y - topLeft.Y);
            }
            DisplayBounds? visible = DwmGetWindowAttribute(hwnd, ExtendedFrameBounds, out NativeRect dwm,
                Marshal.SizeOf<NativeRect>()) == 0 ? Bounds(dwm) : null;
            bool borderless = window.Style != 0 && (window.Style & CaptionOrResizeFrame) == 0;
            geometry = new NativeGeometry(hwnd, Bounds(info.Bounds), Bounds(window.Outer),
                Bounds(window.Client), mapped, visible, borderless, GetDpiForWindow(hwnd));
            return true;
        }
        finally
        {
            if (previous != IntPtr.Zero)
                SetThreadDpiAwarenessContext(previous);
        }
    }

    private static bool TrySetNativeBounds(IntPtr hwnd, DisplayBounds fitted)
    {
        IntPtr previous = SetThreadDpiAwarenessContext(new IntPtr(-4));
        if (previous == IntPtr.Zero)
            return false;
        try
        {
            var window = new WindowInfo { Size = (uint)Marshal.SizeOf<WindowInfo>() };
            if (hwnd == IntPtr.Zero || !GetWindowInfo(hwnd, ref window) || window.Style == 0
                || (window.Style & CaptionOrResizeFrame) != 0)
                return false;
            // Avoid a pre-resize handler rounding the proposed HWND size back
            // to a logical dimension. WM_WINDOWPOSCHANGED/WM_SIZE still run.
            return SetWindowPos(hwnd, IntPtr.Zero, fitted.X, fitted.Y, fitted.Width, fitted.Height,
                NoZOrder | NoActivate | NoOwnerZOrder | NoSendChanging);
        }
        finally
        {
            if (previous != IntPtr.Zero)
                SetThreadDpiAwarenessContext(previous);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativePoint { public int X, Y; }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct WindowInfo
    {
        public uint Size;
        public NativeRect Outer, Client;
        public uint Style, ExtendedStyle, Status, BorderWidth, BorderHeight;
        public ushort WindowType, CreatorVersion;
    }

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

    [DllImport("user32.dll")]
    private static extern bool GetClientRect(IntPtr window, out NativeRect rect);

    [DllImport("user32.dll")]
    private static extern bool GetWindowInfo(IntPtr window, ref WindowInfo info);

    [DllImport("user32.dll")]
    private static extern bool ClientToScreen(IntPtr window, ref NativePoint point);

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr window);

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out NativeRect value, int size);

    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr window, IntPtr insertAfter, int x, int y, int width, int height, uint flags);
}
