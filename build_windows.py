# -*- coding: utf-8 -*-
"""Build local review artifacts; never install, launch Steam, or upload anything."""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
COMPANION = ROOT / "workshop" / "src" / "STS2ModLauncherCompanion"
MANIFEST = ROOT / "workshop" / "mod_manifest.json"
COMPANION_VERSION = json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
LAUNCHER_VERSION = re.search(
    r'^LAUNCHER_VERSION = "([^"]+)"',
    (ROOT / "sts2_mod_launcher.py").read_text(encoding="utf-8"),
    flags=re.MULTILINE,
).group(1)
RUNTIME_FILES = (
    "STS2ModLauncherCompanion.dll", "mod_manifest.json",
    "STS2ModLauncher.exe", "run.bat", "sts2_mod_launcher.py", "使用说明.txt",
)
SCRIPT_FILES = ("run.bat", "sts2_mod_launcher.py", "README-zh.txt")


def run(*arguments: str) -> None:
    print("\n>", subprocess.list2cmdline(list(arguments)), flush=True)
    subprocess.run(list(arguments), cwd=ROOT, check=True)


def verify_runtime() -> str:
    if sys.platform != "win32" or struct.calcsize("P") != 8 or not (3, 10) <= sys.version_info[:2] < (3, 14):
        raise RuntimeError("Requires 64-bit Windows Python 3.10–3.13.")
    try:
        import tkinter
        import PIL
        import PyInstaller
        # Only initialize Tcl; the build itself does not require a desktop.
        print("Tcl:", tkinter.Tcl().eval("info patchlevel"), "Pillow:", PIL.__version__,
              "PyInstaller:", PyInstaller.__version__)
    except ImportError as exc:
        raise RuntimeError("Install Python Tcl/Tk and run: python -m pip install Pillow pyinstaller") from exc
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise RuntimeError("Install the .NET 9 SDK first.")
    sdks = subprocess.check_output([dotnet, "--list-sdks"], text=True)
    if not any(line.startswith("9.") for line in sdks.splitlines()):
        raise RuntimeError("A .NET 9 SDK is required to build the game companion.")
    return dotnet


def verify_game(game: Path) -> Path:
    if not (game / "SlayTheSpire2.exe").is_file():
        raise RuntimeError(f"Wrong game directory: {game}")
    data = game / "data_sts2_windows_x86_64"
    for name in ("sts2.dll", "GodotSharp.dll", "0Harmony.dll"):
        if not (data / name).is_file():
            raise RuntimeError(f"Game reference not found: {data / name}")
    release = game / "release_info.json"
    if release.is_file():
        print("Game release:", release.read_text(encoding="utf-8-sig").strip())
    else:
        print("WARNING: release_info.json not found. Verify game version manually.")
    return data


def require_pe_x64(path: Path) -> None:
    # Validate the outer native EXE. The managed companion is allowed to be AnyCPU.
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise RuntimeError(f"Not a Windows executable: {path}")
        f.seek(0x3C)
        offset = struct.unpack("<I", f.read(4))[0]
        f.seek(offset)
        if f.read(6) != b"PE\0\0\x64\x86":
            raise RuntimeError(f"Not a Windows x64 executable: {path}")


def bundled_notices() -> str:
    """Collect installed redistribution notices in the six-file distribution."""
    candidates = []
    prefix = Path(sys.base_prefix)
    for name in ("LICENSE.txt", "LICENSE"):
        if (prefix / name).is_file():
            candidates.append(("Python", prefix / name))
            break
    tcl = prefix / "tcl"
    if tcl.is_dir():
        for license_file in sorted(tcl.glob("*/license.terms")):
            candidates.append((license_file.parent.name, license_file))
    for package in ("Pillow", "PyInstaller"):
        dist = metadata.distribution(package)
        for entry in dist.files or []:
            name = entry.name.lower()
            if name.startswith(("license", "copying", "notice")) and ".dist-info/" in entry.as_posix():
                path = Path(dist.locate_file(entry))
                if path.is_file():
                    candidates.append((f"{package} {dist.version}", path))
    names = [name for name, _ in candidates]
    # The Windows CPython installer includes the Tcl and Tk core notices in
    # its own LICENSE.txt even when tcl8.6/license.terms is not installed.
    python_notice = next((path.read_text(encoding="utf-8", errors="replace")
                          for name, path in candidates if name == "Python"), "")
    consolidated_tcl_tk = python_notice.count("Scriptics Corporation") >= 2 and "ActiveState" in python_notice
    for expected in ("Python", "tcl", "tk", "Pillow"):
        present = any(name.lower().startswith(expected.lower()) for name in names)
        if expected in ("tcl", "tk") and consolidated_tcl_tk:
            present = True
        if not present:
            raise RuntimeError(f"{expected} redistribution notice not found; resolve before building a release.")
    sections = ["", "", "Bundled third-party components / 随包运行库的许可声明"]
    seen = set()
    for name, path in candidates:
        text = path.read_text(encoding="utf-8", errors="replace")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        sections.extend(["", f"--- {name} / {path.name} ---", text])
    return "\n".join(sections) + "\n"


def make_zip(destination: Path, directory: Path, names: tuple[str, ...]) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for filename in names:
            archive.write(directory / filename, arcname=filename)
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip() is not None or sorted(archive.namelist()) != sorted(names):
            raise RuntimeError(f"Distribution archive validation failed: {destination}")


def package(stage: Path, executable: Path, dll: Path, notices: str) -> tuple[Path, Path, Path]:
    content = stage / f"workshop-v{COMPANION_VERSION}" / "content"
    content.mkdir(parents=True)
    shutil.copy2(executable, content / "STS2ModLauncher.exe")
    shutil.copy2(dll, content / "STS2ModLauncherCompanion.dll")
    shutil.copy2(MANIFEST, content / "mod_manifest.json")
    for name in ("run.bat", "sts2_mod_launcher.py"):
        shutil.copy2(ROOT / name, content / name)
    readme = (ROOT / "README-zh.txt").read_text(encoding="utf-8-sig")
    (content / "使用说明.txt").write_text(readme + notices, encoding="utf-8-sig")
    windows_zip = stage / f"STS2ModLauncher-v{LAUNCHER_VERSION}-Windows-x64.zip"
    script_zip = stage / f"STS2ModLauncher-v{LAUNCHER_VERSION}.zip"
    make_zip(windows_zip, content, RUNTIME_FILES)
    make_zip(script_zip, ROOT, SCRIPT_FILES)
    return content.parent, windows_zip, script_zip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, help="Slay the Spire 2 installation directory")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    dotnet = verify_runtime()
    if args.game_dir:
        game = args.game_dir.resolve()
    else:
        from sts2_mod_launcher import detect_game_dir
        game = Path(detect_game_dir()).resolve()
    data = verify_game(game)
    output = args.output_dir.resolve()
    names = [f"workshop-v{COMPANION_VERSION}",
             f"STS2ModLauncher-v{LAUNCHER_VERSION}-Windows-x64.zip",
             f"STS2ModLauncher-v{LAUNCHER_VERSION}.zip",
             f"SHA256-v{LAUNCHER_VERSION}.txt"]
    if any((output / name).exists() for name in names):
        raise RuntimeError("Review artifacts for this version already exist. Use a new --output-dir to keep them.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sts2-build-", dir=output) as scratch:
        temp = Path(scratch)
        run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
        run(dotnet, "run", "--project", str(ROOT / "tests" / "DisplayBoundsChecks"), "-c", "Release")
        run(dotnet, "build", str(COMPANION / "STS2ModLauncherCompanion.csproj"),
            "-c", "Release", f"-p:GameDataDir={data}", "-o", str(temp / "companion"))
        (temp / "spec").mkdir()
        run(sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
            "--onefile", "--windowed", "--noupx", "--exclude-module", "numpy",
            "--name", "STS2ModLauncher",
            "--distpath", str(temp / "exe"), "--workpath", str(temp / "pyinstaller"),
            "--specpath", str(temp / "spec"), str(ROOT / "sts2_mod_launcher.py"))
        executable = temp / "exe" / "STS2ModLauncher.exe"
        dll = temp / "companion" / "STS2ModLauncherCompanion.dll"
        require_pe_x64(executable)
        if dll.read_bytes()[:2] != b"MZ":
            raise RuntimeError("Companion build did not produce a Windows PE DLL.")
        stage = temp / "review"
        stage.mkdir()
        artifacts = package(stage, executable, dll, bundled_notices())
        checksums = []
        for path in sorted(p for p in stage.rglob("*") if p.is_file()):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            checksums.append(f"{digest}  {path.relative_to(stage).as_posix()}")
        checksum_file = stage / names[3]
        checksum_file.write_text("\n".join(checksums) + "\n", encoding="utf-8")
        for path in (*artifacts, checksum_file):
            # Never silently overwrite an older user-reviewed artifact.
            if (output / path.name).exists():
                raise RuntimeError(f"Output already exists: {output / path.name}")
            path.rename(output / path.name)
    print("\nBuild complete. Review files in:", output)
    print("No game files or save files were installed or modified; nothing was published.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"\nBuild failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
