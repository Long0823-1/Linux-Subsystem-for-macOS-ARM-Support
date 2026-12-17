#!/usr/bin/env python3
"""Synthetic tests: registry format, clang shim, ld64.lld fetch,
guest toolchain assembly, installer, kit gate.

Run: python3 -m unittest discover -s scripts/arm64-app-identity/tests
"""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


registry = load("registry", HERE / "registry.py")
shim = load("clang_shim", HERE / "clang-shim.py")
fetch = load("fetch_lld", HERE / "fetch-ld64-lld.py")
builder = load("build_tc", HERE / "build-guest-toolchain.py")
kit = load("build_kit", REPO / "scripts" / "build-installer-kit.py")

ROW = {
    "stub_cdhash": "a" * 40, "reference_cdhash": "b" * 40,
    "arch": "arm64e",
    "executable_path": "/Applications/Example.app/Contents/MacOS/Example",
    "bundle_id": "com.example.app",
    "signing_identifier": "com.example.app",
    "team_id": "TEAMID1234",
    "entitlements_sha256": "c" * 64,
    "provisioning_profile_sha256": "-",
    "hao_runtime_commit": "d" * 40, "generation": "3",
}


class RegistryTest(unittest.TestCase):
    def test_round_trip_and_user_applications(self):
        line = registry.format_row(ROW)
        self.assertEqual(registry.parse_line(line), ROW)
        row = dict(ROW, executable_path=
                   "/Users/u/Applications/Example.app/Contents/PlugIns/"
                   "X.appex/Contents/MacOS/X")
        self.assertEqual(registry.parse_line(registry.format_row(row)), row)

    def test_dash_fields_accepted_like_preparer(self):
        row = dict(ROW, bundle_id="-", signing_identifier="-",
                   team_id="-", entitlements_sha256="-",
                   hao_runtime_commit="-")
        self.assertEqual(registry.parse_line(registry.format_row(row)), row)

    def test_rejects_bad_path_chain_duplicate(self):
        for path in ("/Applications/NotAnApp/Example",
                     "/tmp/Example.app/Contents/MacOS/Example",
                     "/Applications/../Example.app/Contents/MacOS/Example",
                     "Applications/Example.app/Contents/MacOS/Example"):
            with self.assertRaises(registry.RegistryError):
                registry.validate_row(dict(ROW, executable_path=path))
        text = registry.render_registry([ROW, ROW])
        with self.assertRaises(registry.RegistryError):
            registry.parse_registry(text)
        chained = dict(ROW, stub_cdhash="b" * 40,
                       reference_cdhash="e" * 40,
                       executable_path="/Applications/Other.app/Contents/MacOS/Other")
        with self.assertRaises(registry.RegistryError):
            registry.parse_registry(registry.render_registry([ROW, chained]))

    def test_atomic_write_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "hao-app-identities"
            registry.write_registry(str(p), [ROW])
            self.assertEqual(oct(p.stat().st_mode & 0o777), "0o644")
            self.assertEqual(registry.parse_registry(p.read_text()), [ROW])


class ClangShimTest(unittest.TestCase):
    def test_translate_hao_embed_invocation(self):
        argv = ["-arch", "x86_64", "-mmacosx-version-min=27.0",
                "front/stub.o", "-Lbuild", "-lhao", "-lhao_identity",
                "-lSystem", "-Wl,-weak_library,dep.tbd",
                "-Wl,-no_adhoc_codesign", "-Wl,-rpath,/usr/lib/hao",
                "-Wl,-headerpad,0x1000", "-Wl,-pagezero_size,0x100000000",
                "-Wl,-sectcreate,__TEXT,__hao_slice,sect0",
                "-Wl,-segprot,__FOO,rw,rw", "-o", "stub-relinked"]
        out = shim.translate(argv, "/tc")
        self.assertEqual(out[:6], ["-arch", "x86_64", "-platform_version",
                                   "macos", "27.0", "27.0"])
        self.assertIn("/tc/sdk/libSystem.tbd", out)
        self.assertIn("-weak_library", out)
        self.assertIn("-sectcreate", out)
        self.assertNotIn("-lSystem", out)
        self.assertFalse(any(a.startswith("-Wl,") for a in out))

    def test_refuses_unknown(self):
        with self.assertRaises(ValueError):
            shim.translate(["-arch", "arm64", "-mmacosx-version-min=27.0"],
                           "/tc")
        with self.assertRaises(ValueError):
            shim.translate(["-arch", "x86_64", "--sysroot=/x"], "/tc")


class FetchLldTest(unittest.TestCase):
    def test_extract_and_hash_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "LLVM-1-macOS-X64" / "bin"
            src.mkdir(parents=True)
            (src / "lld").write_bytes(b"fake-lld")
            tarball = Path(tmp) / "llvm.tar.xz"
            with tarfile.open(tarball, "w:xz") as tf:
                tf.add(src / "lld", arcname="LLVM-1-macOS-X64/bin/lld")
            digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
            out = Path(tmp) / "out"
            self.assertEqual(fetch.main(
                ["--tarball", str(tarball), "--sha256", "0" * 64,
                 "--out", str(out)]), 1)
            self.assertEqual(fetch.main(
                ["--tarball", str(tarball), "--sha256", digest,
                 "--out", str(out)]), 0)
            self.assertEqual((out / "ld64.lld").read_bytes(), b"fake-lld")


def fake_hao_tree(tmp, patched=True):
    hao = Path(tmp) / "hao-runtime"
    (hao / "src").mkdir(parents=True)
    (hao / "tools").mkdir()
    (hao / "src" / "idlist.c").write_text(
        "hao-app-identities" if patched else "old")
    for m in builder.EMBED_MODULES:
        (hao / "tools" / m).write_text(
            "--ld64-lld" if m == "hao-embed" and patched else "x")
    subprocess.run(["git", "init", "-q", str(hao)], check=True)
    subprocess.run(["git", "-C", str(hao), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(hao), "-c", "user.email=t@t",
                    "-c", "user.name=t", "commit", "-qm", "x"], check=True)
    build = Path(tmp) / "build"
    (build / "front").mkdir(parents=True)
    good = b"\0".join(s.encode() for s in kit.NARROWRET_REQUIRED) + \
        b"\0/Library/Application Support/LSM\0hao-app-identities\0"
    for rel in builder.BUILD_INPUTS:
        (build / rel).write_bytes(good)
    return hao, build


class ToolchainBuildTest(unittest.TestCase):
    def build_tc(self, tmp, **kw):
        if (Path(tmp) / "toolchain" / "toolchain.json").is_file():
            return 0, Path(tmp) / "toolchain", Path(tmp) / "hao-runtime"
        hao, build = fake_hao_tree(tmp, **kw)
        lld = Path(tmp) / "ld64.lld"; lld.write_bytes(b"lld")
        pytar = Path(tmp) / "python.tar.gz"
        pysrc = Path(tmp) / "pysrc" / "python" / "bin"
        pysrc.mkdir(parents=True)
        (pysrc / "python3").write_text("#!/bin/sh\n")
        with tarfile.open(pytar, "w:gz") as tf:
            tf.add(Path(tmp) / "pysrc" / "python", arcname="python")
        out = Path(tmp) / "toolchain"
        rc = builder.main(["--hao-runtime", str(hao), "--build", str(build),
                           "--ld64-lld", str(lld),
                           "--python-tarball", str(pytar),
                           "--nm", "true", "--out", str(out)])
        return rc, out, hao

    def test_assembles_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, hao = self.build_tc(tmp)
            self.assertEqual(rc, 0)
            manifest = json.loads((out / "toolchain.json").read_text())
            self.assertEqual(manifest["hao_runtime_commit"],
                             builder.git_head(hao))
            paths = {f["path"] for f in manifest["files"]}
            for rel in kit.ARM64_TOOLCHAIN_REQUIRED:
                if rel != "toolchain.json":
                    self.assertIn(rel, paths)
                    self.assertTrue((out / rel).is_file(), rel)

    def test_unpatched_checkout_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, _out, _hao = self.build_tc(tmp, patched=False)
            self.assertEqual(rc, 1)

    def test_commit_mismatch_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            hao, build = fake_hao_tree(tmp)
            lld = Path(tmp) / "ld64.lld"; lld.write_bytes(b"lld")
            pytar = Path(tmp) / "python.tar.gz"; pytar.write_bytes(b"py")
            rc = builder.main(["--hao-runtime", str(hao),
                               "--build", str(build),
                               "--ld64-lld", str(lld),
                               "--python-tarball", str(pytar),
                               "--hao-runtime-commit", "0" * 40,
                               "--out", str(Path(tmp) / "tc")])
            self.assertEqual(rc, 1)


class InstallTest(unittest.TestCase):
    def run_install(self, tmp, hao_present=True):
        rc, tc, _hao = ToolchainBuildTest().build_tc(tmp)
        assert rc == 0
        data, system = Path(tmp) / "data", Path(tmp) / "system"
        data.mkdir(exist_ok=True); system.mkdir(exist_ok=True)
        if hao_present:
            (system / "usr/libexec").mkdir(parents=True, exist_ok=True)
            (system / "usr/libexec/hao").write_text("hao")
        env = dict(os.environ, LSM_ARM64_TEST="1")
        r = subprocess.run(
            ["sh", str(HERE / "install-guest-toolchain.sh"),
             "--toolchain", str(tc), "--data-volume", str(data),
             "--system-volume", str(system), "--python", sys.executable],
            capture_output=True, text=True, env=env)
        return r, data

    def test_install_and_registry_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, data = self.run_install(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            lsm = data / "Library/Application Support/LSM"
            self.assertTrue((lsm / "arm64-toolchain/hao-embed").is_file())
            self.assertTrue((lsm / "hao-app-identities").is_file())
            self.assertEqual(
                oct((lsm / "hao-app-identities").stat().st_mode & 0o777),
                "0o644")
            (lsm / "hao-app-identities").write_text("existing\n")
            r, data = self.run_install(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((lsm / "hao-app-identities").read_text(),
                             "existing\n")

    def test_tahoe_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, data = self.run_install(tmp, hao_present=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("no-op", r.stdout)
            self.assertFalse((data / "Library").exists())


class KitGateTest(unittest.TestCase):
    def test_toolchain_commit_mismatch_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            _rc, tc, hao = ToolchainBuildTest().build_tc(tmp)
            inputs = Path(tmp) / "inputs"; inputs.mkdir()
            out = Path(tmp) / "kit"
            kit.main(["--inputs", str(inputs), "--out", str(out),
                      "--arm64-toolchain", str(tc),
                      "--hao-runtime-commit", "0" * 40,
                      "--allow-incomplete"])
            data = json.loads((out / "kit.json").read_text())
            self.assertTrue(any("arm64-toolchain hao-runtime commit" in m
                                for m in data["missing"]), data["missing"])
            self.assertEqual(data["arm64_toolchain"]["hao_runtime_commit"],
                             builder.git_head(hao))
            paths = {f["path"] for f in data["files"]}
            self.assertIn("arm64-toolchain/toolchain.json", paths)
            self.assertIn("scripts/install-guest-toolchain.sh", paths)

    def test_missing_toolchain_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"; inputs.mkdir()
            out = Path(tmp) / "kit"
            kit.main(["--inputs", str(inputs), "--out", str(out),
                      "--allow-incomplete"])
            data = json.loads((out / "kit.json").read_text())
            self.assertTrue(any("arm64-toolchain" in m
                                for m in data["missing"]), data["missing"])


if __name__ == "__main__":
    unittest.main()
