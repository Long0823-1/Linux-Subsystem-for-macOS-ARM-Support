#!/usr/bin/env python3
"""Synthetic tests for recovery-install.sh --execute wiring and
pack-installer-image.py. No macOS, no disk writes: the hao assembly
entry is a stub that records its arguments.

Run: python3 -m unittest discover -s scripts/self-installer/tests
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pack = load("pack_installer", REPO / "scripts" / "pack-installer-image.py")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def make_kit(tmp, with_hao_kit=True):
    kit = Path(tmp) / "kit"
    (kit / "inputs").mkdir(parents=True)
    # kit Python tarball: python/bin/python3.12 stub delegating to python3
    pyroot = Path(tmp) / "pysrc" / "python" / "bin"
    pyroot.mkdir(parents=True)
    stub = pyroot / "python3.12"
    stub.write_text("#!/bin/sh\nexec python3 \"$@\"\n")
    stub.chmod(0o755)
    tar_path = kit / "inputs" / "cpython-3.12.14+20260924-x86_64-apple-darwin-install_only.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(Path(tmp) / "pysrc" / "python", arcname="python")
    # hao-patcher subset stub: patches.py that prints a plan
    pipe = kit / "hao-patcher" / "pipeline"
    (pipe / "sets").mkdir(parents=True)
    (pipe / "targets").mkdir(parents=True)
    (pipe / "patches.py").write_text(
        "import sys\nprint('post reims-vgpu-kexts reims_vgpu_guest_set')\n")
    (pipe / "sets" / "generic-reims.txt").write_text("reims-vgpu-kexts\n")
    (pipe / "targets" / "generic.json").write_text("{}\n")
    # prelinked KC set
    pre = kit / "self-built" / "prelinked"
    pre.mkdir(parents=True)
    files = {}
    for name in ("BootKernelExtensions.kc", "BootKernelExtensions.kc.elides",
                 "SystemKernelExtensions.kc"):
        data = (name * 10).encode()
        (pre / name).write_bytes(data)
        files[name] = sha256(data)
    manifest = {"key": "test", "files": files, "kernel_sha256": "0" * 64}
    (pre / "prelinked.json").write_text(json.dumps(manifest))
    if with_hao_kit:
        hk = kit / "hao-kit"
        (hk / "assembly-source").mkdir(parents=True)
        (hk / "py-x86_64" / "bin").mkdir(parents=True)
        (hk / "hooks" / "darwin27-kernel" / "prelinked").mkdir(parents=True)
        (hk / "post").mkdir(parents=True)
        (hk / "kit.json").write_text(json.dumps({"schema": 1}))
        py = hk / "py-x86_64" / "bin" / "python3.12"
        py.write_text("#!/bin/sh\nexec python3 \"$@\"\n"); py.chmod(0o755)
        ga = hk / "assembly-source" / "golden-assemble.sh"
        ga.write_text("#!/bin/sh\necho \"$@\" > \"$GG_TEST_RECORD\"\n")
        (hk / "hooks" / "darwin27-kernel" / "prelinked" / "prelinked.json").write_text(
            json.dumps(manifest))
    staged = [p for p in sorted(kit.rglob("*")) if p.is_file()]
    kit_json = {
        "format": 1, "golden_build": "26B131", "donor_build": "25G342",
        "profile": "generic+gpu-reims-vgpu", "complete": True, "missing": [],
        "files": [{"path": p.relative_to(kit).as_posix(),
                   "size": p.stat().st_size,
                   "sha256": sha256(p.read_bytes())} for p in staged],
    }
    (kit / "kit.json").write_text(json.dumps(kit_json))
    return kit


def run_recovery(kit, tmp, *extra):
    env = dict(os.environ, GG_RECOVERY_INSTALL_TEST="1",
               GG_TEST_RECORD=str(Path(tmp) / "record.txt"))
    return subprocess.run(
        ["sh", str(REPO / "scripts" / "recovery-install.sh"),
         "--kit", str(kit), *extra],
        capture_output=True, text=True, env=env)


class RecoveryExecuteTest(unittest.TestCase):
    def test_execute_reaches_golden_assemble_with_explicit_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            r = run_recovery(kit, tmp, "--target-disk", "disk2",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            record = (Path(tmp) / "record.txt").read_text()
            self.assertIn("--disk disk2 --confirm-disk disk2", record)
            self.assertIn("--no-cryptex-cache", record)
            self.assertIn("patch plan: 1 recipes", r.stdout)

    def test_execute_without_hao_kit_stops_rc3_before_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp, with_hao_kit=False)
            r = run_recovery(kit, tmp, "--target-disk", "disk2",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target")
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("hao relocatable kit is not staged", r.stderr)
            self.assertFalse((Path(tmp) / "record.txt").exists())

    def test_execute_never_guesses_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            r = run_recovery(kit, tmp, "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target")
            self.assertEqual(r.returncode, 2)
            r = run_recovery(kit, tmp, "--target-disk", "disk2s1",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target")
            self.assertEqual(r.returncode, 2)  # partition, not whole disk

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            r = run_recovery(kit, tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("dry run", r.stdout)


@unittest.skipUnless(shutil.which("mkfs.vfat") and shutil.which("mcopy"),
                     "needs dosfstools + mtools")
class PackTest(unittest.TestCase):
    def make_esp(self, tmp):
        esp = Path(tmp) / "esp"
        (esp / "EFI" / "OC").mkdir(parents=True)
        (esp / "EFI" / "BOOT").mkdir(parents=True)
        (esp / "EFI" / "OC" / "OpenCore.efi").write_bytes(b"OC" * 100)
        (esp / "EFI" / "OC" / "config.plist").write_text("<plist/>")
        (esp / "EFI" / "BOOT" / "BOOTX64.EFI").write_bytes(b"OC" * 100)
        return esp

    def test_pack_layout_and_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            esp = self.make_esp(tmp)
            out = Path(tmp) / "installer.img"
            rc = pack.main(["--kit", str(kit), "--out", str(out),
                            "--esp", str(esp), "--allow-missing-recovery"])
            self.assertEqual(rc, 0)
            data = out.read_bytes()[:512 * 34]
            self.assertEqual(data[512:520], b"EFI PART")
            names = []
            for i in range(3):
                entry = data[1024 + i * 128:1024 + (i + 1) * 128]
                names.append(entry[56:128].decode("utf-16-le").rstrip("\x00"))
            self.assertEqual(names, ["ESP", "GGRECOVERY", "GGKIT"])
            # kit partition is third; find its LBA from the GPT entry
            import struct
            first = struct.unpack_from("<Q", data, 1024 + 2 * 128 + 32)[0]
            listing = subprocess.run(
                ["mdir", "-i", f"{out}@@{first * 512}", "::"],
                capture_output=True, text=True).stdout
            self.assertIn("kit.json", listing)
            # refuse overwrite without --force
            self.assertEqual(pack.main(["--kit", str(kit), "--out", str(out),
                                        "--esp", str(esp),
                                        "--allow-missing-recovery"]), 2)

    def test_oversize_refused_then_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            (kit / "inputs" / "big.bin").write_bytes(b"x" * (2 * 1024**2))
            esp = self.make_esp(tmp)
            out = Path(tmp) / "installer.img"
            old_max, old_split = pack.FAT32_MAX, pack.SPLIT_SIZE
            pack.FAT32_MAX, pack.SPLIT_SIZE = 1024**2, 700 * 1024
            try:
                self.assertEqual(pack.main(
                    ["--kit", str(kit), "--out", str(out), "--esp", str(esp),
                     "--allow-missing-recovery"]), 2)
                self.assertEqual(pack.main(
                    ["--kit", str(kit), "--out", str(out), "--esp", str(esp),
                     "--allow-missing-recovery", "--split-oversize"]), 0)
            finally:
                pack.FAT32_MAX, pack.SPLIT_SIZE = old_max, old_split


if __name__ == "__main__":
    unittest.main()
