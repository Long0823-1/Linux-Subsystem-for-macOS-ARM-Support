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
    def test_overlay_plan_checks_staged_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "overlay-files/usr/lib/hao/libhao.dylib"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"new runtime")
            plan = {"format": 1, "steps": [{"files": [{
                "path": "usr/lib/hao/libhao.dylib",
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]}]}
            (root / "overlay-plan.json").write_text(json.dumps(plan))
            missing = []
            kit.check_overlay_plan(root, missing)
            self.assertEqual(missing, [])
            source.write_bytes(b"changed runtime")
            kit.check_overlay_plan(root, missing)
            self.assertTrue(any("hash mismatch" in item for item in missing))

    def test_overlay_plan_rejects_escape_and_missing_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = []
            kit.check_overlay_plan(root, missing)
            self.assertTrue(missing)
            (root / "overlay-plan.json").write_text(json.dumps({
                "format": 1, "steps": [{"files": [{"path": "../outside", "sha256": "0" * 64}]}]}))
            missing = []
            kit.check_overlay_plan(root, missing)
            self.assertTrue(any("invalid overlay path" in item for item in missing))


    def test_payload_manifest_checks_cross_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = root / "hooks/03-hao-runtime/inputs/hao_runtime"
            payload.mkdir(parents=True)
            build = payload / "build.json"
            build.write_bytes(b'{"libhao": "new"}')
            manifest = {"files": {
                "build.json": hashlib.sha256(build.read_bytes()).hexdigest()}}
            (payload / "payload-manifest.json").write_text(json.dumps(manifest))
            missing = []
            kit.check_hao_payload_manifests(root, missing)
            self.assertEqual(missing, [])
            build.write_bytes(b'{"libhao": "changed"}')
            kit.check_hao_payload_manifests(root, missing)
            self.assertTrue(any("payload-manifest hash mismatch" in item
                                and "build.json" in item for item in missing))

    def test_payload_manifest_missing_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = []
            kit.check_hao_payload_manifests(Path(tmp), missing)
            self.assertTrue(any("payload-manifest" in item for item in missing))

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


GOOD_LIBHAO = b"\0".join(
    s.encode() for s in kit.NARROWRET_REQUIRED) + b"\0" + b"\0".join(
    kit.APP_IDENTITY_MARKERS) + b"\0"
GOOD_CODEID = b"\0".join(kit.APP_IDENTITY_MARKERS) + b"\0"
FULL_EMBED = [
    {"path": "System/Library/CoreServices/iconservicesagent"},
    {"path": "System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"},
    {"path": "System/Library/CoreServices/WallpaperAgent.app/Contents/MacOS/WallpaperAgent"}]
CACHE_RECIPES = ("golden-gate-user-seed", "golden-gate-user-template",
                 "golden-gate-font-registry", "golden-gate-icon-caches")


class IconFixupGateTest(unittest.TestCase):
    def build(self, tmp, manifest_entries, cache_recipes=CACHE_RECIPES,
              optional_json=None, libhao_blobs=(GOOD_LIBHAO,), codeid_blobs=(GOOD_CODEID,),
              extra_args=(), reims_kexts=("Graft.kext",
                                          "ReimsGraphics.kext",
                                          "RgfxGate.kext")):
        inputs = Path(tmp) / "inputs"; inputs.mkdir()
        hk = Path(tmp) / "hao-kit"
        (hk / "assembly-source").mkdir(parents=True)
        (hk / "py-x86_64" / "bin").mkdir(parents=True)
        (hk / "hooks" / "01-hao-runtime" / "inputs" / "hao_runtime"
         / "embed").mkdir(parents=True)
        (hk / "hooks" / "01-darwin27-kernel" / "prelinked").mkdir(parents=True)
        (hk / "post").mkdir()
        for recipe in cache_recipes:
            (hk / "post" / recipe).write_text("x")
        if optional_json is not None:
            (hk / "optional.json").write_text(optional_json)
        for i, blob in enumerate(codeid_blobs):
            d = hk / "hooks" / f"0{i}-golden-gate-userspace" / "inputs" \
                / "codeid_carrier"
            d.mkdir(parents=True, exist_ok=True)
            (d / "libhao_codeid.a").write_bytes(blob)
        for i, blob in enumerate(libhao_blobs):
            d = hk / "hooks" / f"0{i}-hao-runtime" / "inputs" / "hao_runtime" \
                / "root" / "usr" / "lib" / "hao"
            d.mkdir(parents=True, exist_ok=True)
            (d / "libhao.dylib").write_bytes(blob)
        if reims_kexts is not None:
            # Real hao-kit shape: the reims-vgpu post recipe stages
            # the guest set, the hao-opencore recipe validates its
            # config against config-reasons/kext-provenance -- which
            # are generated WITHOUT the reims entries.
            guest_set = (hk / "post" / "11-reims-vgpu-kexts" / "inputs"
                         / "reims_vgpu_guest_set")
            for name in reims_kexts:
                exe = guest_set / name / "Contents" / "MacOS" / name[:-5]
                exe.parent.mkdir(parents=True)
                exe.write_bytes(b"exe-" + name.encode())
                (guest_set / name / "Contents" / "Info.plist") \
                    .write_text("<plist/>")
            src = hk / "post" / "12-hao-opencore" / "src"
            src.mkdir(parents=True)
            (src / "config-reasons.json").write_text(
                json.dumps({"kext:Lilu.kext": "generic"}))
            (src / "kext-provenance.json").write_text(
                json.dumps({"Lilu.kext": {"kind": "prebuilt"}}))
        (hk / "kit.json").write_text("{}")
        overlay = hk / "overlay-files" / "usr/share/test-overlay"
        overlay.parent.mkdir(parents=True)
        overlay.write_bytes(b"synthetic overlay")
        (hk / "overlay-plan.json").write_text(json.dumps({
            "format": 1, "steps": [{"files": [{
                "path": "usr/share/test-overlay",
                "sha256": hashlib.sha256(overlay.read_bytes()).hexdigest()
            }]}]}))
        (hk / "assembly-source" / "golden-assemble.sh").write_text("#!/bin/sh\n")
        (hk / "py-x86_64" / "bin" / "python3.12").write_text("x")
        (hk / "hooks" / "01-darwin27-kernel" / "prelinked"
         / "prelinked.json").write_text("{}")
        (hk / "hooks" / "01-hao-runtime" / "inputs" / "hao_runtime"
         / "embed" / "manifest.json").write_text(
            json.dumps({"files": manifest_entries}))
        out = Path(tmp) / "kit"
        kit.main(["--inputs", str(inputs), "--out", str(out),
                  "--hao-kit", str(hk), "--allow-incomplete", *extra_args])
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


class OptionalCacheGateTest(unittest.TestCase):
    build = IconFixupGateTest.build
    def test_cache_skipped_is_recorded_not_gating(self):
        # Current hao-kit shape: no post/ cache recipes, optional.json
        # lists all four skipped. Must not appear in missing; must be
        # recorded in kit.json optional_cache with the reason. Other
        # gates (inputs etc.) still decide complete.
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(
                tmp, FULL_EMBED, cache_recipes=(),
                optional_json=json.dumps({"skipped": list(CACHE_RECIPES)}))
            self.assertFalse(any("cache" in m or "optional" in m
                                 for m in data["missing"]), data["missing"])
            oc = data["optional_cache"]
            self.assertEqual(sorted(oc["skipped"]), sorted(CACHE_RECIPES))
            self.assertEqual(sorted(oc["post_recipes_absent"]),
                             sorted(CACHE_RECIPES))
            self.assertEqual(oc["post_recipes_present"], [])
            self.assertEqual(sorted(oc["optional_json_skipped"]),
                             sorted(CACHE_RECIPES))
            self.assertIn("docs/status.md", oc["reason"])
            self.assertIn("advisory", oc["gate"])
            # complete is still decided by the other gates
            self.assertFalse(data["complete"])
            self.assertTrue(data["missing"])

    def test_cache_skipped_dict_shape_is_recorded_not_gating(self):
        # Real hao-kit optional.json: skipped is a dict
        # {recipe: {"group": ..., "reason": ...}}, not a list.
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(
                tmp, FULL_EMBED, cache_recipes=(),
                optional_json=json.dumps({
                    "ran": {}, "skip_optional": [],
                    "skipped": {name: {"group": "caches",
                                       "reason": "row absent"}
                                for name in CACHE_RECIPES}}))
            self.assertFalse(any("cache" in m or "optional" in m
                                 for m in data["missing"]), data["missing"])
            oc = data["optional_cache"]
            self.assertEqual(sorted(oc["skipped"]), sorted(CACHE_RECIPES))
            self.assertEqual(sorted(oc["optional_json_skipped"]),
                             sorted(CACHE_RECIPES))
        # An unknown recipe in dict shape still gates.
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(
                tmp, FULL_EMBED, cache_recipes=(),
                optional_json=json.dumps({"skipped": {
                    "golden-gate-icon-caches": {"group": "caches"},
                    "some-other-recipe": {"group": "other"}}}))
            self.assertTrue(any("some-other-recipe" in m
                                for m in data["missing"]), data["missing"])
            self.assertFalse(any("icon-caches" in m
                                 for m in data["missing"]), data["missing"])

    def test_cache_present_records_no_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED,
                              optional_json=json.dumps({"skipped": []}))
            self.assertEqual(data["optional_cache"]["skipped"], [])
            self.assertEqual(
                sorted(data["optional_cache"]["post_recipes_present"]),
                sorted(CACHE_RECIPES))

    def test_unknown_skipped_recipe_still_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(
                tmp, FULL_EMBED, cache_recipes=(),
                optional_json=json.dumps(
                    {"skipped": ["golden-gate-icon-caches",
                                 "some-other-recipe"]}))
            self.assertTrue(any("some-other-recipe" in m
                                for m in data["missing"]), data["missing"])
            self.assertFalse(any("icon-caches" in m
                                 for m in data["missing"]), data["missing"])

    def test_unreadable_optional_json_still_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED, optional_json="{not json")
            self.assertTrue(any("optional.json unreadable" in m
                                for m in data["missing"]), data["missing"])
            self.assertEqual(data["optional_cache"]["optional_json_skipped"],
                             "<unreadable>")

    def test_hao_kit_libhao_narrowret_gates_without_artifacts(self):
        # Recovery-only bypass closed: no --artifacts libhao at all,
        # the hao-kit copy is inspected instead.
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED,
                              libhao_blobs=(b"_ISProcessIsRoot\0",),
                              extra_args=("--recovery-only",))
            self.assertTrue(any("hao-kit" in m and "narrowret" in m
                                for m in data["missing"]), data["missing"])
            self.assertTrue(data["libhao_narrowret_checked"])
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED,
                              extra_args=("--recovery-only",))
            self.assertFalse(any("narrowret" in m
                                 for m in data["missing"]), data["missing"])
            self.assertTrue(any(p.startswith("hao-kit/")
                                for p in data["libhao_narrowret_checked"]))

    def test_absent_hao_kit_libhao_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED, libhao_blobs=(),
                              extra_args=("--recovery-only",))
            self.assertTrue(any("libhao.dylib" in m and "unverified" in m
                                for m in data["missing"]), data["missing"])

    def test_absent_or_stale_codeid_carrier_gates(self):
        # The bridge lives in the carrier, not the payload: a kit
        # with a patched libhao but no/stale carrier must not look
        # complete.
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED, codeid_blobs=(),
                              extra_args=("--recovery-only",))
            self.assertTrue(any("libhao_codeid.a" in m
                                and "unverified" in m
                                for m in data["missing"]), data["missing"])
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED, codeid_blobs=(b"old\0",),
                              extra_args=("--recovery-only",))
            self.assertTrue(any("libhao_codeid.a" in m
                                and "app-identity" in m
                                for m in data["missing"]), data["missing"])
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED,
                              extra_args=("--recovery-only",))
            self.assertFalse(any("libhao_codeid.a" in m
                                 for m in data["missing"]), data["missing"])

    def test_every_libhao_copy_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED,
                              libhao_blobs=(GOOD_LIBHAO, b"old\0"))
            bad = [m for m in data["missing"] if "narrowret" in m]
            self.assertTrue(bad, data["missing"])
            self.assertTrue(all("01-hao-runtime" in m for m in bad), bad)
            self.assertEqual(len(data["libhao_narrowret_checked"]), 3)


class ReimsKextReasonsTest(unittest.TestCase):
    build = IconFixupGateTest.build

    def test_reims_entries_recorded_in_staged_copy_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            # --link: staged JSONs start as hardlinks into the
            # source hao-kit; patching must not modify the source.
            data = self.build(tmp, FULL_EMBED, extra_args=("--link",))
            self.assertEqual(sorted(data["reims_kext_reasons"]),
                             ["Graft.kext", "ReimsGraphics.kext",
                              "RgfxGate.kext"])
            self.assertFalse(any("reims-vgpu kext" in m
                                 for m in data["missing"]),
                             data["missing"])
            src = (Path(tmp) / "kit" / "hao-kit" / "post"
                   / "12-hao-opencore" / "src")
            reasons = json.loads((src / "config-reasons.json")
                                 .read_text())
            prov = json.loads((src / "kext-provenance.json")
                              .read_text())
            self.assertEqual(reasons["kext:Lilu.kext"], "generic")
            for name in ("Graft.kext", "ReimsGraphics.kext",
                         "RgfxGate.kext"):
                self.assertIn("reims-vgpu", reasons[f"kext:{name}"])
                entry = prov[name]
                self.assertEqual(entry["kind"], "reims-vgpu-prebuilt")
                exe = f"Contents/MacOS/{name[:-5]}"
                self.assertEqual(
                    entry["files"][exe],
                    hashlib.sha256(b"exe-" + name.encode()).hexdigest())
                self.assertIn("Contents/Info.plist", entry["files"])
            # Source hao-kit untouched despite --link.
            orig = (Path(tmp) / "hao-kit" / "post"
                    / "12-hao-opencore" / "src")
            self.assertNotIn(
                "kext:Graft.kext",
                json.loads((orig / "config-reasons.json").read_text()))
            self.assertNotIn(
                "Graft.kext",
                json.loads((orig / "kext-provenance.json").read_text()))

    def test_unknown_reims_kext_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(
                tmp, FULL_EMBED,
                reims_kexts=("Graft.kext", "Mystery.kext"))
            self.assertTrue(any("Mystery.kext" in m
                                for m in data["missing"]),
                            data["missing"])
            self.assertEqual(data["reims_kext_reasons"], ["Graft.kext"])

    def test_missing_reims_recipe_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.build(tmp, FULL_EMBED, reims_kexts=None)
            self.assertTrue(any("reims-vgpu kext reasons" in m
                                for m in data["missing"]),
                            data["missing"])
            self.assertEqual(data["reims_kext_reasons"], [])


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

    def test_export_trie_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-export-trie-empty-edge.patch").read_text()
        self.assertIn("hao-export-trie-empty-edge", text)
        self.assertIn("export_trie_terminal", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao without the fix")
            kit.check_libhao_export_trie(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("export-trie", missing[0])
            missing = []
            libhao.write_bytes(b"xx hao-export-trie-empty-edge yy")
            kit.check_libhao_export_trie(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_vlc_electron_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-vlc-electron-homebrew.patch").read_text()
        self.assertIn("hao-app-launch-args", text)
        self.assertIn("__objc_empty_vtable", text)
        self.assertIn("0x12340300", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao hao-export-trie-empty-edge")
            kit.check_libhao_vlc_electron(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 2)
            self.assertTrue(all("VLC/Electron" in m for m in missing))
            missing = []
            libhao.write_bytes(b"hao-app-launch-args __objc_empty_vtable")
            kit.check_libhao_vlc_electron(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_videotoolbox_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-videotoolbox-callback.patch").read_text()
        self.assertIn("VTDecompressionOutputCallbackRecord", text)
        self.assertIn("_VTDecompressionSessionCreate", text)
        self.assertIn("v^v^viI^v{?=qiIq}{?=qiIq}", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao hao-app-launch-args")
            kit.check_libhao_videotoolbox(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("VideoToolbox", missing[0])
            missing = []
            libhao.write_bytes(b"xx VTDecompressionOutputCallbackRecord yy")
            kit.check_libhao_videotoolbox(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_bare_dlopen_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-bare-dlopen-runpath.patch").read_text()
        self.assertIn("hao-bare-dlopen-runpath", text)
        self.assertIn("libobs-opengl.dylib", text)
        self.assertIn("for_each_candidate(caller, resolved", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao VTDecompressionOutputCallbackRecord")
            kit.check_libhao_bare_dlopen(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("bare-name dlopen", missing[0])
            missing = []
            libhao.write_bytes(b"xx hao-bare-dlopen-runpath yy")
            kit.check_libhao_bare_dlopen(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_image_slide_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-image-16k-slide.patch").read_text()
        self.assertIn("hao-image-16k-slide", text)
        self.assertIn("reserve_pie", text)
        self.assertIn("im->slide & 0x3fff", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao hao-bare-dlopen-runpath")
            kit.check_libhao_image_slide(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("16 KiB image slide", missing[0])
            missing = []
            libhao.write_bytes(b"xx hao-image-16k-slide yy")
            kit.check_libhao_image_slide(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_probe_mask_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-probe-mask-query.patch").read_text()
        self.assertIn("hao-probe-mask-query", text)
        self.assertIn("__pthread_sigmask", text)
        self.assertIn("probe_cache_valid", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao hao-image-16k-slide")
            kit.check_libhao_probe_mask(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("probe mask query", missing[0])
            missing = []
            libhao.write_bytes(b"xx hao-probe-mask-query yy")
            kit.check_libhao_probe_mask(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_gl_stackargs_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-gl-stackargs.patch").read_text()
        self.assertIn("_glBlitFramebuffer", text)
        self.assertIn("viiiiiiiiII", text)
        self.assertIn("_glCopyImageSubData", text)
        self.assertIn("vIIiiiiIIiiiiiii", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao hao-probe-mask-query")
            kit.check_libhao_gl_stackargs(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("OpenGL stackargs", missing[0])
            missing = []
            libhao.write_bytes(b"xx _glBlitFramebuffer yy")
            kit.check_libhao_gl_stackargs(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

    def test_generated_code_gate_and_patch(self):
        text = (REPO / "patches/hao-runtime-generated-code-interp.patch").read_text()
        self.assertIn("hao-generated-code-interp", text)
        self.assertIn("hao_guest_exec_range", text)
        self.assertIn("generated code exec PASS", text)
        with tempfile.TemporaryDirectory() as tmp:
            libhao = Path(tmp) / "libhao.dylib"
            missing = []
            libhao.write_bytes(b"old libhao _glBlitFramebuffer")
            kit.check_libhao_generated_code(libhao, "test libhao", missing)
            self.assertEqual(len(missing), 1)
            self.assertIn("generated-code interpretation", missing[0])
            missing = []
            libhao.write_bytes(b"xx hao-generated-code-interp yy")
            kit.check_libhao_generated_code(libhao, "test libhao", missing)
            self.assertEqual(missing, [])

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
