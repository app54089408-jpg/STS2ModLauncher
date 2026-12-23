"""Offline membership tests using Tk widgets and a temporary launcher config."""
import os
import tempfile
import tkinter as tk
import unittest
from copy import deepcopy
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock, patch

from test_launcher import launcher as a

SOURCE = "原有组"
TARGET = "组 B & 更多"
SKINS = "皮肤外观"
LOCAL = "mods_directory"
WORKSHOP = "steam_workshop"


class GroupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk desktop unavailable: {error}") from error
        cls.root.withdraw()
        cls.addClassCleanup(cls.root.destroy)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="group-test-")
        self.addCleanup(tmp.cleanup)
        replacement = patch.multiple(a, CONFIG_PATH=str(Path(tmp.name) / "launcher_config.json"),
                                     _UI_LANGUAGE="zh-CN", messagebox=Mock())
        replacement.start()
        self.addCleanup(replacement.stop)
        # Do not construct the real app: its constructor discovers the user's game.
        app = self.app = a.LauncherApp.__new__(a.LauncherApp)
        app.root = self.root
        app.ui_scale = 1.0
        app.mods = [
            dict(id=mid, source=src, name="Test " + mid, version="1", deps=[], affects_gameplay=False)
            for mid, src in [("C", LOCAL), ("A", LOCAL), ("B", WORKSHOP), ("A", WORKSHOP)]
        ]
        self.order = [a.mod_key(m) for m in app.mods]
        app.order = self.order.copy()
        app.selected = {self.order[0], self.order[3]}
        a.save_config({
            "groups": {SOURCE: ["A", "B"], TARGET: [], SKINS: ["C"]},
            "presets": {"example": {"enabled": ["B"]}},
            "last_selected_keys": sorted(app.selected), "last_selected": ["A", "C"],
            "order": app.order, "notes": {self.order[2]: "备注"}, "auto_update_notices": False,
        })
        app.config = self.reload()
        self.initial = deepcopy(app.config)
        app.current_group = None
        app.item_by_iid, app.key_by_iid, app.iid_by_key = {}, {}, {}
        app.search_var = tk.StringVar(master=self.root)
        app.list_filter = "all"
        app._update_statuses = None
        app.group_list = tk.Listbox(self.root, exportselection=False)
        app.tree = ttk.Treeview(self.root, selectmode="extended",
                              columns=("sel", "ver", "source", "state", "modid", "groups", "type", "note"))
        self.addCleanup(app.group_list.destroy)
        self.addCleanup(app.tree.destroy)
        app._filter_buttons = {f: Mock() for f in ("all", "enabled", "disabled", "deps", "updates")}
        app._order_buttons = []
        app.order_hint, app.visible_count, app.status = Mock(), Mock(), Mock()
        app._row_icon = lambda mod: ""
        app._update_status = app._refresh_detail = Mock()
        app._refresh_groups()
        app._refresh_tree()

    def reload(self):
        return a.load_config(self.app.mods, set())

    def view(self, group):
        app = self.app
        app.group_list.selection_clear(0, "end")
        app.group_list.selection_set(app._group_names.index(group) if group else 0)
        app._on_group_select()
        self.assertEqual(app.current_group, group)

    def select(self, *indexes):
        app = self.app
        rows = [app.iid_by_key[a.key_parts(self.order[i])] for i in indexes]
        app.tree.selection_set(rows)
        if rows:
            app.tree.focus(rows[-1])

    def verify_saved(self, expected):
        actual = self.reload()
        self.assertEqual(actual, {**self.initial, "groups": {**self.initial["groups"], **expected}})
        self.assertEqual(self.app.config, actual)
        self.assertEqual(self.app.selected, set(self.initial["last_selected_keys"]))
        self.assertEqual(self.app.order, self.order)

    def add(self, target):
        ids = self.app._selected_mod_ids()
        with patch.object(self.app, "_choose_target_group", return_value=target) as choose:
            self.app._add_to_group()
        choose.assert_called_once_with(ids)

    def test_add_from_all_keeps_highlights_and_deduplicates_both_sources(self):
        app = self.app
        self.select(1, 2, 3)
        self.add(TARGET)
        self.verify_saved({TARGET: ["A", "B"]})
        self.assertIsNone(app.current_group)
        self.assertEqual(app._selected_keys(), self.order[1:])
        self.assertEqual(app._focused_mod(), app.mods[3])
        self.assertEqual(app.group_list.curselection(), (0,))
        for row in app.tree.selection():
            self.assertIn(TARGET, app.tree.set(row, "groups"))
        with patch.object(a, "save_config") as write:
            self.add(TARGET)
            write.assert_not_called()
        self.verify_saved({TARGET: ["A", "B"]})

    def test_cross_group_preserves_source_and_existing_members(self):
        self.view(SOURCE)
        self.select(2)
        self.add(SKINS)
        self.verify_saved({SKINS: ["C", "B"]})
        self.assertEqual(self.app.current_group, SOURCE)
        self.assertEqual(self.app.group_list.curselection(), (1,))
        self.assertEqual(self.app._selected_mod_ids(), ["B"])
        self.view(SKINS)
        self.assertEqual([m["id"] for m in self.app.item_by_iid.values()], ["C", "B"])
        self.app._remove_from_group()
        self.verify_saved({})
        self.assertEqual([m["id"] for m in self.app.item_by_iid.values()], ["C"])

    def test_add_after_new_group_without_switching_or_losing_selection(self):
        self.select(2)
        with patch.object(a.simpledialog, "askstring", return_value="  新组  "):
            self.app._new_group()
        self.assertEqual(self.app._selected_mod_ids(), ["B"])
        self.add("新组")
        self.verify_saved({"新组": ["B"]})

    def test_create_and_populate_in_one_step_from_empty_groups(self):
        self.app.config["groups"].clear()
        self.app._refresh_groups()
        self.initial["groups"].clear()
        self.select(2, 3)
        self.add("新组")
        self.verify_saved({"新组": ["B", "A"]})

    def test_english_search_and_disabled_filter_add_only_highlighted_rows(self):
        a._UI_LANGUAGE = "en"
        app = self.app
        app.search_var.set("test B")
        app.list_filter = "disabled"
        app._refresh_tree()
        self.select(2)
        self.add(SKINS)
        self.verify_saved({SKINS: ["C", "B"]})
        self.assertEqual(app.search_var.get(), "test B")
        self.assertEqual(app.list_filter, "disabled")
        self.assertEqual(app._selected_mod_ids(), ["B"])
        self.assertIn("Skins & visuals", app.tree.set(app.tree.selection()[0], "groups"))

    def test_cancel_does_not_save(self):
        self.view(SOURCE)
        self.select(1, 2)
        with patch.object(a, "save_config") as write:
            self.add(None)
            write.assert_not_called()
        self.verify_saved({})
        self.assertEqual(self.app._selected_keys(), self.order[1:3])

    def test_save_failure_rolls_back_both_new_and_existing_group(self):
        self.select(2)
        for target in (SKINS, "新组"):
            with self.subTest(target=target), patch.object(a, "save_config", side_effect=OSError("read-only")):
                self.add(target)
                self.verify_saved({})
                self.assertEqual(self.app._selected_mod_ids(), ["B"])
        self.assertEqual(a.messagebox.showerror.call_count, 2)

    def test_no_selection_does_not_add_enabled_mods(self):
        self.select()
        with patch.object(a, "save_config") as write:
            self.app._add_to_group()
            write.assert_not_called()
        self.verify_saved({})

    def test_remove_from_all_is_not_allowed(self):
        self.select(1, 2)
        with patch.object(a, "save_config") as write:
            self.app._remove_from_group()
            write.assert_not_called()
        self.verify_saved({})

    def drive_picker(self, action):
        errors = []

        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        def choose():
            dialog = self.root.grab_current()
            try:
                table = next(w for w in walk(dialog) if isinstance(w, ttk.Treeview))
                buttons = {w.cget("text"): w for w in walk(dialog) if isinstance(w, ttk.Button)}
                action(table, buttons)
            except Exception as exc:
                errors.append(exc)
            finally:
                if dialog is not None and dialog.winfo_exists():
                    dialog.destroy()

        self.root.after(60, choose)
        self.app._add_to_group()
        self.root.update()
        if errors:
            raise errors[0]

    @unittest.skipUnless(os.environ.get("STS2_TEST_NATIVE_DIALOGS") == "1", "native dialog")
    def test_picker_from_all_has_no_all_target_and_skips_existing_members(self):
        self.select(0, 2)

        def choose(table, buttons):
            rows = table.get_children()
            self.assertEqual([table.set(i, "group") for i in rows], [SOURCE, TARGET, SKINS])
            self.assertEqual([table.set(i, "count") for i in rows], ["1", "2", "1"])
            table.selection_set(rows[2])
            self.root.update()
            buttons["加入"].invoke()

        self.drive_picker(choose)
        self.verify_saved({SKINS: ["C", "B"]})
        self.assertEqual(self.app._selected_mod_ids(), ["C", "B"])

    @unittest.skipUnless(os.environ.get("STS2_TEST_NATIVE_DIALOGS") == "1", "native dialog")
    def test_picker_translated_collision_uses_real_key_and_disables_full_group(self):
        a._UI_LANGUAGE = "en"
        custom = "Skins & visuals"
        self.app.config["groups"][custom] = []
        self.view(SOURCE)
        self.select(1)

        def choose(table, buttons):
            rows = table.get_children()
            self.assertEqual(table.set(rows[-1], "group"), custom + " [2]")
            table.selection_set(rows[0])
            self.root.update()
            self.assertTrue(buttons["Add"].instate(["disabled"]))
            table.selection_set(rows[-1])
            self.root.update()
            buttons["Add"].invoke()

        self.drive_picker(choose)
        self.verify_saved({custom: ["A"]})
        self.assertEqual(self.app.current_group, SOURCE)

    @unittest.skipUnless(os.environ.get("STS2_TEST_NATIVE_DIALOGS") == "1", "native dialog")
    def test_picker_create_and_cancel(self):
        self.select(1, 2)
        self.drive_picker(lambda table, buttons: buttons["取消"].invoke())
        self.verify_saved({})
        with patch.object(a.simpledialog, "askstring", return_value="  新组  "):
            self.drive_picker(lambda table, buttons: buttons["新建并加入…"].invoke())
        self.verify_saved({"新组": ["A", "B"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
