"""Shared language preference, stable preset keys, and real Tk switching."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from test_launcher import launcher as a


class LanguageTests(unittest.TestCase):
    def test_game_locale_codes(self):
        for code in ("zhs", "zht", "schinese", "zh_TW", "zh-Hans", "SimplifiedChinese"):
            self.assertEqual(a.language_from_code(code), "zh-CN", code)
        for code in ("eng", "english", "jpn", "en-US", "fr_FR"):
            self.assertEqual(a.language_from_code(code), "en", code)
        self.assertIsNone(a.language_from_code("unknown"))
        self.assertIsNone(a.language_from_code(None))

    def test_manual_and_automatic_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.save"
            with patch.object(a, "steam_language", return_value="schinese"), patch.object(a, "windows_language", return_value="en-US"):
                path.write_text('{"language":"eng"}', encoding="utf-8")
                self.assertEqual(a.resolve_language("auto", str(path)), "en")
                self.assertEqual(a.resolve_language("zh-CN", str(path)), "zh-CN")
                path.write_text('{"language":"zhs"}', encoding="utf-8")
                self.assertEqual(a.resolve_language("auto", str(path)), "zh-CN")
                self.assertEqual(a.resolve_language("en", str(path)), "en")
                self.assertEqual(a.resolve_language("auto", None), "zh-CN")
            with patch.object(a, "steam_language", return_value=None), patch.object(a, "windows_language", return_value="zh_CN"):
                self.assertEqual(a.resolve_language("auto"), "zh-CN")
            with patch.object(a, "steam_language", return_value=None), patch.object(a, "windows_language", return_value=None):
                self.assertEqual(a.resolve_language("auto"), "en")

    def test_shared_preference_round_trip_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(a, "game_profile_root", return_value=tmp):
            self.assertEqual(a.read_language_preference(), "auto")
            for mode in ("en", "zh-CN", "auto"):
                a.save_language_preference(mode)
                self.assertEqual(a.read_language_preference(), mode)
                self.assertEqual(json.loads((Path(tmp)/a.LANGUAGE_PREF_NAME).read_text()), {"language": mode})
            (Path(tmp)/a.LANGUAGE_PREF_NAME).write_text("{bad json", encoding="utf-8")
            self.assertEqual(a.read_language_preference(), "auto")

    def test_display_labels_do_not_change_custom_names(self):
        with patch.object(a, "_UI_LANGUAGE", "en"):
            self.assertEqual(a.builtin_label("皮肤外观"), "Skins & visuals")
            self.assertEqual(a.builtin_label("my custom name"), "my custom name")
            self.assertEqual(a.localized_status("本地文件已更新 1 → 2"), "Local files updated 1 → 2")
            self.assertEqual(a.ui("关闭", "Close"), "Close")
        with patch.object(a, "_UI_LANGUAGE", "zh-CN"):
            self.assertEqual(a.localized_status("Local files updated 1 → 2"), "本地文件已更新 1 → 2")


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("STS2_TEST_NATIVE_DIALOGS") == "1",
                     "native Tk tests are opt-in")
class NativeLanguageTests(unittest.TestCase):
    def test_switch_live_and_keep_selected_preset_order(self):
        import tkinter as tk
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            save = profile / "settings.save"
            game = profile / "steamapps/common/Slay the Spire 2"
            mods = [
                {"id":"BaseLib", "name":"BaseLib", "version":"1", "source":"mods_directory",
                 "deps":[], "description":"Original description", "affects_gameplay":False, "workshop_id":None},
                {"id":"ExampleSkin", "name":"Original skin name", "version":"2", "source":"mods_directory",
                 "deps":["BaseLib"], "description":"Author description", "affects_gameplay":False, "workshop_id":None},
            ]
            rows = [{"id":m["id"], "source":m["source"], "is_enabled":True} for m in mods]
            save.write_text(json.dumps({"language":"zhs", "mod_settings":{"mod_list":rows}}), encoding="utf-8")
            original = save.read_bytes()
            with patch.object(a,"game_profile_root",return_value=tmp), patch.object(a,"find_settings_file",return_value=str(save)), \
                    patch.object(a,"detect_game_dir",return_value=str(game)), patch.object(a,"scan_mods",return_value=mods), \
                    patch.object(a,"CONFIG_PATH",str(profile/"launcher_config.json")), patch.object(a,"BACKUP_DIR",str(profile/"backups")), \
                    patch.object(a,"load_mod_cover",return_value=None), patch.object(a,"_UI_LANGUAGE","zh-CN"):
                config = a.default_config(mods, {a.mod_key(m) for m in mods})
                config["auto_update_notices"] = False
                config["presets"]["Currently enabled"] = {"enabled":[],"note":"custom collision"}
                a.save_config(config)
                root = tk.Tk()
                try:
                    app = a.LauncherApp(root)
                    root.update()
                    selected, order = set(app.selected), list(app.order)
                    app._select_preset_key("当前已启用")
                    app.current_group = "本地工具与内容"
                    app._refresh_groups()
                    app.search_var.set("BaseLib")
                    root.update()
                    self.assertTrue(app._set_language("en"))
                    root.update()
                    self.assertEqual(app.tree.heading("#0")["text"],"Mod name")
                    self.assertEqual(app._get_preset_key(),"当前已启用")
                    self.assertEqual(app.current_group,"本地工具与内容")
                    self.assertEqual(app.search_var.get(),"BaseLib")
                    self.assertEqual(set(app.selected),selected)
                    self.assertEqual(app.order,order)
                    self.assertEqual(len(set(app.preset_combo["values"])),len(app._preset_keys))
                    app._select_preset_key("Currently enabled")
                    self.assertEqual(app._get_preset_key(),"Currently enabled")
                    self.assertTrue(app._set_language("auto"))
                    root.update()
                    self.assertEqual(app.tree.heading("#0")["text"],"Mod 名称")
                    self.assertEqual(app._get_preset_key(),"Currently enabled")
                    self.assertEqual(a.read_language_preference(),"auto")
                    self.assertEqual(save.read_bytes(),original)
                    self.assertEqual(a.load_config(mods,selected)["presets"],config["presets"])
                finally:
                    root.destroy()


if __name__ == "__main__":
    unittest.main()
