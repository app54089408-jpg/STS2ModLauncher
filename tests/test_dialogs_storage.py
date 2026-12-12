"""Dialog placement and persistent storage regression tests.

Set STS2_TEST_NATIVE_DIALOGS=1 on an interactive Windows desktop to also
exercise the actual Tk modal/window geometry. No real game saves are used.
"""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_launcher import launcher as a, png_bytes


class DialogGeometryTests(unittest.TestCase):
    def test_parent_center(self):
        self.assertEqual(a.centered_dialog_bounds((100, 100, 1100, 700), (0, 0, 2560, 1400), (400, 200)),
                         (400, 300, 400, 200))

    def test_negative_monitor(self):
        self.assertEqual(a.centered_dialog_bounds((-2200, 100, -1200, 700), (-2560, 0, 0, 1400), (400, 200)),
                         (-1900, 300, 400, 200))

    def test_clamp_to_work_area(self):
        self.assertEqual(a.centered_dialog_bounds((-210, 1250, 50, 1500), (-2560, 0, 0, 1400), (500, 300)),
                         (-512, 1088, 500, 300))

    def test_larger_than_screen(self):
        self.assertEqual(a.centered_dialog_bounds((0, 0, 800, 600), (0, 0, 800, 560), (1200, 900)),
                         (12, 12, 776, 536))

    def test_invalid_work_area(self):
        with self.assertRaises(ValueError):
            a.centered_dialog_bounds((0, 0, 1, 1), (0, 0, 0, 1), (10, 10))


class StorageMigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.appdata = self.root / "appdata"
        self.appdata.mkdir()
        self.item = self.root / "steamapps/workshop/content/2868840/3853841565"
        self.item.mkdir(parents=True)
        self.old = a.default_config([], set())
        self.old["notes"] = {"Demo||steam_workshop": "keep note"}
        self.old["appearance"] = "light"
        (self.item / "launcher_config.json").write_text(json.dumps(self.old), encoding="utf-8")
        (self.item / "backups").mkdir()
        (self.item / "backups/settings.save.older.bak").write_bytes(b"old save")
        (self.item / "preview_cache").mkdir()
        (self.item / "preview_cache/123.image").write_bytes(b"cached image")
        self.destination = self.appdata / "STS2ModLauncher/workshop-3853841565"

    def test_installed_and_portable_paths(self):
        self.assertEqual(a.installed_storage_key(str(self.item)), "workshop-3853841565")
        self.assertEqual(a.installed_storage_key(str(self.item / "nested")), "workshop-3853841565")
        game = self.root / "steamapps/common/Slay the Spire 2"
        local = game / "mods/MyMod"
        local.mkdir(parents=True)
        (game / "SlayTheSpire2.exe").touch()
        self.assertTrue(a.installed_storage_key(str(local)).startswith("local-"))
        self.assertIsNone(a.installed_storage_key(str(self.root / "downloads/portable")))

    def configure(self):
        with patch.object(a, "HERE", str(self.item)), patch.dict(os.environ, {"APPDATA": str(self.appdata)}), \
                patch.object(a, "CONFIG_PATH", ""), patch.object(a, "BACKUP_DIR", ""):
            a.configure_storage()
            self.assertEqual(Path(a.CONFIG_PATH), self.destination / "launcher_config.json")
            self.assertEqual(Path(a.BACKUP_DIR), self.destination / "backups")
            return a.read_json(a.CONFIG_PATH)

    def test_migrate_config_and_backups_without_manifest_json(self):
        self.assertEqual(self.configure(), self.old)
        self.assertFalse((self.item / "launcher_config.json").exists())
        self.assertEqual(a.read_json(str(self.item / "launcher_config.json.migrated")), self.old)
        self.assertEqual((self.destination / "backups/settings.save.older.bak").read_bytes(), b"old save")
        self.assertEqual((self.destination / "preview_cache/123.image").read_bytes(), b"cached image")
        self.assertEqual(self.configure(), self.old)

    def test_newer_persistent_config_wins_and_old_is_archived(self):
        self.destination.mkdir(parents=True)
        newer = dict(self.old, appearance="dark")
        (self.destination / "launcher_config.json").write_text(json.dumps(newer), encoding="utf-8")
        self.assertEqual(self.configure(), newer)
        archives = list(self.destination.glob("launcher_config-legacy-*.bak"))
        self.assertEqual(len(archives), 1)
        self.assertEqual(a.read_json(str(archives[0])), self.old)

    def test_read_only_legacy_can_still_open(self):
        with patch.object(a.os, "rename", side_effect=PermissionError("read only")):
            self.assertEqual(self.configure(), self.old)
        self.assertTrue((self.item / "launcher_config.json").exists())

    def test_portable_zip_stays_portable(self):
        folder = self.root / "downloads"
        folder.mkdir()
        with patch.object(a, "HERE", str(folder)), patch.dict(os.environ, {"APPDATA": str(self.appdata)}), \
                patch.object(a, "CONFIG_PATH", ""), patch.object(a, "BACKUP_DIR", ""):
            a.configure_storage()
            self.assertEqual(Path(a.CONFIG_PATH), folder / "launcher_config.json")


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("STS2_TEST_NATIVE_DIALOGS") == "1",
                     "native Tk tests are opt-in")
class NativeDialogTests(unittest.TestCase):
    def setUp(self):
        self.root = a.tk.Tk()
        self.root.title("STS2 isolated dialog QA")
        self.root.geometry("800x500+100+100")
        self.root.update()
        a.apply_launcher_theme(self.root, "dark")
        self.addCleanup(self.root.destroy)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.app = a.LauncherApp.__new__(a.LauncherApp)
        self.app.root = self.root
        self.app.config = {"last_launch_mods": {}, "last_launch_time": "QA"}
        self.app.game_dir = str(self.folder)
        self.app.steamapps = str(self.folder)
        self.app.downloading = False
        self.app._cover_data = png_bytes()
        self.app._focused_mod = Mock(return_value=None)
        self.app._ack_updates = Mock()

    def bounds(self, window):
        hwnd = a._tk_hwnd(window)
        previous = a.USER32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        rect = wintypes.RECT()
        try:
            self.assertTrue(a.USER32.GetWindowRect(hwnd, ctypes.byref(rect)))
        finally:
            a.USER32.SetThreadDpiAwarenessContext(previous)
        return rect.left, rect.top, rect.right, rect.bottom

    def current_dialog(self):
        self.root.update_idletasks()
        return next(w for w in reversed(self.root.winfo_children()) if isinstance(w, a.tk.Toplevel))

    def verify_center(self, dialog, owner=None):
        owner = owner or self.root
        self.root.update_idletasks()
        r, d = self.bounds(owner), self.bounds(dialog)
        self.assertLessEqual(abs(r[0] + r[2] - d[0] - d[2]), 4, (r, d))
        self.assertLessEqual(abs(r[1] + r[3] - d[1] - d[3]), 4, (r, d))

    def test_all_custom_dialogs_center_and_close(self):
        notice = {"name": "Demo", "status": "Updated", "item": None}
        (self.folder / "STS2ModLauncher.exe").touch()
        with patch.object(a, "game_profile_root", return_value=str(self.folder)), \
                patch.object(a, "HERE", str(self.folder)), patch.object(a, "scan_mods", return_value=[]):
            cases = (
                self.app._show_display_settings,
                lambda: self.app._show_update_notices([notice]),
                lambda: self.app._show_missing_mods("QA", {}, ["Demo||mods_directory"]),
                self.app._show_steam_entry,
                self.app._show_launch_changes,
                self.app._open_cover,
            )
            for case in cases:
                with self.subTest(dialog=case.__name__):
                    case()
                    self.root.update()
                    dialog = self.current_dialog()
                    self.verify_center(dialog)
                    dialog.destroy()
                    self.root.update()
        # The left monitor is optional. Real multi-monitor regression on a
        # Windows machine exercises negative physical desktop coordinates.
        previous = a.USER32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        try:
            virtual_x = a.USER32.GetSystemMetrics(76)
            if virtual_x < -1100:
                self.assertTrue(a.USER32.SetWindowPos(a._tk_hwnd(self.root), None,
                    virtual_x + 300, 150, 1000, 650, 0x0004 | 0x0010))
        finally:
            a.USER32.SetThreadDpiAwarenessContext(previous)
        self.root.update()
        if virtual_x < -1100:
            self.app._show_update_notices([notice])
            dialog = self.current_dialog()
            self.verify_center(dialog)
            self.assertLess(self.bounds(dialog)[0], 0)
            dialog.destroy()

    def test_nested_modal_restores_grab(self):
        first = a.new_dialog(self.root, "Outer")
        a.ttk.Label(first, text="Outer prompt").pack(padx=120, pady=50)
        a.show_dialog(first, self.root, modal=True)
        second = a.new_dialog(first, "Nested")
        a.ttk.Label(second, text="Nested prompt").pack(padx=40, pady=15)
        a.show_dialog(second, first, modal=True)
        self.verify_center(second, first)
        self.assertEqual(self.root.grab_current(), second)
        second.destroy()
        self.root.update()
        self.assertEqual(self.root.grab_current(), first)
        first.destroy()
        self.root.update()
        self.assertIsNone(self.root.grab_current())

    def test_string_dialog_and_confirmation_semantics(self):
        errors = []
        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        def choose(label):
            dialog = None
            try:
                dialog = self.current_dialog()
                self.verify_center(dialog)
                button = next(w for w in walk(dialog) if isinstance(w, a.ttk.Button) and w.cget("text") == label)
                button.invoke()
            except Exception as exc:
                errors.append(exc)
                if dialog is not None and dialog.winfo_exists():
                    dialog.destroy()

        self.root.after(50, lambda: choose("确定"))
        self.assertEqual(a.simpledialog.askstring("QA", "Alias", "demo", parent=self.root), "demo")
        self.root.after(50, lambda: choose("取消"))
        self.assertFalse(a.messagebox.askokcancel("QA", "Warning", parent=self.root))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
