using Sts2ModLauncherCompanion;

int passed = 0;
void Check(string name, bool actual, bool expected)
{
    if (actual != expected)
        throw new Exception($"{name}: expected {expected}, got {actual}");
    Console.WriteLine("PASS " + name);
    passed++;
}

var primary = new DisplayBounds(0, 0, 2560, 1440);
var left = new DisplayBounds(-1920, 120, 1920, 1080);
Check("Exact fullscreen", primary.Accepts(primary, true), true);
Check("Screenshot regression: gap along right edge", primary.Accepts(new(0, 0, 2510, 1440), true), false);
Check("Smaller centered fullscreen", primary.Accepts(new(50, 50, 2460, 1340), true), false);
Check("Cross-monitor overlap", primary.Accepts(new(-120, 0, 2560, 1440), true), false);
Check("Oversized fullscreen", primary.Accepts(new(0, 0, 2570, 1440), true), false);
Check("Secondary screen at negative origin", left.Accepts(left, true), true);
Check("Different-resolution screen", left.Accepts(primary, true), false);
Check("Normal window inside secondary screen", left.Accepts(new(-1820, 220, 1720, 880), false), true);
Check("Normal window spanning secondary screen edge", left.Accepts(new(-1930, 220, 1720, 880), false), false);
Check("Zero-sized actual window", primary.Accepts(new(0, 0, 0, 0), false), false);
Check("Invalid monitor", new DisplayBounds(0, 0, 0, 0).Accepts(primary, true), false);
Check("Window below primary", new DisplayBounds(0, 1440, 1920, 1080).Accepts(new(0, 1440, 1920, 1080), true), true);
Check("Containment calculations avoid overflow",
    new DisplayBounds(int.MaxValue - 20, 0, 20, 100).Accepts(new(int.MaxValue - 5, 0, 20, 90), false), false);
Check("Native borderless with logical Windowed mode",
    primary.AcceptsFullscreen(primary, true, true, false, true, false, false, false), true);
Check("Native decorated window cannot be reported as fullscreen",
    primary.AcceptsFullscreen(primary, true, false, false, true, true, false, false), false);
Check("Native 2px gap remains a failure",
    primary.AcceptsFullscreen(new(0,0,2558,1440), true, true, false, true, false, false, false), false);
Check("Native fullscreen must use correct screen",
    primary.AcceptsFullscreen(left, true, true, true, false, true, false, false), false);
Check("Exclusive fullscreen is not downgraded by native correction",
    primary.AcceptsFullscreen(primary, true, true, false, true, true, true, false), false);
Check("Strict engine fallback without native observation",
    primary.AcceptsFullscreen(primary, false, false, true, true, false, false, false), false);
Check("Native outer/client correction handles invisible two-pixel frame",
    primary.TryOuterForClient(new(0,0,2560,1440),new(0,0,2558,1440),out var outer)
        && outer == new DisplayBounds(0,0,2562,1440), true);
Check("Native outer/client correction with negative screen origin",
    left.TryOuterForClient(new(0,0,2560,1440),new(2,0,2558,1440),out var leftOuter)
        && leftOuter == new DisplayBounds(-1922,120,1922,1080), true);
Check("Native client and DWM visible bounds must both cover the screen",
    primary.AcceptsFullscreen(primary, true, true, false, true, false, false, false, primary), true);
Check("A real gap visible in the compositor still fails",
    primary.AcceptsFullscreen(primary, true, true, false, true, false, false, false,
        new(0,0,2558,1440)), false);
Check("DWM cannot conceal a real client gap",
    primary.AcceptsFullscreen(new(0,0,2558,1440), true, true, false, true, false, false, false, primary), false);

var mixedDpi = new DisplayBounds(-2560, 0, 2560, 1440);
var attempted = new HashSet<DisplayBounds> { mixedDpi };
Check("Mixed DPI: use last requested rather than repeated actual outer",
    mixedDpi.TryNextOuterForClient(mixedDpi, mixedDpi, new(-2560,0,2558,1440),
        attempted, out var compensated)
        && compensated == new DisplayBounds(-2560,0,2562,1440), true);
attempted.Add(compensated);
Check("Mixed DPI: when the 2px compensation overshoots, probe 1px instead",
    mixedDpi.TryNextOuterForClient(mixedDpi, compensated, new(-2560,0,2562,1440),
        attempted, out var midpoint)
        && midpoint == new DisplayBounds(-2560,0,2561,1440), true);
attempted.Add(midpoint);
Check("No additional correction when the measured client is exact",
    mixedDpi.TryNextOuterForClient(mixedDpi, midpoint, mixedDpi, attempted, out _), false);
Check("Do not use rounding feedback to move a window from a different screen",
    mixedDpi.TryNextOuterForClient(mixedDpi, midpoint, primary, attempted, out _), false);
Check("Do not compensate a gross client size error",
    mixedDpi.TryNextOuterForClient(mixedDpi, midpoint, new(-2560,0,2131,1200), attempted, out _), false);
Check("Feedback remains bounded to the initial request",
    mixedDpi.TryNextOuterForClient(mixedDpi, new(-2560,0,2573,1440),
        new(-2560,0,2558,1440), attempted, out _), false);
Check("Skip previously attempted sizes",
    mixedDpi.TryNextOuterForClient(mixedDpi, midpoint, new(-2560,0,2558,1440),
        attempted, out var alternative) && !attempted.Contains(alternative), true);
Check("Feedback adjusts both axes and the negative origin",
    mixedDpi.TryNextOuterForClient(mixedDpi,mixedDpi,new(-2559,1,2558,1439),
        attempted,out var allAxes) && allAxes == new DisplayBounds(-2561,-1,2562,1441), true);
var exhausted = new HashSet<DisplayBounds>();
for (int offset = -12; offset <= 12; offset++)
    exhausted.Add(mixedDpi with { Width = mixedDpi.Width + offset });
Check("Exhausted bounded search terminates instead of looping",
    mixedDpi.TryNextOuterForClient(mixedDpi, mixedDpi, new(-2560,0,2558,1440), exhausted, out _), false);
Console.WriteLine($"{passed} geometry checks passed.");
int geometry = passed;
Check("Game Chinese language", LanguageCodes.Resolve("auto", "zhs", "english", "en-US") == "zh-CN", true);
Check("Game English language", LanguageCodes.Resolve("auto", "eng", "schinese", "zh-CN") == "en", true);
Check("Manual English wins", LanguageCodes.Resolve("en", "zhs", "schinese", "zh-CN") == "en", true);
Check("Manual Chinese wins", LanguageCodes.Resolve("zh-CN", "eng", "english", "en-US") == "zh-CN", true);
Check("Steam fallback", LanguageCodes.Resolve("auto", null, "schinese", "en-US") == "zh-CN", true);
Check("System fallback", LanguageCodes.Resolve("auto", null, null, "zh_TW") == "zh-CN", true);
Check("Other locales fallback to English", LanguageCodes.Resolve("auto", "jpn", "schinese", "zh-CN") == "en", true);
Check("Invalid preference and missing locale", LanguageCodes.Resolve("corrupt", null, null, null) == "en", true);
Check("Unknown game code falls back to Steam", LanguageCodes.Resolve("auto", "unknown", "schinese", "en-US") == "zh-CN", true);
Console.WriteLine($"{passed - geometry} language checks passed.");
