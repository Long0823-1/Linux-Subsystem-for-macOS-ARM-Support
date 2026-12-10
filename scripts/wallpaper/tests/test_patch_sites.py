import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PatchSites(unittest.TestCase):
    def test_dock_slice0(self):
        mod = load("fixup-dock")
        # gate + stub0 + cave0 + hook0
        idx = (0, 1, 3, 5)
        mo = b"\x00" * 64
        for i in idx:
            mo += mod.SITES[i][0] + b"\x00" * 64
        out, already = mod.patch_arm(mo)
        self.assertFalse(already)
        for i in idx:
            self.assertIn(mod.SITES[i][1], out)
        out2, already2 = mod.patch_arm(out)
        self.assertTrue(already2)
        self.assertEqual(out, out2)

    def test_dock_slice1(self):
        mod = load("fixup-dock")
        # gate + stub1 + cave1 + hook1
        idx = (0, 2, 4, 6)
        mo = b"\x00" * 64
        for i in idx:
            mo += mod.SITES[i][0] + b"\x00" * 64
        out, already = mod.patch_arm(mo)
        self.assertFalse(already)
        for i in idx:
            self.assertIn(mod.SITES[i][1], out)
        out2, already2 = mod.patch_arm(out)
        self.assertTrue(already2)
        self.assertEqual(out, out2)

    def test_dock_refuses_missing(self):
        mod = load("fixup-dock")
        with self.assertRaises(Exception):
            mod.patch_arm(b"\x00" * 128)

    def test_wallpaperagent(self):
        mod = load("fixup-wallpaperagent")
        for rebuild in mod.REBUILD_SITES:
            mo = (b"\x00" * 64 + mod.SITES[0][0] + b"\x00" * 64 +
                  mod.SITES[1][0] + b"\x00" * 64 + rebuild[0])
            out, already = mod.patch_arm(mo)
            self.assertFalse(already)
            self.assertIn(mod.SITES[0][1], out)
            self.assertIn(mod.SITES[1][1], out)
            self.assertIn(rebuild[1], out)
            out2, already2 = mod.patch_arm(out)
            self.assertTrue(already2)
            self.assertEqual(out, out2)

    def test_wallpaperagent_refuses_duplicate(self):
        mod = load("fixup-wallpaperagent")
        mo = (mod.SITES[0][0] + mod.SITES[0][0] + mod.SITES[1][0] +
              mod.REBUILD_SITES[0][0])
        with self.assertRaises(Exception):
            mod.patch_arm(mo)

    def test_wallpaperagent_refuses_missing_rebuild(self):
        mod = load("fixup-wallpaperagent")
        mo = mod.SITES[0][0] + mod.SITES[1][0]
        with self.assertRaises(Exception):
            mod.patch_arm(mo)


if __name__ == "__main__":
    unittest.main()
