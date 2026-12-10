#!/usr/bin/env python3
"""Synthetic tests for fetch-inputs.py / build-installer-kit.py / recovery-install.sh.

No network: inputs are file:// fixtures with known sha256.
Run: python3 -m unittest discover -s scripts/self-installer/tests
"""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fetch = load("fetch_inputs", REPO / "scripts" / "fetch-inputs.py")
kit = load("build_kit", REPO / "scripts" / "build-installer-kit.py")


def fixture_manifest(tmp, payloads):
    """payloads: {name: bytes}; returns manifest path with file:// urls."""
    src = Path(tmp) / "origin"
    src.mkdir()
    inputs = []
    for name, data in payloads.items():
        (src / f"{name}.bin").write_bytes(data)
        inputs.append({
            "name": name, "file": f"{name}.bin",
            "url": (src / f"{name}.bin").as_uri(),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    manifest = {"format": 1, "golden_build": "26B131", "donor_build": "25G342", "inputs": inputs}
    p = Path(tmp) / "inputs.json"
    p.write_text(json.dumps(manifest))
    return p


class FetchTest(unittest.TestCase):
    def test_download_verify_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = fixture_manifest(tmp, {"a": b"alpha", "b": b"beta" * 1000})
            dest = Path(tmp) / "inputs"
            rc = fetch.main(["--dest", str(dest), "--manifest", str(m)])
            self.assertEqual(rc, 0)
            self.assertEqual((dest / "a.bin").read_bytes(), b"alpha")
            # second run: verified files are skipped, still rc 0
            self.assertEqual(fetch.main(["--dest", str(dest), "--manifest", str(m), "--check"]), 0)

    def test_check_missing_and_mismatch_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = fixture_manifest(tmp, {"a": b"alpha"})
            dest = Path(tmp) / "inputs"
            self.assertEqual(fetch.main(["--dest", str(dest), "--manifest", str(m), "--check"]), 1)
            dest.mkdir(exist_ok=True)
            (dest / "a.bin").write_bytes(b"tampered")
            self.assertEqual(fetch.main(["--dest", str(dest), "--manifest", str(m)]), 1)
            self.assertEqual((dest / "a.bin").read_bytes(), b"tampered")  # untouched

    def test_only_filter_and_unknown_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = fixture_manifest(tmp, {"a": b"alpha", "b": b"beta"})
            dest = Path(tmp) / "inputs"
            self.assertEqual(fetch.main(["--dest", str(dest), "--manifest", str(m), "--only", "a"]), 0)
            self.assertTrue((dest / "a.bin").exists())
            self.assertFalse((dest / "b.bin").exists())
            self.assertEqual(fetch.main(["--dest", str(dest), "--manifest", str(m), "--only", "zzz"]), 2)


class KitTest(unittest.TestCase):
    def test_incomplete_kit_is_recorded_and_refused_without_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            inputs.mkdir()  # no downloads: everything missing
            out = Path(tmp) / "kit"
            rc = kit.main(["--inputs", str(inputs), "--out", str(out)])
            self.assertEqual(rc, 1)
            data = json.loads((out / "kit.json").read_text())
            self.assertFalse(data["complete"])
            self.assertTrue(any("ipsw_27_0" in m for m in data["missing"]))
            self.assertTrue(any("prelinked/BootKernelExtensions.kc" in m for m in data["missing"]))
            # staged scripts + pack are present and hashed
            paths = {f["path"] for f in data["files"]}
            self.assertIn("scripts/recovery-install.sh", paths)
            self.assertIn("packs/gpu-reims-vgpu/pack.json", paths)

    def test_allow_incomplete_and_nonempty_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            inputs.mkdir()
            out = Path(tmp) / "kit"
            self.assertEqual(kit.main(["--inputs", str(inputs), "--out", str(out),
                                       "--allow-incomplete"]), 0)
            self.assertEqual(kit.main(["--inputs", str(inputs), "--out", str(out),
                                       "--allow-incomplete"]), 2)  # non-empty

    def test_recovery_dry_run_rejects_incomplete_kit(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            inputs.mkdir()
            out = Path(tmp) / "kit"
            kit.main(["--inputs", str(inputs), "--out", str(out), "--allow-incomplete"])
            r = subprocess.run(["sh", str(REPO / "scripts" / "recovery-install.sh"),
                                "--kit", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("NOT READY", r.stdout)


class IconFixupGateTest(unittest.TestCase):
    def build(self, tmp, manifest_entries):
        inputs = Path(tmp) / "inputs"; inputs.mkdir()
        hk = Path(tmp) / "hao-kit"
        (hk / "assembly-source").mkdir(parents=True)
        (hk / "py-x86_64" / "bin").mkdir(parents=True)
        (hk / "hooks" / "01-hao-runtime" / "inputs" / "hao_runtime"
         / "embed").mkdir(parents=True)
        (hk / "hooks" / "01-darwin27-kernel" / "prelinked").mkdir(parents=True)
        (hk / "post").mkdir()
        for recipe in ("golden-gate-user-seed", "golden-gate-user-template",
                       "golden-gate-font-registry", "golden-gate-icon-caches"):
            (hk / "post" / recipe).write_text("x")
        (hk / "kit.json").write_text("{}")
        (hk / "assembly-source" / "golden-assemble.sh").write_text("#!/bin/sh\n")
        (hk / "py-x86_64" / "bin" / "python3.12").write_text("x")
        (hk / "hooks" / "01-darwin27-kernel" / "prelinked"
         / "prelinked.json").write_text("{}")
        (hk / "hooks" / "01-hao-runtime" / "inputs" / "hao_runtime"
         / "embed" / "manifest.json").write_text(
            json.dumps({"files": manifest_entries}))
        out = Path(tmp) / "kit"
        kit.main(["--inputs", str(inputs), "--out", str(out),
                  "--hao-kit", str(hk), "--allow-incomplete"])
        return json.loads((out / "kit.json").read_text())

    def test_agent_embed_entry_gates_completeness(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, [{"path": "usr/bin/true"}])
            self.assertTrue(any("iconservicesagent" in m
                                for m in data["missing"]), data["missing"])
            paths = {f["path"] for f in data["files"]}
            self.assertIn("scripts/fixup-iconservicesagent.py", paths)
            self.assertIn("scripts/fixup-dock.py", paths)
            self.assertIn("scripts/fixup-wallpaperagent.py", paths)
            self.assertIn("scripts/local.wphelper.plist", paths)
            self.assertTrue(any("wphelper.app" in m
                                for m in data["missing"]), data["missing"])
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, [
                {"path": "System/Library/CoreServices/iconservicesagent"},
                {"path": "System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"},
                {"path": "System/Library/CoreServices/WallpaperAgent.app/Contents/MacOS/WallpaperAgent"}])
            self.assertFalse(any("embed manifest entry" in m
                                 for m in data["missing"]), data["missing"])


class NarrowretGateTest(unittest.TestCase):
    def test_rendering_symbols_and_wphelper_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"; inputs.mkdir()
            artifacts = Path(tmp) / "artifacts"
            libhao = artifacts / "hao_runtime/root/usr/lib/hao/libhao.dylib"
            libhao.parent.mkdir(parents=True)
            libhao.write_bytes(b"_ISProcessIsRoot\0_ISShouldSkipCacheForIcon\0")
            helper = Path(tmp) / "wphelper.app/Contents/MacOS"
            helper.mkdir(parents=True)
            (helper / "wphelper").write_text("#!/bin/sh\n")
            out = Path(tmp) / "kit"
            kit.main(["--inputs", str(inputs), "--out", str(out),
                      "--artifacts", str(artifacts),
                      "--wphelper-app", str(Path(tmp) / "wphelper.app"),
                      "--allow-incomplete"])
            data = json.loads((out / "kit.json").read_text())
            self.assertTrue(any("narrowret _CGRegionIsEmpty" in m
                                for m in data["missing"]), data["missing"])
            self.assertFalse(any("wphelper.app" in m
                                 for m in data["missing"]), data["missing"])
            paths = {f["path"] for f in data["files"]}
            self.assertIn("scripts/wphelper.app/Contents/MacOS/wphelper", paths)

    def test_rendering_patch_has_55_entries(self):
        text = (REPO / "patches/hao-runtime-narrowret-rendering.patch").read_text()
        added = [line for line in text.splitlines()
                 if line.startswith('+    {"_')]
        self.assertEqual(len(added), 55)
        self.assertIn('_CGRegionIsEmpty', text)
        self.assertIn('_CGColorSpaceIsUncalibrated', text)


class ManifestTest(unittest.TestCase):
    def test_real_manifest_shape(self):
        data = fetch.load_manifest(REPO / "scripts" / "self-installer" / "inputs.json")
        names = {e["name"] for e in data["inputs"]}
        self.assertTrue({"ipsw_27_0", "installer", "kdk", "opencore_release"} <= names)
        for e in data["inputs"]:
            self.assertRegex(e["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(e["url"].startswith("https://"))


if __name__ == "__main__":
    unittest.main()
