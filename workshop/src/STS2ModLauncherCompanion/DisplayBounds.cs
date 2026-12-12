using System;
using System.Collections.Generic;

namespace Sts2ModLauncherCompanion;

// Fullscreen needs the complete monitor rectangle. Containment is appropriate
// for an ordinary window, whose size the player may have chosen deliberately.
internal readonly record struct DisplayBounds(int X, int Y, int Width, int Height)
{
    public bool Accepts(DisplayBounds actual, bool fullscreen)
    {
        if (Width <= 0 || Height <= 0 || actual.Width <= 0 || actual.Height <= 0)
            return false;
        if (fullscreen)
            return this == actual;
        return actual.X >= X && actual.Y >= Y
            && (long)actual.X + actual.Width <= (long)X + Width
            && (long)actual.Y + actual.Height <= (long)Y + Height;
    }

    // Physical client coverage is authoritative on Windows. A borderless
    // window can be reported as Windowed by Godot during DPI changes or by a
    // window-embedding mod. A decorated window is never accepted as fullscreen.
    public bool AcceptsFullscreen(DisplayBounds actual, bool nativeMeasured,
        bool borderless, bool engineFullscreen, bool engineScreenMatches,
        bool engineSizeMatches, bool exclusiveRequested, bool exclusiveActual,
        DisplayBounds? visible = null)
    {
        if (!Accepts(actual, true) || (exclusiveRequested && !exclusiveActual))
            return false;
        return nativeMeasured
            ? exclusiveActual || (borderless && (!visible.HasValue || visible.Value == this))
            : engineFullscreen && engineScreenMatches && engineSizeMatches;
    }

    public bool IsNear(DisplayBounds other, int pixels)
        => Width > 0 && Height > 0 && other.Width > 0 && other.Height > 0 && pixels >= 0
            && Math.Abs((long)X - other.X) <= pixels
            && Math.Abs((long)Y - other.Y) <= pixels
            && Math.Abs((long)Width - other.Width) <= pixels
            && Math.Abs((long)Height - other.Height) <= pixels;

    // On a mixed-DPI desktop the physical client rectangle produced by a
    // requested HWND size can be rounded differently on each monitor. Feed
    // that measured error back into the last *requested* rectangle, not the
    // returned outer rectangle. Try intermediate values if rounding oscillates.
    // This is a small, bounded correction, never a replacement for relocating
    // a window which is still on the wrong monitor.
    public bool TryNextOuterForClient(DisplayBounds baseline, DisplayBounds requested,
        DisplayBounds measured, ISet<DisplayBounds> attempted, out DisplayBounds next)
    {
        const int limit = 12;
        next = default;
        if (this == measured || !IsNear(measured, limit) || !baseline.IsNear(requested, limit))
            return false;
        long dx = (long)X - measured.X, dy = (long)Y - measured.Y;
        long dw = (long)Width - measured.Width, dh = (long)Height - measured.Height;
        foreach (long x in Steps(dx))
        foreach (long y in Steps(dy))
        foreach (long w in Steps(dw))
        foreach (long h in Steps(dh))
        {
            long nx = requested.X + x, ny = requested.Y + y;
            long nw = requested.Width + w, nh = requested.Height + h;
            if (nx < int.MinValue || nx > int.MaxValue || ny < int.MinValue || ny > int.MaxValue
                || nw <= 0 || nw > int.MaxValue || nh <= 0 || nh > int.MaxValue)
                continue;
            var candidate = new DisplayBounds((int)nx, (int)ny, (int)nw, (int)nh);
            if (candidate != requested && baseline.IsNear(candidate, limit) && !attempted.Contains(candidate))
            {
                next = candidate;
                return true;
            }
        }
        return false;
    }

    private static long[] Steps(long delta)
    {
        if (delta == 0)
            return new long[] { 0 };
        long sign = Math.Sign(delta);
        return new long[] { delta, delta / 2, sign, delta + sign, 0, -sign };
    }

    // SetWindowPos takes the outer HWND rectangle. Preserve any native
    // invisible frame offsets while making the client cover the target.
    public bool TryOuterForClient(DisplayBounds currentOuter, DisplayBounds currentClient,
        out DisplayBounds outer)
    {
        outer = default;
        if (Width <= 0 || Height <= 0 || currentOuter.Width <= 0 || currentOuter.Height <= 0
            || currentClient.Width <= 0 || currentClient.Height <= 0)
            return false;
        long x = (long)X - (currentClient.X - (long)currentOuter.X);
        long y = (long)Y - (currentClient.Y - (long)currentOuter.Y);
        long width = (long)Width + currentOuter.Width - currentClient.Width;
        long height = (long)Height + currentOuter.Height - currentClient.Height;
        if (x < int.MinValue || x > int.MaxValue || y < int.MinValue || y > int.MaxValue
            || width <= 0 || width > int.MaxValue || height <= 0 || height > int.MaxValue)
            return false;
        outer = new DisplayBounds((int)x, (int)y, (int)width, (int)height);
        return true;
    }
}
