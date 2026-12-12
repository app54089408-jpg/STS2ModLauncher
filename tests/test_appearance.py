"""Appearance preferences and readable colour pairs."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_launcher import launcher as a

def luminance(color):
    values=[int(color[i:i+2],16)/255 for i in (1,3,5)]
    values=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in values]
    return sum(x*w for x,w in zip(values,(.2126,.7152,.0722)))

def contrast(a,b):
    v=sorted((luminance(a),luminance(b)))
    return (v[1]+.05)/(v[0]+.05)

class AppearanceTests(unittest.TestCase):
    def test_normalization(self):
        for value in (None,[],{},"unknown",123):
            self.assertEqual(a.normalize_appearance(value),"dark")
        for mode in ("dark","light","system"):
            self.assertEqual(a.normalize_appearance(mode),mode)

    def test_follow_system_is_read_only_preference(self):
        with patch.object(a,"read_system_appearance",return_value="light") as reader:
            self.assertEqual(a.resolve_appearance("dark"),"dark")
            reader.assert_not_called()
            self.assertEqual(a.resolve_appearance("system"),"light")
            reader.assert_called_once()
        with patch.object(a,"read_system_appearance",return_value="dark"):
            self.assertEqual(a.resolve_appearance("system"),"dark")

    def test_old_config_and_preference_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"launcher_config.json"
            with patch.object(a,"CONFIG_PATH",str(path)):
                old=a.default_config([],set())
                self.assertEqual(old.pop("appearance"),"dark")
                old["notes"]={"Example||mods_directory":"Keep me"}
                a.save_config(old)
                loaded=a.load_config([],set())
                self.assertEqual(loaded["appearance"],"dark")
                self.assertEqual(loaded["notes"],old["notes"])
                loaded["appearance"]="light"
                a.save_config(loaded)
                self.assertEqual(a.load_config([],set())["appearance"],"light")
                self.assertEqual(a.load_config([],set())["notes"],old["notes"])

    def test_text_contrast_pairs(self):
        pairs=(("TEXT","PANEL"),("TEXT","BACKGROUND"),("TEXT","EVEN"),("TEXT","ODD"),
               ("MUTED","PANEL"),("MUTED","BACKGROUND"),("ACCENT","PANEL"),("GOLD","PANEL"),
               ("ROW_WARN","EVEN"),("ROW_WARN","ODD"),("SELECT_TEXT","HIGHLIGHT"),
               ("PRIMARY_TEXT","PRIMARY"),("ACTIVE_FILTER_TEXT","ACTIVE_FILTER"))
        for mode,p in a.THEMES.items():
            for fg,bg in pairs:
                self.assertGreaterEqual(contrast(p[fg],p[bg]),4.5,(mode,fg,bg,contrast(p[fg],p[bg])))

if __name__=="__main__":
    unittest.main()
