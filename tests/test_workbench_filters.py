"""Pure logic checks for the workbench, in addition to the live Tk review."""
import unittest
from unittest.mock import Mock
from test_launcher import launcher as a

class WorkbenchFilters(unittest.TestCase):
    def setUp(self):
        self.app=a.LauncherApp.__new__(a.LauncherApp)
        self.app.mods=[
            {"id":"BaseLib","name":"Base Library","source":"steam_workshop","version":"1","deps":[],"affects_gameplay":False},
            {"id":"SkinDemo","name":"Skin Demo","source":"mods_directory","version":"2","deps":["BaseLib"],"affects_gameplay":False},
            {"id":"ToolDemo","name":"Tool Demo","source":"steam_workshop","version":"3","deps":["Unknown"],"affects_gameplay":True},
        ]
        self.app.order=[a.mod_key(self.app.mods[i]) for i in (2,0,1)]
        self.app.selected={a.mod_key(self.app.mods[0]),a.mod_key(self.app.mods[2])}
        self.app.current_group=None
        self.app.config={"groups":{"皮肤外观":["SkinDemo"],"本地工具与内容":["BaseLib","ToolDemo"]},
            "aliases":{a.mod_key(self.app.mods[1]):"示例皮肤"},"notes":{a.mod_key(self.app.mods[0]):"基础前置"},
            "translate_enabled":False}
        self.app.search_var=Mock()
        self.app.search_var.get.return_value=""
        self.app.list_filter="all"
        self.app._update_statuses=None

    def ids(self):
        return [m["id"] for m in self.app._visible_mods()]

    def test_order_group_and_search(self):
        self.assertEqual(self.ids(),["ToolDemo","BaseLib","SkinDemo"])
        self.app.current_group="本地工具与内容"
        self.assertEqual(self.ids(),["ToolDemo","BaseLib"])
        self.app.search_var.get.return_value="基础前置"
        self.assertEqual(self.ids(),["BaseLib"])
        self.app.current_group=None
        self.app.search_var.get.return_value="示例皮肤"
        self.assertEqual(self.ids(),["SkinDemo"])

    def test_enabled_and_disabled(self):
        self.app.list_filter="enabled"
        self.assertEqual(self.ids(),["ToolDemo","BaseLib"])
        self.app.list_filter="disabled"
        self.assertEqual(self.ids(),["SkinDemo"])

    def test_dependencies(self):
        self.app.list_filter="deps"
        self.assertEqual(self.ids(),["ToolDemo"])
        self.app.selected.remove(a.mod_key(self.app.mods[0]))
        self.app.selected.add(a.mod_key(self.app.mods[1]))
        self.assertEqual(self.ids(),["ToolDemo","SkinDemo"])
        self.assertEqual(self.app._row_state(self.app.mods[1]),"前置未启用")

    def test_update_notice_is_not_fabricated(self):
        self.app.list_filter="updates"
        self.assertEqual(self.ids(),[])
        self.app._update_statuses={a.mod_key(self.app.mods[0]):"工坊有待下载更新"}
        self.assertEqual(self.ids(),["BaseLib"])
        self.assertEqual(self.app._row_state(self.app.mods[0]),"待处理更新")

    def test_duplicate_row_toggle_switches_source(self):
        duplicate = dict(self.app.mods[0], source="mods_directory", version="2")
        self.app.mods.append(duplicate)
        self.app.order.append(a.mod_key(duplicate))
        self.app._refresh_tree=Mock()
        old, new = a.mod_key(self.app.mods[0]), a.mod_key(duplicate)
        self.app._toggle(new)
        self.assertIn(new,self.app.selected)
        self.assertNotIn(old,self.app.selected)
        self.app.list_filter="enabled"
        self.assertEqual([a.mod_key(m) for m in self.app._visible_mods()],[a.mod_key(self.app.mods[2]),new])
        self.app._toggle(new)
        self.assertNotIn(new,self.app.selected)

if __name__=="__main__":
    unittest.main()
