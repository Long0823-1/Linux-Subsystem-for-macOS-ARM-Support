#!/usr/bin/env python3
"""Synthetic-ESP tests for reims-vgpu-kexts apply.py. No real image needed."""

import hashlib
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APPLY = os.path.join(HERE, "..", "src", "apply.py")
KEXTS = ["Graft.kext", "ReimsGraphics.kext", "RgfxGate.kext"]


def make_set(root, corrupt=None):
    os.makedirs(root)
    lines = ["format = 1", 'MinKernel = "20.0.0"', 'MaxKernel = ""', ""]
    for kext in KEXTS:
        exe_name = kext[:-5]
        macos = os.path.join(root, kext, "Contents", "MacOS")
        os.makedirs(macos)
        body = ("fake %s\n" % exe_name).encode()
        with open(os.path.join(macos, exe_name), "wb") as f:
            f.write(body)
        with open(os.path.join(root, kext, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": "test." + exe_name}, f)
        digest = hashlib.sha256(body).hexdigest()
        if corrupt == kext:
            digest = "0" * 64
        lines += ["[[kext]]",
                  'BundlePath = "%s"' % kext,
                  'ExecutablePath = "Contents/MacOS/%s"' % exe_name,
                  'PlistPath = "Contents/Info.plist"',
                  'Arch = "x86_64"',
                  'MinKernel = "20.0.0"',
                  'MaxKernel = ""',
                  'Comment = "test %s"' % exe_name,
                  'sha256 = "%s"' % digest, ""]
    with open(os.path.join(root, "set.toml"), "w") as f:
        f.write("\n".join(lines))


def make_esp(root, with_config=True):
    oc = os.path.join(root, "EFI", "OC")
    os.makedirs(os.path.join(oc, "Kexts"))
    if with_config:
        config = {"Kernel": {"Add": [{
            "Arch": "x86_64", "BundlePath": "VirtualSMC.kext", "Comment": "",
            "Enabled": True, "ExecutablePath": "Contents/MacOS/VirtualSMC",
            "MaxKernel": "", "MinKernel": "", "PlistPath": "Contents/Info.plist"}]}}
        with open(os.path.join(oc, "config.plist"), "wb") as f:
            plistlib.dump(config, f)
    return oc


def run_apply(esp, set_dir):
    return subprocess.run([sys.executable, APPLY, esp, set_dir],
                          capture_output=True, text=True)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.esp = os.path.join(self.tmp.name, "esp")
        self.set_dir = os.path.join(self.tmp.name, "set")
        make_set(self.set_dir)
        self.oc = make_esp(self.esp)

    def tearDown(self):
        self.tmp.cleanup()

    def kernel_add(self):
        with open(os.path.join(self.oc, "config.plist"), "rb") as f:
            return plistlib.load(f)["Kernel"]["Add"]

    def test_installs_set_in_order_after_existing(self):
        r = run_apply(self.esp, self.set_dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([e["BundlePath"] for e in self.kernel_add()],
                         ["VirtualSMC.kext"] + KEXTS)
        for kext in KEXTS:
            self.assertTrue(os.path.isfile(
                os.path.join(self.oc, "Kexts", kext, "Contents", "MacOS", kext[:-5])))
        for entry in self.kernel_add()[1:]:
            self.assertTrue(entry["Enabled"])
            self.assertEqual(entry["MinKernel"], "20.0.0")
            self.assertEqual(entry["MaxKernel"], "")

    def test_idempotent(self):
        self.assertEqual(run_apply(self.esp, self.set_dir).returncode, 0)
        first = self.kernel_add()
        self.assertEqual(run_apply(self.esp, self.set_dir).returncode, 0)
        self.assertEqual(self.kernel_add(), first)

    def test_sha_mismatch_refuses_and_writes_nothing(self):
        bad = os.path.join(self.tmp.name, "bad-set")
        make_set(bad, corrupt="ReimsGraphics.kext")
        r = run_apply(self.esp, bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sha256", r.stderr)
        self.assertEqual([e["BundlePath"] for e in self.kernel_add()], ["VirtualSMC.kext"])
        self.assertEqual(os.listdir(os.path.join(self.oc, "Kexts")), [])

    def test_missing_config_refuses(self):
        esp = os.path.join(self.tmp.name, "esp2")
        make_esp(esp, with_config=False)
        r = run_apply(esp, self.set_dir)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("opencore-generic", r.stderr)


if __name__ == "__main__":
    unittest.main()
