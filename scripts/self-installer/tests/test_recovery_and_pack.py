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
import plistlib
import shutil
import struct
import sys
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class MaterializeKitTests(unittest.TestCase):
    def test_reuses_verified_parts_and_rejoins_when_absent(self):
        script = (REPO / "scripts/recovery-install.sh").read_text()
        block = script.split('"$PYBIN" -u - "$HAOKIT" "$WORK/hao-kit-local"', 1)[1]
        block = block.split("<<'PYEOF'\n", 1)[1].split("\nPYEOF", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, dst, verified = root / "source", root / "local", root / "joined"
            src.mkdir(); verified.mkdir()
            (src / "ordinary").write_bytes(b"ordinary")
            (src / "a.part000").write_bytes(b"old")
            (verified / "a").write_bytes(b"verified")
            (src / "b.part000").write_bytes(b"one")
            (src / "b.part001").write_bytes(b"two")
            subprocess.run([sys.executable, "-c", block, str(src), str(dst), str(verified)],
                           check=True, capture_output=True)
            self.assertEqual((dst / "ordinary").read_bytes(), b"ordinary")
            self.assertEqual((dst / "a").read_bytes(), b"verified")
            self.assertEqual((dst / "b").read_bytes(), b"onetwo")
            self.assertFalse(list(dst.glob("*.part*")))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pack = load("pack_installer", REPO / "scripts" / "pack-installer-image.py")
fixup = load("fixup_agent", REPO / "scripts" / "icon-cache" / "fixup-iconservicesagent.py")
dock_fixup = load("fixup_dock", REPO / "scripts" / "wallpaper" / "fixup-dock.py")
wallpaper_fixup = load("fixup_wallpaperagent",
                       REPO / "scripts" / "wallpaper" / "fixup-wallpaperagent.py")
kitbuild = load("build_kit", REPO / "scripts" / "build-installer-kit.py")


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
    (kit / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "icon-cache" / "fixup-iconservicesagent.py",
                kit / "scripts" / "fixup-iconservicesagent.py")
    for name in ("fixup-dock.py", "fixup-wallpaperagent.py",
                 "local.wphelper.plist"):
        shutil.copy(REPO / "scripts" / "wallpaper" / name,
                    kit / "scripts" / name)
    helper = kit / "scripts" / "wphelper.app" / "Contents" / "MacOS"
    helper.mkdir(parents=True)
    (helper / "wphelper").write_text("#!/bin/sh\nexit 0\n")
    (helper / "wphelper").chmod(0o755)
    shutil.copy(REPO / "scripts" / "wallpaper" / "wphelper-Info.plist",
                kit / "scripts" / "wphelper.app" / "Contents" / "Info.plist")
    # arm64-app guest toolchain (minimal synthetic) + installer
    tc = kit / "arm64-toolchain"
    (tc / "bin").mkdir(parents=True)
    (tc / "build" / "front").mkdir(parents=True)
    tc_files = []
    for rel in ("hao-embed", "bin/ld64.lld", "bin/lld", "bin/clang",
                "build/hao-stub", "build/front/stub.o"):
        p = tc / rel
        p.write_text("synthetic " + rel + "\n"); p.chmod(0o755)
        tc_files.append({"path": rel, "size": p.stat().st_size,
                         "sha256": sha256(p.read_bytes())})
    (tc / "toolchain.json").write_text(json.dumps({
        "format": 1, "hao_runtime_commit": "d" * 40, "files": tc_files}))
    shutil.copy(REPO / "scripts" / "arm64-app-identity"
                / "install-guest-toolchain.sh",
                kit / "scripts" / "install-guest-toolchain.sh")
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


def run_recovery(kit, tmp, *extra, **env_extra):
    env = dict(os.environ, GG_RECOVERY_INSTALL_TEST="1",
               LSM_ARM64_TEST="1",
               GG_TEST_RECORD=str(Path(tmp) / "record.txt"),
               **mock_env(tmp), **env_extra)
    return subprocess.run(
        ["sh", str(REPO / "scripts" / "recovery-install.sh"),
         "--kit", str(kit), *extra],
        capture_output=True, text=True, env=env)


class RecoveryExecuteTest(unittest.TestCase):
    def test_missing_arm_toolchain_rejected_before_hashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            (kit / "arm64-toolchain/toolchain.json").unlink()
            r = run_recovery(kit, tmp, "--target-disk", "disk2",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target")
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("Stopping before any write", r.stderr)
            self.assertNotIn("kit check:", r.stdout)
            self.assertFalse((Path(tmp) / "record.txt").exists())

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
            # ESP fixup still applied, agent patched + blessed
            with open(Path(tmp) / "esp/EFI/OC/config.plist", "rb") as fh:
                cfg = plistlib.load(fh)
            self.assertEqual([e["Enabled"] for e in cfg["Kernel"]["Add"]],
                             [False, False])
            self.assertTrue(cfg["Kernel"]["Emulate"]["DummyPowerManagement"])
            agent = (Path(tmp) / "work/system-rw/System/Library/CoreServices"
                     / "iconservicesagent").read_bytes()
            for _cpu, _sub, payload in fixup.fat_slices(agent)[:2]:
                self.assertIn(fixup.TBZ, payload)
            dock = (Path(tmp) / "work/system-rw/System/Library/CoreServices"
                    / "Dock.app/Contents/MacOS/Dock").read_bytes()
            self.assertIn(dock_fixup.SITES[0][1], dock)
            wallpaper = (Path(tmp) / "work/system-rw/System/Library/CoreServices"
                         / "WallpaperAgent.app/Contents/MacOS/WallpaperAgent").read_bytes()
            self.assertIn(wallpaper_fixup.SITES[0][1], wallpaper)
            self.assertIn(wallpaper_fixup.REBUILD_SITES[0][1], wallpaper)
            data = Path(tmp) / "work/data-rw"
            self.assertTrue((data / "Library/Application Support/LSM"
                             / "wphelper.app/Contents/MacOS/wphelper").is_file())
            self.assertTrue((data / "Library/LaunchAgents"
                             / "local.wphelper.plist").is_file())
            lsm_dir = data / "Library/Application Support/LSM"
            self.assertTrue((lsm_dir / "arm64-toolchain" / "hao-embed").is_file())
            self.assertTrue((lsm_dir / "hao-app-identities").is_file())
            self.assertTrue((lsm_dir / "arm64-identity-policy.json").is_file())
            self.assertTrue((Path(tmp) / "work/system-rw/usr/lib/hao"
                             / "aot.bak-narrowret-20261211/stale").is_file())
            self.assertEqual(list((Path(tmp) / "work/system-rw/usr/lib/hao/aot").iterdir()), [])
            self.assertTrue((data / "private/var/db/hao.bak-narrowret-20261211/stale").is_file())
            self.assertEqual(list((data / "private/var/db/hao").iterdir()), [])
            tools = (Path(tmp) / "tools.log").read_text()
            self.assertIn("mount -o nobrowse -t apfs /dev/disk3s1", tools)
            self.assertIn("mount -o nobrowse -t apfs /dev/disk3s2", tools)
            self.assertIn("--create-snapshot", tools)
            self.assertIn("wallpaper/icon fixups: patched binaries + helper blessed", r.stdout)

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

    def test_missing_fixup_stops_before_assembly(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            r = run_recovery(kit, tmp, "--target-disk", "disk2",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target",
                             GG_ICON_FIXUP="/nonexistent/fixup.py")
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("Stopping before any write", r.stderr)
            self.assertFalse((Path(tmp) / "record.txt").exists())

    def test_bless_failure_stops_but_keeps_esp_fixup(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            r = run_recovery(kit, tmp, "--target-disk", "disk2",
                             "--work", str(Path(tmp) / "work"),
                             "--execute", "--i-understand-this-erases-the-target",
                             GG_TEST_BLESS_FAIL="1")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("no new snapshot was blessed", r.stderr)
            with open(Path(tmp) / "esp/EFI/OC/config.plist", "rb") as fh:
                cfg = plistlib.load(fh)
            self.assertEqual([e["Enabled"] for e in cfg["Kernel"]["Add"]],
                             [False, False])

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
        # fixup_esp_config plistlib-loads this and setdefaults into it;
        # a bare "<plist/>" loads as None, so write a real empty dict.
        (esp / "EFI" / "OC" / "config.plist").write_bytes(plistlib.dumps({}))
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

    def test_install_to_publishes_canonical_image_and_sidecar(self):
        # Regression: a kit rebuilt into a work directory left the
        # canonical <root>/goldengate/installer.img missing, so the
        # Manager/lsmd preflight failed although a current image
        # existed elsewhere. --install-to must publish image+sidecar
        # together and drop a stale installer-fresh.img.
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            esp = self.make_esp(tmp)
            root = Path(tmp) / "lsm-root"
            gg = root / "goldengate"
            gg.mkdir(parents=True)
            (gg / "installer-fresh.img").write_bytes(b"stale")
            (gg / "installer-fresh.img.kit.json").write_text("{}")
            argv = ["--kit", str(kit), "--install-to", str(root),
                    "--esp", str(esp), "--allow-missing-recovery"]
            # kit.json without hao_runtime_commit: refuse before
            # packing, publish nothing (LSM would reject the kit).
            self.assertEqual(pack.main(argv), 2)
            self.assertFalse((gg / "installer.img").exists())
            kit_json = json.loads((kit / "kit.json").read_text())
            kit_json["hao_runtime_commit"] = "a" * 40
            kit_json["arm64_toolchain"] = {"hao_runtime_commit": "a" * 40}
            (kit / "kit.json").write_text(json.dumps(kit_json))
            self.assertEqual(pack.main(argv), 0)
            dest = gg / "installer.img"
            self.assertEqual(dest.read_bytes()[512:520], b"EFI PART")
            sidecar = json.loads(
                (gg / "installer.img.kit.json").read_text())
            self.assertEqual(sidecar["kit_protocol"], 3)
            self.assertIs(sidecar["account_before_unmount"], True)
            self.assertEqual(sidecar["image_size"], dest.stat().st_size)
            self.assertEqual(sidecar["image_mtime"],
                             int(dest.stat().st_mtime))
            self.assertEqual(sidecar["hao_runtime_commit"], "a" * 40)
            self.assertEqual(sidecar["hao_embed_toolchain_commit"],
                             "a" * 40)
            for name in ("recovery-install.sh", "gg-run.sh"):
                key = name.replace("-", "_").replace(".", "_") + "_sha256"
                self.assertEqual(
                    sidecar[key],
                    sha256((REPO / "scripts" / name).read_bytes()))
            self.assertFalse((gg / "installer-fresh.img").exists())
            self.assertFalse(
                (gg / "installer-fresh.img.kit.json").exists())
            self.assertEqual(list(gg.glob(".installer.img.pack-*")), [])
            # Republishing over the canonical image needs --force.
            self.assertEqual(pack.main(argv), 2)
            self.assertEqual(pack.main(argv + ["--force"]), 0)

    def test_sparse_copy_preserves_bytes_and_holes(self):
        import io
        # Zero gap large enough that block allocation accounting
        # (ext4 delayed alloc etc.) cannot mask the holes.
        data = b"A" * 100 + b"\x00" * (1024 * 1024) + b"B" * 50 + b"\x00" * 4096
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "img"
            with open(out, "wb") as f:
                f.truncate(len(data) + 1024)
                f.seek(1024)
                pack.sparse_copy(io.BytesIO(data), f, block=4096)
            raw = out.read_bytes()
            self.assertEqual(raw[:1024], b"\x00" * 1024)
            self.assertEqual(raw[1024:], data)
            self.assertLess(out.stat().st_blocks * 512, len(data))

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

    def test_split_parts_unlinked_after_mcopy(self):
        # Staging chunks must not accumulate beside kit.img through
        # final assembly: by the time split-manifest.json is copied
        # (after every part), no part file may remain in the temp dir.
        with tempfile.TemporaryDirectory() as tmp:
            kit = make_kit(tmp)
            (kit / "inputs" / "big.bin").write_bytes(b"x" * (2 * 1024**2))
            esp = self.make_esp(tmp)
            out = Path(tmp) / "installer.img"
            old_max, old_split = pack.FAT32_MAX, pack.SPLIT_SIZE
            pack.FAT32_MAX, pack.SPLIT_SIZE = 1024**2, 700 * 1024
            real_mcopy = pack.mcopy
            parts_at_manifest = []

            def recording_mcopy(part_img, src, dst):
                if dst == "split-manifest.json":
                    parts_at_manifest.append(
                        sorted(p.name for p in Path(src).parent.glob("part*")))
                return real_mcopy(part_img, src, dst)

            pack.mcopy = recording_mcopy
            try:
                self.assertEqual(pack.main(
                    ["--kit", str(kit), "--out", str(out), "--esp", str(esp),
                     "--allow-missing-recovery", "--split-oversize"]), 0)
            finally:
                pack.mcopy = real_mcopy
                pack.FAT32_MAX, pack.SPLIT_SIZE = old_max, old_split
            self.assertEqual(parts_at_manifest, [[]])


if __name__ == "__main__":
    unittest.main()


# --- synthetic iconservicesagent + mock Recovery tools -------------------
# Thin Mach-O slices with a real-enough CodeDirectory (SHA-256, page
# hashes, entitlements blob) for fixup-iconservicesagent.py, and a mock
# codesign that re-signs the same way (identifier/entitlements/runtime
# from its arguments). No macOS tools involved.

ENTS = b'<?xml version="1.0"?><plist><dict/></plist>'


def cd_blob(slice_bytes, dataoff, identifier, flags, ents, n_special=3):
    ident = identifier.encode() + b"\0"
    page, limit = 4096, dataoff
    n_code = (limit + page - 1) // page
    hash_size = 32
    header = 88  # CodeDirectory v0x20400-ish fixed part used by the parser
    hash_off = header + len(ident) + n_special * hash_size
    cd_len = hash_off + n_code * hash_size
    cd = bytearray(cd_len)
    struct.pack_into(">IIIIII", cd, 0, 0xFADE0C02, cd_len, 0x20400, flags,
                     hash_off, header)
    struct.pack_into(">III", cd, 24, n_special, n_code, limit)
    cd[36], cd[37], cd[39] = hash_size, 2, 12
    cd[header:header + len(ident)] = ident
    for i in range(n_code):
        chunk = slice_bytes[i * page:min((i + 1) * page, limit)]
        cd[hash_off + i * hash_size:hash_off + (i + 1) * hash_size] = \
            hashlib.sha256(chunk).digest()
    blobs = [(0, bytes(cd))]
    if ents is not None:
        blobs.append((5, struct.pack(">II", 0xFADE7171, 8 + len(ents)) + ents))
    total = 12 + 8 * len(blobs) + sum(len(b) for _, b in blobs)
    out = bytearray(struct.pack(">III", 0xFADE0CC0, total, len(blobs)))
    off = 12 + 8 * len(blobs)
    for kind, blob in blobs:
        out += struct.pack(">II", kind, off)
        off += len(blob)
    for _kind, blob in blobs:
        out += blob
    return bytes(out)


def thin_slice(cpu, sub, identifier, flags, body=b"", section_name=None,
               section_data=b""):
    """One signed thin slice; body lands at offset 0x400."""
    ncmds = 3
    sizeofcmds = 24 + 72 + 80 + 16
    dataoff = 0x3C00
    mo = bytearray(0x4000)
    struct.pack_into("<IIIIIIII", mo, 0, 0xFEEDFACF, cpu, sub, 2, ncmds,
                     sizeofcmds, 0, 0)
    at = 32
    struct.pack_into("<II", mo, at, 0x1B, 24)
    mo[at + 8:at + 24] = hashlib.md5(identifier.encode() + bytes([sub])).digest()
    at += 24
    struct.pack_into("<II", mo, at, 0x19, 72 + 80)
    mo[at + 8:at + 24] = b"__TEXT".ljust(16, b"\0")
    struct.pack_into("<I", mo, at + 64, 1)
    s = at + 72
    mo[s:s + 16] = (section_name or b"__text").ljust(16, b"\0")
    mo[s + 16:s + 32] = b"__TEXT".ljust(16, b"\0")
    struct.pack_into("<Q", mo, s + 40, len(section_data))
    struct.pack_into("<I", mo, s + 48, 0x800)
    mo[0x800:0x800 + len(section_data)] = section_data
    at += 72 + 80
    struct.pack_into("<IIII", mo, at, 0x1D, 16, dataoff, 0)
    mo[0x400:0x400 + len(body)] = body
    blob = cd_blob(bytes(mo), dataoff, identifier, flags, ENTS)
    struct.pack_into("<I", mo, at + 12, len(blob))
    mo[dataoff:dataoff + len(blob)] = blob
    return bytes(mo[:dataoff + len(blob)])


def synthetic_agent():
    body = fixup.CBZ + b"\0" * 8 + fixup.CMP
    arm = thin_slice(fixup.CPU_ARM64, 0, "com.apple.iconservicesagent",
                     0x4000000, body)          # platform binary
    arm64e = thin_slice(fixup.CPU_ARM64, 2, "com.apple.iconservicesagent",
                        0x4000000, body)
    record = fixup.slice_record(fixup.signature(arm64e))
    stub = thin_slice(fixup.CPU_X86_64, 3, "com.apple.iconservicesagent",
                      fixup.CS_ADHOC | fixup.CS_RUNTIME,
                      section_name=b"__hao_slice", section_data=record)
    stub = fixup.set_uuid(stub, fixup.stub_uuid(arm64e, stub))
    # LC_UUID is outside the signed limit? No: re-sign the stub bytes
    # with the mock's own cd builder so page hashes stay valid.
    dataoff = struct.unpack_from("<I", stub, 32 + 24 + 152 + 8)[0]
    blob = cd_blob(stub, dataoff, "com.apple.iconservicesagent",
                   fixup.CS_ADHOC | fixup.CS_RUNTIME, ENTS)
    stub = stub[:dataoff] + blob
    return fixup.fat_build([(fixup.CPU_ARM64, 0, arm),
                            (fixup.CPU_ARM64, 2, arm64e),
                            (fixup.CPU_X86_64, 3, stub)])


def synthetic_binary(identifier, body0, body1):
    arm = thin_slice(fixup.CPU_ARM64, 0, identifier, 0x4000000, body0)
    arm64e = thin_slice(fixup.CPU_ARM64, 2, identifier, 0x4000000, body1)
    record = fixup.slice_record(fixup.signature(arm64e))
    stub = thin_slice(fixup.CPU_X86_64, 3, identifier,
                      fixup.CS_ADHOC | fixup.CS_RUNTIME,
                      section_name=b"__hao_slice", section_data=record)
    stub = fixup.set_uuid(stub, fixup.stub_uuid(arm64e, stub))
    dataoff = struct.unpack_from("<I", stub, 32 + 24 + 152 + 8)[0]
    blob = cd_blob(stub, dataoff, identifier,
                   fixup.CS_ADHOC | fixup.CS_RUNTIME, ENTS)
    stub = stub[:dataoff] + blob
    return fixup.fat_build([(fixup.CPU_ARM64, 0, arm),
                            (fixup.CPU_ARM64, 2, arm64e),
                            (fixup.CPU_X86_64, 3, stub)])


def synthetic_dock():
    bodies = []
    for idx in ((0, 1, 3, 5), (0, 2, 4, 6)):
        body = b""
        for i in idx:
            body += dock_fixup.SITES[i][0] + b"\0" * 64
        bodies.append(body)
    return synthetic_binary("com.apple.dock", bodies[0], bodies[1])


def synthetic_wallpaperagent():
    bodies = []
    for rebuild in wallpaper_fixup.REBUILD_SITES:
        bodies.append(wallpaper_fixup.SITES[0][0] + b"\0" * 64 +
                      wallpaper_fixup.SITES[1][0] + b"\0" * 64 + rebuild[0])
    return synthetic_binary("com.apple.wallpaper.agent", bodies[0], bodies[1])


def write_mock_codesign(path):
    src = Path(__file__).read_text()
    start = src.index("def cd_blob")
    end = src.index("def thin_slice")
    helper = src[start:end]
    script = ("#!/usr/bin/env python3\nimport hashlib, struct, sys\n"
              "from pathlib import Path\n" + helper + '''
args = sys.argv[1:]
if args[0] == "--verify":
    sys.exit(0)
ident, ents, runtime, target = None, None, False, args[-1]
i = 0
while i < len(args):
    if args[i] == "-i":
        ident = args[i + 1]; i += 2
    elif args[i] == "--entitlements":
        ents = Path(args[i + 1]).read_bytes(); i += 2
    elif args[i] == "-o":
        runtime = args[i + 1] == "runtime"; i += 2
    else:
        i += 1
mo = bytearray(Path(target).read_bytes())
ncmds, sizeofcmds = struct.unpack_from("<II", mo, 16)
at = 32
for _ in range(ncmds):
    cmd, size = struct.unpack_from("<II", mo, at)
    if cmd == 0x1D:
        dataoff = struct.unpack_from("<I", mo, at + 8)[0]
        flags = 0x2 | (0x10000 if runtime else 0)
        blob = cd_blob(bytes(mo), dataoff, ident, flags, ents)
        struct.pack_into("<I", mo, at + 12, len(blob))
        Path(target).write_bytes(bytes(mo[:dataoff]) + blob)
        break
    at += size
''')
    path.write_text(script)
    path.chmod(0o755)


def mock_env(tmp):
    """Mock diskutil/mount/bless/codesign + a prepared ESP and agent."""
    tmp = Path(tmp)
    tools = tmp / "mockbin"
    tools.mkdir(exist_ok=True)
    esp = tmp / "esp"
    (esp / "EFI" / "OC").mkdir(parents=True, exist_ok=True)
    cfg = {"Kernel": {"Add": [
        {"BundlePath": "AppleIntelCPUPowerManagement.kext", "Enabled": True},
        {"BundlePath": "AppleIntelCPUPowerManagementClient.kext", "Enabled": True}],
        "Emulate": {}}}
    with open(esp / "EFI" / "OC" / "config.plist", "wb") as fh:
        plistlib.dump(cfg, fh)
    agent = tmp / "agent.bin"
    agent.write_bytes(synthetic_agent())
    dock = tmp / "dock.bin"; dock.write_bytes(synthetic_dock())
    wallpaper = tmp / "wallpaper.bin"; wallpaper.write_bytes(synthetic_wallpaperagent())
    libhao = tmp / "libhao.dylib"
    libhao.write_bytes(b"\0".join(
        s.encode() for s in ("_ISProcessIsRoot", "_ISShouldSkipCacheForIcon",
                             *kitbuild.NARROWRET_SYMBOLS)))
    diskutil = tools / "diskutil"
    diskutil.write_text(f"""#!/usr/bin/env python3
import os, plistlib, sys
args = sys.argv[1:]
open(os.environ["GG_TEST_TOOLS"], "a").write("diskutil " + " ".join(args) + "\\n")
if args[:2] == ["list", "-plist"]:
    plistlib.dump({{"AllDisksAndPartitions": [{{"Partitions": [
        {{"DeviceIdentifier": "disk2s1", "Content": "EFI"}},
        {{"DeviceIdentifier": "disk2s2", "Content": "Apple_APFS"}}]}}]}}, sys.stdout.buffer)
elif args[:2] == ["info", "-plist"]:
    plistlib.dump({{"MountPoint": os.environ["GG_TEST_ESP"]}}, sys.stdout.buffer)
elif args[:3] == ["apfs", "list", "-plist"]:
    plistlib.dump({{"Containers": [{{"PhysicalStores": [{{"DeviceIdentifier": "disk2s2"}}],
        "Volumes": [{{"DeviceIdentifier": "disk3s1", "Roles": ["System"]}},
                    {{"DeviceIdentifier": "disk3s2", "Roles": ["Data"]}}]}}]}},
        sys.stdout.buffer)
""")
    mount = tools / "mount"
    mount.write_text("""#!/usr/bin/env python3
import os, shutil, sys
from pathlib import Path
open(os.environ["GG_TEST_TOOLS"], "a").write("mount " + " ".join(sys.argv[1:]) + "\\n")
mnt = Path(sys.argv[-1])
if "/dev/disk3s2" in sys.argv:
    stale = mnt / "private/var/db/hao"
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "stale").write_text("stale")
else:
    for env, rel in (("GG_TEST_AGENT", "System/Library/CoreServices/iconservicesagent"),
                     ("GG_TEST_DOCK", "System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"),
                     ("GG_TEST_WALLPAPER", "System/Library/CoreServices/WallpaperAgent.app/Contents/MacOS/WallpaperAgent"),
                     ("GG_TEST_LIBHAO", "usr/lib/hao/libhao.dylib")):
        dest = mnt / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.environ[env], dest)
    hao = mnt / "usr/libexec/hao"
    hao.parent.mkdir(parents=True, exist_ok=True)
    hao.write_text("hao")
    stale = mnt / "usr/lib/hao/aot"
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "stale").write_text("stale")
""")
    bless = tools / "bless"
    bless.write_text("""#!/usr/bin/env python3
import os, sys
open(os.environ["GG_TEST_TOOLS"], "a").write("bless " + " ".join(sys.argv[1:]) + "\\n")
sys.exit(1 if os.environ.get("GG_TEST_BLESS_FAIL") else 0)
""")
    for tool in (diskutil, mount, bless):
        tool.chmod(0o755)
    codesign = tools / "codesign"
    write_mock_codesign(codesign)
    return {"GG_DISKUTIL": str(diskutil), "GG_MOUNT": str(mount),
            "GG_BLESS": str(bless), "GG_CODESIGN": str(codesign),
            "GG_TEST_ESP": str(esp), "GG_TEST_AGENT": str(agent),
            "GG_TEST_DOCK": str(dock), "GG_TEST_WALLPAPER": str(wallpaper),
            "GG_TEST_LIBHAO": str(libhao),
            "GG_TEST_TOOLS": str(tmp / "tools.log")}


class FixupAgentTest(unittest.TestCase):
    def run_fixup(self, tmp, data):
        src, dst = Path(tmp) / "in", Path(tmp) / "out"
        src.write_bytes(data)
        codesign = Path(tmp) / "codesign"
        write_mock_codesign(codesign)
        r = subprocess.run([sys.executable,
                            str(REPO / "scripts/icon-cache/fixup-iconservicesagent.py"),
                            str(src), str(dst)],
                           capture_output=True, text=True,
                           env=dict(os.environ, GG_CODESIGN=str(codesign)))
        return r, dst

    def test_patch_resign_rebind_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, dst = self.run_fixup(tmp, synthetic_agent())
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            parts = fixup.fat_slices(dst.read_bytes())
            for cpu, _sub, payload in parts[:2]:
                self.assertIn(fixup.TBZ, payload)
                self.assertNotIn(fixup.CBZ, payload)
                sig = fixup.signature(payload)
                self.assertEqual(sig["identifier"], "com.apple.iconservicesagent")
                self.assertEqual(sig["entitlements"], ENTS)
                self.assertEqual(sig["flags"], fixup.CS_ADHOC | fixup.CS_RUNTIME)
                self.assertTrue(fixup.code_valid(payload, sig))
            stub = parts[2][2]
            off, _ = fixup.section(stub, *fixup.SLICE_SECTION)
            self.assertEqual(stub[off:off + 32],
                             fixup.slice_record(fixup.signature(parts[1][2])))
            self.assertEqual(fixup.macho_uuid(stub),
                             fixup.stub_uuid(parts[1][2], stub))
            # re-run: already patched, byte-identical copy
            r2, dst2 = self.run_fixup(tmp, dst.read_bytes())
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertIn("already patched", r2.stdout)
            self.assertEqual(dst2.read_bytes(), dst.read_bytes())

    def test_refuses_unbound_stub(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = bytearray(synthetic_agent())
            parts = fixup.fat_slices(bytes(data))
            stub = bytearray(parts[2][2])
            off, _ = fixup.section(bytes(stub), *fixup.SLICE_SECTION)
            stub[off + 12] ^= 0xFF  # carried cdhash no longer names a slice
            broken = fixup.fat_build([parts[0], parts[1],
                                      (fixup.CPU_X86_64, 3, bytes(stub))])
            r, dst = self.run_fixup(tmp, broken)
            self.assertEqual(r.returncode, 1)
            self.assertIn("refused", r.stderr)
            self.assertFalse(dst.exists())
