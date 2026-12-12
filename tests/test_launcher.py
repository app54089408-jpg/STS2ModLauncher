"""Regression tests. No real Steam calls or personal save files are used.

On non-Windows hosts only the DLL binding objects are mocked during import.
The program's scanning, parsing, image conversion, storage, and controller
logic run against isolated fixtures.
"""
import base64
import ctypes
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_windows as builder
if sys.platform == "win32":
    import sts2_mod_launcher as launcher
else:
    spec = importlib.util.spec_from_file_location("sts2_launcher_under_test",
                                                 ROOT / "sts2_mod_launcher.py")
    launcher = importlib.util.module_from_spec(spec)
    with patch.object(ctypes, "WinDLL", return_value=Mock(), create=True), \
            patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True):
        spec.loader.exec_module(launcher)


def png_bytes(width=64, height=48):
    if launcher.Image:
        buf = io.BytesIO()
        launcher.Image.new("RGB", (width, height), "#60869a").save(buf, "PNG")
        return buf.getvalue()
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8p8AAAAASUVORK5CYII="
    )


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.steamapps = self.root / "steamapps"
        self.game = self.steamapps / "common" / "Slay the Spire 2"
        self.local = self.game / "mods"
        self.workshop = self.steamapps / "workshop" / "content" / launcher.WORKSHOP_APP_ID
        self.store = self.root / "launcher"
        self.store.mkdir()
        for name, value in (
            ("CONFIG_PATH", str(self.store / "launcher_config.json")),
            ("BACKUP_DIR", str(self.store / "backups")),
        ):
            p = patch.object(launcher, name, value)
            p.start()
            self.addCleanup(p.stop)

    def make_mod(self, directory, mod_id, **fields):
        directory.mkdir(parents=True, exist_ok=True)
        manifest = directory / "mod_manifest.json"
        manifest.write_text(json.dumps({"id": mod_id, "name": mod_id,
                                        "version": "1.0", **fields}), encoding="utf-8")
        return manifest

    def mods(self):
        return launcher.scan_mods(str(self.game), str(self.steamapps))

    def test_scan_local_and_nested_workshop(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        item = self.workshop / "12345"
        manifest = self.make_mod(item / "Content" / "build", "Example", dependencies=[
            "BaseLib", {"id": "Missing"}, {"id": "Optional", "optional": True}
        ], description="示例说明")
        mods = self.mods()
        self.assertEqual(len(mods), 2)
        mod = next(m for m in mods if m["id"] == "Example")
        self.assertEqual(mod["workshop_id"], 12345)
        self.assertEqual(Path(mod["cover_root"]), item)
        self.assertEqual(Path(mod["manifest"]), manifest)
        self.assertEqual(mod["deps"], ["BaseLib", "Missing"])
        self.assertEqual(mod["description"], "示例说明")

    def test_local_cover_manifest_priority_and_fallback(self):
        item = self.workshop / "12345"
        folder = item / "Content" / "build"
        self.make_mod(folder, "Example", cover="images/custom.png")
        images = folder / "images"
        images.mkdir()
        explicit = images / "custom.png"
        explicit.write_bytes(png_bytes())
        fallback = item / "preview.png"
        fallback.write_bytes(png_bytes(80, 50))
        mod = self.mods()[0]
        self.assertEqual(launcher.local_cover_paths(mod)[0], str(explicit))
        with patch.object(launcher, "SteamWorkshop") as api:
            result = launcher.load_mod_cover(str(self.game), mod)
            self.assertEqual(result[1], "Mod 自带封面")
            explicit.write_bytes(b"corrupt")
            result = launcher.load_mod_cover(str(self.game), mod)
            self.assertEqual(result[1], "Mod 自带封面")
            api.assert_not_called()

    def test_cover_cannot_escape_mod_directory(self):
        folder = self.local / "Sample"
        self.make_mod(folder, "Sample", preview="../../outside.png")
        (self.game / "outside.png").write_bytes(png_bytes())
        sibling = self.local / "other"
        sibling.mkdir()
        (sibling / "cover.png").write_bytes(png_bytes())
        if sys.platform != "win32":
            (folder / "icon.png").symlink_to(sibling / "cover.png")
        mod = self.mods()[0]
        self.assertEqual(launcher.local_cover_paths(mod), [])
        self.assertIsNone(launcher.load_mod_cover(str(self.game), mod))

    @unittest.skipIf(launcher.Image is None, "Pillow is optional for script-only use")
    def test_image_formats_and_normalization(self):
        for fmt in ("PNG", "JPEG", "WEBP", "GIF", "BMP"):
            with self.subTest(format=fmt):
                buf = io.BytesIO()
                launcher.Image.new("RGB", (1024, 768), "navy").save(buf, fmt)
                result = launcher.decode_cover(buf.getvalue())
                self.assertTrue(result.startswith(b"\x89PNG\r\n\x1a\n"))
                with launcher.Image.open(io.BytesIO(result)) as cover:
                    self.assertLessEqual(cover.width, 900)
                    self.assertLessEqual(cover.height, 600)
        self.assertIsNone(launcher.decode_cover(b"not an image"))

    def test_image_limits_without_pillow(self):
        data = png_bytes()
        with patch.object(launcher, "Image", None):
            self.assertEqual(launcher.decode_cover(data), data)
            self.assertIsNone(launcher.decode_cover(b"\x89PNG\r\n\x1a\n" + b"\0" * 8 +
                                                     struct.pack(">II", 60000, 60000)))
            self.assertIsNone(launcher.decode_cover(b"\xff\xd8\xff"))
            with patch.object(launcher, "MAX_COVER_BYTES", 10):
                self.assertIsNone(launcher.decode_cover(data))

    def test_steam_url_policy(self):
        self.assertTrue(launcher.steam_preview_url_allowed("https://images.steamusercontent.com/ugc/123/file"))
        self.assertTrue(launcher.steam_preview_url_allowed("https://cdn.steamstatic.com/file.png"))
        self.assertTrue(launcher.steam_preview_url_allowed("https://steamuserimages-a.akamaihd.net/file.png"))
        for url in (
            "http://images.steamusercontent.com/a", "https://steamusercontent.com.example.org/a",
            "https://localhost/file", "file:///tmp/image", "https://user:pass@steamstatic.com/file",
            "https://steamstatic.com:8080/file", "https://steamstatic.com:port/file",
        ):
            with self.subTest(url=url):
                self.assertFalse(launcher.steam_preview_url_allowed(url))
        with self.assertRaises(ValueError):
            launcher.SteamPreviewRedirect().redirect_request(
                None, None, 302, "", {}, "https://example.org/steal")

    def test_preview_cache_and_offline(self):
        manifest = self.make_mod(self.workshop / "12345" / "Content", "Example")
        mod = self.mods()[0]
        image = launcher.decode_cover(png_bytes())
        url = "https://images.steamusercontent.com/ugc/123/file"
        with patch.object(launcher, "SteamWorkshop") as api, \
                patch.object(launcher, "download_preview", return_value=image) as download:
            api.return_value.__enter__.return_value.preview_url.return_value = url
            self.assertEqual(launcher.load_mod_cover(str(self.game), mod)[1], "Steam 工坊封面")
            download.assert_called_once_with(url)
            api.return_value.__enter__.side_effect = RuntimeError("offline")
            self.assertEqual(launcher.load_mod_cover(str(self.game), mod)[1], "工坊封面（缓存）")
            self.assertEqual(api.call_count, 1)
            cache = self.store / "preview_cache" / "12345.image"
            old = time.time() - 60 * 86400
            os.utime(cache, (old, old))
            self.assertEqual(launcher.load_mod_cover(str(self.game), mod)[1], "工坊封面（缓存）")
            cache.unlink()
            self.assertIsNone(launcher.load_mod_cover(str(self.game), mod))
            self.assertIsNotNone(manifest)

    def test_steam_item_verification_uses_consumer_app_id(self):
        client = launcher.SteamWorkshop(str(self.game))
        client.ugc = 13
        client._call_results = Mock(return_value={31: struct.pack("<QiI", 22, 1, 2)})
        released = Mock(return_value=True)
        def details(_ugc, _query, index, buf):
            consumer = int(launcher.WORKSHOP_APP_ID) if index == 0 else 999
            struct.pack_into("<QiiII", buf, 0, (12345, 54321)[index], 1, 0, 0, consumer)
            return True
        def preview(_ugc, _query, _index, buf, _length):
            buf.value = b"https://images.steamusercontent.com/ugc/123/file"
            return True
        exports = {
            "ISteamUGC_CreateQueryUGCDetailsRequest": Mock(return_value=22),
            "ISteamUGC_SendQueryUGCRequest": Mock(return_value=31),
            "ISteamUGC_GetQueryUGCResult": details,
            "ISteamUGC_ReleaseQueryUGCRequest": released,
            "ISteamUGC_GetQueryUGCPreviewURL": preview,
        }
        client._bind = lambda name, *_: exports[name]
        self.assertEqual(client._query_verified_items([12345, 54321], include_previews=True),
                         {12345: "https://images.steamusercontent.com/ugc/123/file"})
        self.assertEqual(client._verify_items([12345, 54321]), {12345})
        released.assert_called_with(13, 22)
        self.assertEqual(released.call_count, 2)
        client._call_results.return_value = {}
        with self.assertRaises(RuntimeError):
            client._verify_items([12345])
        self.assertEqual(released.call_count, 3)

    def test_share_code_preserves_order_and_missing_workshop_ids(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        self.make_mod(self.workshop / "12345" / "Content", "Example")
        mods = self.mods()
        order = ["Example||steam_workshop", "BaseLib||mods_directory"]
        meta = launcher.preset_workshop_items(mods, order)
        code = launcher.encode_preset("联机预设", order, meta)
        self.assertEqual(launcher.decode_preset(code), ("联机预设", order, meta))
        matching, missing = launcher.match_shared_order(order, [m for m in mods if m["id"] == "BaseLib"])
        self.assertEqual(matching, [order[1]])
        self.assertEqual(missing, [order[0]])
        self.assertEqual(meta[missing[0]]["item"], "12345")
        old_code = launcher.encode_preset("旧预设", order)
        self.assertEqual(launcher.decode_preset(old_code), ("旧预设", order, {}))
        with self.assertRaises(ValueError):
            launcher.decode_preset("invalid")

    def test_dependency_and_group_regression(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        self.make_mod(self.local / "Skin", "ExampleSkin")
        self.make_mod(self.local / "Multiplayer", "MultiplayerExample",
                      dependencies=["BaseLib", "Missing"])
        mods = self.mods()
        config = launcher.default_config(mods, {"BaseLib"})
        self.assertIn("ExampleSkin", config["groups"]["皮肤外观"])
        self.assertIn("MultiplayerExample", config["groups"]["影响联机（需同步）"])
        self.assertIn("BaseLib", config["groups"]["本地工具与内容"])
        warnings = launcher.dependency_warnings(mods, {"MultiplayerExample"})
        self.assertEqual(len(warnings), 2)
        self.assertTrue(any("未安装" in w for w in warnings))
        self.assertTrue(any("未启用" in w for w in warnings))
        self.assertEqual(len(launcher.dependency_warnings(mods, {"MultiplayerExample", "BaseLib"})), 1)

    def test_save_backup_and_order(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        self.make_mod(self.workshop / "12345", "Example", dependencies=["BaseLib"])
        settings = self.root / "settings.save"
        original = {"fullscreen": True, "target_display": 1, "audio_volume": 0.42,
                    "mod_settings": {"unknown_option": True, "mod_list": []}}
        settings.write_text(json.dumps(original), encoding="utf-8")
        order = ["BaseLib||mods_directory", "Example||steam_workshop"]
        backup, count, total = launcher.apply_settings(str(settings), self.mods(), {"Example", "BaseLib"}, order=order)
        self.assertEqual((count, total), (2, 2))
        self.assertEqual(json.loads(Path(backup).read_text()), original)
        after = json.loads(settings.read_text())
        self.assertEqual([e["id"] for e in after["mod_settings"]["mod_list"]], ["BaseLib", "Example"])
        for key in ("fullscreen", "target_display", "audio_volume"):
            self.assertEqual(after[key], original[key])
        self.assertTrue(after["mod_settings"]["unknown_option"])
        self.assertTrue(after["mod_settings"]["mods_enabled"])
        backup2, count, total = launcher.apply_settings(str(settings), self.mods(), set(), vanilla=True, order=order)
        self.assertNotEqual(backup, backup2)
        self.assertEqual((count, total), (0, 2))
        self.assertFalse(launcher.read_json(str(settings))["mod_settings"]["mods_enabled"])

    def test_existing_config_preserved(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        mods = self.mods()
        key = launcher.mod_key(mods[0])
        config = launcher.default_config(mods, {"BaseLib"})
        config["notes"] = {key: "测试备注"}
        config["aliases"] = {key: "本地别名"}
        config["auto_update_notices"] = False
        launcher.save_config(config)
        loaded = launcher.load_config(mods, {"BaseLib"})
        self.assertEqual(loaded["notes"], config["notes"])
        self.assertEqual(loaded["aliases"], config["aliases"])
        self.assertEqual(loaded["order"], config["order"])
        self.assertFalse(loaded["auto_update_notices"])
        self.assertEqual(launcher.translated_name(mods[0], loaded), "本地别名")

    def test_duplicate_sources_preserve_exact_enabled_and_legacy_config(self):
        self.make_mod(self.local / "BaseLib", "BaseLib", version="2.0")
        self.make_mod(self.workshop / "12345", "BaseLib", version="1.0")
        mods = self.mods()
        local, workshop = "BaseLib||mods_directory", "BaseLib||steam_workshop"
        settings = self.root / "settings.save"
        original = {"mod_settings": {"mod_list": [
            {"id":"BaseLib","source":"steam_workshop","is_enabled":False},
            {"id":"BaseLib","source":"mods_directory","is_enabled":True},
        ]}}
        settings.write_text(json.dumps(original), encoding="utf-8")
        current = launcher.enabled_keys_from_settings(str(settings))
        self.assertEqual(current, {local})
        config = launcher.default_config(mods, {"BaseLib"})
        config.pop("last_selected_keys", None)
        launcher.save_config(config)
        loaded = launcher.load_config(mods, current, str(settings))
        self.assertEqual(loaded["last_selected_keys"], [local])
        backup, count, total = launcher.apply_settings(str(settings), mods, {workshop}, order=[local,workshop])
        self.assertEqual((count,total),(1,2))
        entries = launcher.read_json(str(settings))["mod_settings"]["mod_list"]
        self.assertEqual([(e["source"],e["is_enabled"]) for e in entries],
                         [("mods_directory",False),("steam_workshop",True)])
        self.assertEqual(json.loads(Path(backup).read_text()), original)
        self.assertEqual(launcher.resolve_enabled_keys(mods,{"BaseLib"},{workshop}),{workshop})
        self.assertEqual(launcher.resolve_enabled_keys(mods,[local,workshop]),{local})
        self.assertEqual(launcher.resolve_enabled_keys(mods,{local,workshop},{workshop}),{workshop})

    def test_duplicate_source_dependency_only_checks_enabled_copy(self):
        self.make_mod(self.local / "BaseLib", "BaseLib")
        self.make_mod(self.workshop / "12345", "BaseLib", dependencies=["Missing"])
        mods = self.mods()
        self.assertEqual(launcher.dependency_warnings(mods,{"BaseLib||mods_directory"}),[])
        self.assertEqual(len(launcher.dependency_warnings(mods,{"BaseLib||steam_workshop"})),1)

    def test_local_launch_change_log(self):
        manifest = self.make_mod(self.local / "BaseLib", "BaseLib")
        before = launcher.mod_snapshot(self.mods())
        self.make_mod(manifest.parent, "BaseLib", version="2.0")
        after = launcher.mod_snapshot(self.mods())
        self.assertEqual(launcher.snapshot_changes(before, after), ["更新　BaseLib（1.0 → 2.0）"])
        self.assertEqual(launcher.snapshot_changes(after, after), [])

    def test_update_notice_acknowledgement_and_next_version(self):
        self.make_mod(self.workshop / "12345", "Example")
        mods = self.mods()
        current = launcher.mod_snapshot(mods)
        pending = {12345: launcher.ITEM_NEEDS_UPDATE}
        cache = {12345: ("100", "200")}
        notices = launcher.update_notices(mods, current, current, pending, cache, {})
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["item"], 12345)
        self.assertEqual(notices[0]["token"], "200")
        self.assertEqual(launcher.update_notices(mods, current, current, pending, cache,
                                                 {"12345": "200"}), [])
        self.assertEqual(len(launcher.update_notices(mods, current, current, pending,
                            {12345: ("100", "201")}, {"12345": "200"})), 1)
        self.assertEqual(len(launcher.update_notices(mods, current, current, {}, cache, {})), 1)

    def test_group_filter_selection_survives_refresh(self):
        app = launcher.LauncherApp.__new__(launcher.LauncherApp)
        app.config = {"groups": {"皮肤外观": [], "本地工具与内容": []}}
        app.current_group = "本地工具与内容"
        app.group_list = Mock()
        app._refresh_groups()
        app.group_list.selection_set.assert_called_once_with(2)
        app.group_list.reset_mock()
        app.config["groups"].pop("本地工具与内容")
        app._refresh_groups()
        app.group_list.selection_set.assert_called_once_with(0)
        self.assertIsNone(app.current_group)

    def test_checkbox_focus_matches_row_selection(self):
        app = launcher.LauncherApp.__new__(launcher.LauncherApp)
        app.tree = Mock()
        app.tree.identify_column.return_value = "#1"
        app.tree.identify_row.return_value = "row2"
        app.tree.selection.return_value = ("row1",)
        app.item_by_iid = {"row2": {"id": "BaseLib", "source": "mods_directory"}}
        app._toggle = Mock()
        event = Mock(x=20, y=70)
        self.assertEqual(app._on_tree_click(event), "break")
        app.tree.selection_set.assert_called_once_with("row2")
        app.tree.focus.assert_called_once_with("row2")
        app._toggle.assert_called_once_with("BaseLib||mods_directory")

    def test_distribution_package_file_lists(self):
        import zipfile
        # Dummy fixture data, never exposed or distributed as a real binary.
        exe, dll = self.root / "fixture.exe", self.root / "fixture.dll"
        exe.write_bytes(b"fixture")
        dll.write_bytes(b"fixture")
        stage = self.root / "stage"
        workshop, windows_zip, script_zip = builder.package(stage, exe, dll, "")
        self.assertEqual(sorted(p.name for p in (workshop / "content").iterdir()),
                         sorted(builder.RUNTIME_FILES))
        for path, names in ((windows_zip, builder.RUNTIME_FILES), (script_zip, builder.SCRIPT_FILES)):
            with zipfile.ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(sorted(archive.namelist()), sorted(names))


class FakeRoot:
    def __init__(self):
        self.jobs = {}
        self.counter = 0

    def after(self, _delay, function):
        self.counter += 1
        self.jobs[self.counter] = function
        return self.counter

    def after_cancel(self, key):
        self.jobs.pop(key, None)

    def run_next(self):
        key = next(iter(self.jobs))
        self.jobs.pop(key)()

    def winfo_exists(self):
        return True


class CoverControllerTest(unittest.TestCase):
    def test_selection_debounce_and_stale_results(self):
        app = launcher.LauncherApp.__new__(launcher.LauncherApp)
        app.root = FakeRoot()
        app.game_dir = ""
        app.starting = False
        app._cover_key = None
        app._cover_generation = 0
        app._cover_after = None
        app._pending_cover = None
        app._cover_active = False
        app._cover_cache = {}
        app._show_cover = Mock()
        tasks = []
        app._background = lambda fn, done, **kwargs: tasks.append((fn, done))
        mods = [{"id": i, "source": "mods_directory"} for i in ("A", "B", "C")]
        app._request_cover(mods[0])
        app.root.run_next()
        self.assertEqual(len(tasks), 1)
        app._request_cover(mods[1])
        app._request_cover(mods[2])
        app._show_cover.reset_mock()
        tasks[0][1]((b"A", "local"), None)
        app._show_cover.assert_not_called()
        app.root.run_next()
        self.assertEqual(len(tasks), 2)
        tasks[1][1]((b"C", "local"), None)
        app._show_cover.assert_called_once_with((b"C", "local"))
        app._request_cover(None)
        app._request_cover(mods[2])
        self.assertEqual(len(tasks), 2)
        app._show_cover.assert_called_with((b"C", "local"))

    def test_cover_while_launching_is_not_lost(self):
        app = launcher.LauncherApp.__new__(launcher.LauncherApp)
        app.root = FakeRoot()
        app.game_dir = ""
        app.starting = True
        app._cover_key = None
        app._cover_generation = 0
        app._cover_after = None
        app._pending_cover = None
        app._cover_active = False
        app._cover_cache = {}
        app._show_cover = Mock()
        app._background = Mock()
        app._request_cover({"id": "A", "source": "mods_directory"})
        app.root.run_next()
        app._background.assert_not_called()
        self.assertIsNotNone(app._pending_cover)
        app.starting = False
        app.root.run_next()
        app._background.assert_called_once()


if __name__ == "__main__":
    unittest.main()
