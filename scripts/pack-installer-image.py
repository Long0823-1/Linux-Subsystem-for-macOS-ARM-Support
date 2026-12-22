#!/usr/bin/env python3
"""Pack kit + Tahoe Recovery + OpenCore ESP into one installer disk image.

Layout (GPT, all FAT32 -- the only filesystem Linux can create here that
both OpenCore and macOS Recovery read; hao's stick uses HFS+ for the kit
partition because it is written on a Mac):

  1. ESP         EFI/BOOT/BOOTX64.EFI + EFI/OC (generic config, VirtualSMC,
                 HfsPlus, optionally the reims-vgpu kext set injected)
  2. GGRECOVERY  com.apple.recovery.boot/BaseSystem.dmg (+ .chunklist)
                 Tahoe Recovery; OpenCore offers it as a boot entry
  3. GGKIT       the kit directory from build-installer-kit.py, verbatim

FAT32 cannot hold a file >= 4 GiB (the IPSW and InstallAssistant are).
Without --split-oversize such files are listed and packing stops; with
it they are split into <path>.partNNN chunks and a split-manifest.json
is added at the kit root, which recovery-install.sh verifies by part
hash and rejoins into --work before the kit hash check. The assembly
work folder itself must be HFS+/APFS (owners/flags), so in the VM it
lives on a separate writable disk, never on this image.

  scripts/pack-installer-image.py --kit KIT_DIR \
      (--out installer.img | --install-to LSM_ROOT) \
      (--esp EFI_DIR | --opencore-zip OC.zip --config config.plist
       [--virtualsmc-zip V.zip] [--hfsplus HfsPlus.efi]) \
      [--reims-set guest/prebuilt] \
      (--basesystem BaseSystem.dmg [--chunklist BaseSystem.chunklist]
       | --allow-missing-recovery) \
      [--split-oversize] [--force]

--install-to LSM_ROOT publishes to the canonical location the LSM
Manager/lsmd preflight reads, LSM_ROOT/goldengate/installer.img: the
image is packed to a temporary file in that directory, verified,
atomically renamed into place, and its kit sidecar
(installer.img.kit.json, protocol 3) is written in the same step, so
a kit rebuilt in a work directory can no longer leave the canonical
image missing or stale. A leftover installer-fresh.img (and its
sidecar) in that directory is removed at publish time so the old
image cannot shadow the new one. Publishing over an existing
installer.img still requires --force.

Missing inputs stop the pack with an explicit list; nothing is guessed
and no existing image is overwritten without --force. Needs mkfs.vfat
and mtools (mcopy/mmd/mdir); if they are absent it says so and stops
(it never installs anything or asks for sudo).
"""
import argparse
import binascii
import hashlib
import json
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

SECTOR = 512
ALIGN = 2048  # sectors (1 MiB)
FAT32_MAX = 4 * 1024**3 - 1
SPLIT_SIZE = 3500 * 1024**2
ESP_GUID = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
BASIC_GUID = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
REPO = Path(__file__).resolve().parent.parent


def sparse_copy(src, dst, block=8 * 1024**2):
    """Copy src into dst at its current position, seeking over all-zero
    blocks so the output image stays sparse (FAT free space is zeros).
    The destination must already be truncated to its final size."""
    zeros = b"\x00" * block
    while True:
        chunk = src.read(block)
        if not chunk:
            return
        if chunk == zeros[:len(chunk)]:
            dst.seek(len(chunk), 1)
        else:
            dst.write(chunk)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"command failed: {' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout


def guid_bytes(g):
    u = uuid.UUID(g)
    return struct.pack("<IHH", u.time_low, u.time_mid, u.time_hi_version) + u.bytes[8:]


def write_gpt(f, total_sectors, partitions):
    """partitions: [(type_guid, name, first_lba, last_lba)]. Writes primary
    + backup GPT and protective MBR into open file f (already sized)."""
    entries = b""
    for type_guid, name, first, last in partitions:
        entries += guid_bytes(type_guid) + guid_bytes(str(uuid.uuid4()))
        entries += struct.pack("<QQQ", first, last, 0)
        entries += name.encode("utf-16-le").ljust(72, b"\x00")
    entries = entries.ljust(128 * 128, b"\x00")
    entries_crc = binascii.crc32(entries) & 0xFFFFFFFF
    disk_guid = guid_bytes(str(uuid.uuid4()))

    def header(current_lba, backup_lba, entries_lba):
        h = struct.pack("<8sIIIIQQQQ", b"EFI PART", 0x00010000, 92, 0, 0,
                        current_lba, backup_lba, ALIGN, total_sectors - ALIGN - 1)
        h += disk_guid
        h += struct.pack("<QIII", entries_lba, 128, 128, entries_crc)
        h = h.ljust(92, b"\x00")
        crc = binascii.crc32(h) & 0xFFFFFFFF
        return h[:16] + struct.pack("<I", crc) + h[20:]

    # protective MBR
    mbr = bytearray(512)
    mbr[446 + 4] = 0xEE
    struct.pack_into("<II", mbr, 446 + 8, 1, min(total_sectors - 1, 0xFFFFFFFF))
    mbr[510:512] = b"\x55\xaa"
    f.seek(0); f.write(mbr)
    f.seek(SECTOR); f.write(header(1, total_sectors - 1, 2).ljust(SECTOR, b"\x00"))
    f.seek(2 * SECTOR); f.write(entries)
    f.seek((total_sectors - 33) * SECTOR); f.write(entries)
    f.seek((total_sectors - 1) * SECTOR)
    f.write(header(total_sectors - 1, 1, total_sectors - 33).ljust(SECTOR, b"\x00"))


def make_fat32(path, size_bytes, label):
    with open(path, "wb") as f:
        f.truncate(size_bytes)
    run(["mkfs.vfat", "-F", "32", "-n", label, str(path)])


def mcopy(part_img, src, dst):
    """Copy file or tree src into FAT image at dst (POSIX path, no leading /)."""
    parent = str(Path(dst).parent)
    if parent not in (".", ""):
        parts = parent.split("/")
        for i in range(len(parts)):
            subprocess.run(["mmd", "-i", str(part_img), "::" + "/".join(parts[:i + 1])],
                           capture_output=True)
    if Path(src).is_dir():
        run(["mcopy", "-i", str(part_img), "-s", "-o", str(src), "::" + dst])
    else:
        run(["mcopy", "-i", str(part_img), "-o", str(src), "::" + dst])


def fixup_esp_config(tree):
    """Installer ESP must boot the self-built (unsigned) Tahoe BaseSystem
    and Recovery must pass recovery-install.sh's environment gate.
    Measured 2026-12-09: with Misc>Security>DmgLoading=Signed OpenCore
    aborts the picker entry ("OCB: Missing DMG signature, aborting" /
    "LoadImage failed - Unsupported") and returns to the picker, which
    looks like dead keyboard input. DmgLoading=Any boots it. csr
    0x803 (untrusted kexts + unrestricted filesystem + unauthenticated
    root, hao's end-user value) and amfi boot-args are what
    recovery-install.sh --execute requires. Applied to the packed copy
    only; the source ESP/config is not modified.

    AppleIntelCPUPowerManagement(+Client) are disabled here too.
    Measured 2026-12-10 on the assembled Golden Gate 27.2.1 target
    (QEMU q35, Skylake-Client, iMac20,1): with the AICPM pair enabled
    the first boot spins in the kernel right after launchd dyld
    ignition and hao never starts; disabling the pair boots to
    Setup Assistant/desktop, and re-enabling reproduces the stall.
    HaoExec and the reims kexts are not the cause (both re-enabled
    and verified booting)."""
    cfg_path = tree / "EFI" / "OC" / "config.plist"
    if not cfg_path.is_file():
        return
    with open(cfg_path, "rb") as fh:
        cfg = plistlib.load(fh)
    changed = []
    sec = cfg.setdefault("Misc", {}).setdefault("Security", {})
    if sec.get("DmgLoading") != "Any":
        sec["DmgLoading"] = "Any"; changed.append("DmgLoading=Any")
    for guid, vals in cfg.get("NVRAM", {}).get("Add", {}).items():
        if not isinstance(vals, dict):
            continue
        if "csr-active-config" in vals:
            want = (0x803).to_bytes(4, "little")
            if vals["csr-active-config"] != want:
                vals["csr-active-config"] = want; changed.append("csr=0x803")
        if "boot-args" in vals:
            # Only amfi_get_out_of_my_way=1 is required by the
            # recovery-install.sh gate. amfi_force_policy=8 must NOT
            # be added (and is stripped if the source ESP has it):
            # the assembled target inherits this config, and on the
            # installed system the token makes AMFI count CS_RESTRICT
            # programs as restricted, so dyld refuses
            # @executable_path expansion and Chrome's renderer helper
            # dies at launch (libaperitif.dylib, measured 2026-12-15).
            args = vals["boot-args"]
            kept = [t for t in args.split()
                    if not t.startswith("amfi_force_policy=")]
            if kept != args.split():
                changed.append("amfi_force_policy removed")
            args = " ".join(kept)
            if "amfi_get_out_of_my_way=1" not in args:
                args = (args + " amfi_get_out_of_my_way=1").strip()
                changed.append("amfi_get_out_of_my_way=1")
            vals["boot-args"] = args
    for entry in cfg.get("Kernel", {}).get("Add", []):
        if not isinstance(entry, dict):
            continue
        bundle = entry.get("BundlePath", "")
        if bundle in ("AppleIntelCPUPowerManagement.kext",
                      "AppleIntelCPUPowerManagementClient.kext"):
            if entry.get("Enabled"):
                entry["Enabled"] = False
                changed.append(bundle + " disabled")
    emulate = cfg.setdefault("Kernel", {}).setdefault("Emulate", {})
    if emulate.get("DummyPowerManagement") is not True:
        emulate["DummyPowerManagement"] = True
        changed.append("DummyPowerManagement=true")
    if changed:
        with open(cfg_path, "wb") as fh:
            plistlib.dump(cfg, fh)
        print("installer ESP config fixup: " + ", ".join(changed))


def build_esp_tree(args, tmp):
    """Return dir containing EFI/. From --esp verbatim, else assembled from
    the OpenCore release zip + explicit config + optional VirtualSMC/HfsPlus.
    The config is never invented: generic config generation is hao's
    opencore-generic recipe; here it is an explicit input."""
    if args.esp:
        esp = Path(args.esp).expanduser()
        if not (esp / "EFI" / "OC" / "OpenCore.efi").is_file():
            raise SystemExit(f"--esp {esp} has no EFI/OC/OpenCore.efi")
        tree = tmp / "esp"
        shutil.copytree(esp, tree)
        fixup_esp_config(tree)
        return tree
    missing = []
    if not args.opencore_zip:
        missing.append("--esp DIR or --opencore-zip")
    if not args.config:
        missing.append("--config config.plist (generic config; hao opencore-generic output)")
    if missing:
        raise SystemExit("ESP inputs missing: " + ", ".join(missing))
    tree = tmp / "esp"
    with zipfile.ZipFile(Path(args.opencore_zip).expanduser()) as z:
        for name in z.namelist():
            if name.startswith("X64/EFI/") and not name.endswith("/"):
                dst = tree / name[len("X64/"):]
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(z.read(name))
    if not (tree / "EFI" / "OC" / "OpenCore.efi").is_file():
        raise SystemExit("OpenCore zip has no X64/EFI/OC/OpenCore.efi")
    shutil.copy2(Path(args.config).expanduser(), tree / "EFI" / "OC" / "config.plist")
    boot = tree / "EFI" / "BOOT"
    boot.mkdir(parents=True, exist_ok=True)
    if not (boot / "BOOTX64.EFI").is_file():
        shutil.copy2(tree / "EFI" / "OC" / "OpenCore.efi", boot / "BOOTX64.EFI")
    if args.virtualsmc_zip:
        with zipfile.ZipFile(Path(args.virtualsmc_zip).expanduser()) as z:
            kexts = [n for n in z.namelist() if "/VirtualSMC.kext/" in n and not n.endswith("/")]
            if not kexts:
                raise SystemExit("VirtualSMC zip has no VirtualSMC.kext")
            for name in kexts:
                rel = name[name.index("VirtualSMC.kext/"):]
                dst = tree / "EFI" / "OC" / "Kexts" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(z.read(name))
    if args.hfsplus:
        dst = tree / "EFI" / "OC" / "Drivers" / "HfsPlus.efi"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(args.hfsplus).expanduser(), dst)
    fixup_esp_config(tree)
    return tree



KIT_PROTOCOL = 3


def kit_metadata(kit):
    """(hao_runtime_commit, hao_embed_toolchain_commit) from kit.json.

    build-installer-kit.py records the hao-runtime commit the payload
    was built from at the top level and the guest toolchain commit
    under arm64_toolchain. LSM's freshness gate refuses an installer
    whose sidecar lacks the payload commit, so publish requires it.
    """
    try:
        data = json.loads((Path(kit) / "kit.json").read_text())
    except (OSError, ValueError):
        return "", ""
    hao = data.get("hao_runtime_commit") or ""
    toolchain = data.get("arm64_toolchain") or {}
    embed = ""
    if isinstance(toolchain, dict):
        embed = toolchain.get("hao_runtime_commit") or ""
    return hao, embed


def publish_installer(packed, install_root, kit):
    """Atomically publish a packed image to the canonical location
    <install_root>/goldengate/installer.img with its kit sidecar.

    `packed` must already live in that directory (same filesystem),
    so the rename is atomic and a failed pack never replaces the
    image Manager would boot. The sidecar is written after the
    rename so image_size/image_mtime describe the published file.
    A leftover installer-fresh.img is removed so it cannot shadow
    the canonical image in LSM's selection order.
    """
    packed = Path(packed)
    dest_dir = Path(install_root).expanduser() / "goldengate"
    dest = dest_dir / "installer.img"
    with open(packed, "rb") as f:
        head = f.read(520)
    if packed.stat().st_size == 0 or head[512:520] != b"EFI PART":
        raise SystemExit(f"packed image {packed} failed GPT verification; "
                         f"not publishing to {dest}")
    hao, embed = kit_metadata(kit)
    os.replace(packed, dest)
    st = dest.stat()
    manifest = {
        "kit_protocol": KIT_PROTOCOL,
        "account_before_unmount": True,
        "image_size": st.st_size,
        "image_mtime": int(st.st_mtime),
        "built_at": int(time.time()),
        "hao_runtime_commit": hao,
        "hao_runtime_upstream": "https://github.com/lythka/hao-runtime",
    }
    if embed:
        manifest["hao_embed_toolchain_commit"] = embed
    for name in ("recovery-install.sh", "gg-run.sh"):
        script = REPO / "scripts" / name
        if script.is_file():
            key = name.replace("-", "_").replace(".", "_") + "_sha256"
            manifest[key] = sha256(script)
    sidecar = Path(str(dest) + ".kit.json")
    tmp = Path(str(sidecar) + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2) + "\n")
    tmp.replace(sidecar)
    print(f"published {dest} ({st.st_size} bytes) with kit sidecar "
          f"{sidecar} (protocol {KIT_PROTOCOL}, hao-runtime {hao[:12]})")
    for stale in (dest_dir / "installer-fresh.img",
                  dest_dir / "installer-fresh.img.kit.json"):
        if stale.exists():
            stale.unlink()
            print(f"removed stale {stale} so it cannot shadow "
                  f"the published installer.img")
    return dest


def pack_image(args, out):
    for tool in ("mkfs.vfat", "mcopy", "mmd", "mdir"):
        if not shutil.which(tool):
            print(f"missing tool {tool} (dosfstools/mtools); not installing anything", file=sys.stderr)
            return 2
    kit = Path(args.kit).expanduser()
    if not (kit / "kit.json").is_file():
        print(f"--kit {kit} has no kit.json", file=sys.stderr); return 2
    out = Path(out).expanduser()
    if out.exists() and out.stat().st_size > 0 and not args.force \
            and not args.install_to:
        print(f"refusing to overwrite {out} (use --force)", file=sys.stderr); return 2
    if not args.basesystem and not args.allow_missing_recovery:
        print("missing --basesystem BaseSystem.dmg (or --allow-missing-recovery for a boot test)",
              file=sys.stderr); return 2
    basesystem = Path(args.basesystem).expanduser() if args.basesystem else None
    if basesystem and not basesystem.is_file():
        print(f"--basesystem {basesystem} not found", file=sys.stderr); return 2
    if basesystem and basesystem.stat().st_size > FAT32_MAX:
        print("BaseSystem.dmg >= 4 GiB cannot live on the FAT32 recovery partition", file=sys.stderr)
        return 2

    kit_files = [p for p in sorted(kit.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    oversize = [p for p in kit_files if p.stat().st_size > FAT32_MAX]
    if oversize and not args.split_oversize:
        print("kit files too large for FAT32 (use --split-oversize):", file=sys.stderr)
        for p in oversize:
            print(f"  {p.relative_to(kit)} {p.stat().st_size} bytes", file=sys.stderr)
        return 2

    # partition staging lives beside --out: /tmp is often a small tmpfs
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".gg-pack-", dir=out.parent) as td:
        tmp = Path(td)
        esp_tree = build_esp_tree(args, tmp)
        if args.reims_set:
            apply_py = REPO / "packs/gpu-reims-vgpu/patches/reims-vgpu-kexts/src/apply.py"
            if not apply_py.is_file():
                print(f"reims apply.py not found at {apply_py}", file=sys.stderr); return 2
            r = subprocess.run([sys.executable, "-I", str(apply_py), str(esp_tree),
                                str(Path(args.reims_set).expanduser())],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f"reims-vgpu ESP injection failed:\n{r.stdout}{r.stderr}", file=sys.stderr)
                return 1
            print("reims-vgpu kext set injected into ESP")

        esp_size = args.esp_mib * 1024**2
        rec_size = max(512 * 1024**2,
                       int((basesystem.stat().st_size if basesystem else 0) * 1.05) + 64 * 1024**2)
        kit_bytes = sum(p.stat().st_size for p in kit_files)
        kit_size = max(512 * 1024**2, int(kit_bytes * 1.08) + 64 * 1024**2)
        # FAT32 needs >= ~33 MiB; all sizes above satisfy that. Round to MiB.
        def mib(n):
            return (n + 1024**2 - 1) // 1024**2 * 1024**2
        esp_size, rec_size, kit_size = mib(esp_size), mib(rec_size), mib(kit_size)

        esp_img, rec_img, kit_img = tmp / "esp.img", tmp / "rec.img", tmp / "kit.img"
        make_fat32(esp_img, esp_size, "ESP")
        mcopy(esp_img, esp_tree / "EFI", "EFI")
        make_fat32(rec_img, rec_size, "GGRECOVERY")
        if basesystem:
            mcopy(rec_img, basesystem, "com.apple.recovery.boot/BaseSystem.dmg")
            if args.chunklist:
                mcopy(rec_img, Path(args.chunklist).expanduser(),
                      "com.apple.recovery.boot/BaseSystem.chunklist")
            print(f"recovery: BaseSystem.dmg {basesystem.stat().st_size} bytes")
        else:
            note = tmp / "README.txt"
            note.write_text("No BaseSystem.dmg was packed (--allow-missing-recovery).\n"
                            "This image can only prove OpenCore reaches its picker.\n")
            mcopy(rec_img, note, "README.txt")
            print("recovery: MISSING (empty GGRECOVERY, boot test only)")
        make_fat32(kit_img, kit_size, "GGKIT")
        split_manifest = {"format": 1, "files": {}}
        for p in kit_files:
            rel = p.relative_to(kit).as_posix()
            if p.stat().st_size > FAT32_MAX:
                parts = []
                with open(p, "rb") as fh:
                    i = 0
                    while True:
                        chunk = fh.read(SPLIT_SIZE)
                        if not chunk:
                            break
                        part_rel = f"{rel}.part{i:03d}"
                        part_file = tmp / f"part{i}"
                        part_file.write_bytes(chunk)
                        mcopy(kit_img, part_file, part_rel)
                        # Free the staging chunk immediately: retaining
                        # every part through final assembly costs the
                        # full oversize total again beside kit.img and
                        # the sparse output (2026-12-11 fresh pack ran
                        # the root disk to 2.5 GiB free this way).
                        part_file.unlink()
                        parts.append({"path": part_rel, "size": len(chunk),
                                      "sha256": hashlib.sha256(chunk).hexdigest()})
                        i += 1
                split_manifest["files"][rel] = {"parts": parts}
                print(f"split {rel} into {len(parts)} parts")
            else:
                mcopy(kit_img, p, rel)
        if split_manifest["files"]:
            mf = tmp / "split-manifest.json"
            mf.write_text(json.dumps(split_manifest, indent=1, sort_keys=True) + "\n")
            mcopy(kit_img, mf, "split-manifest.json")

        sizes = [esp_size, rec_size, kit_size]
        total = ALIGN * SECTOR + sum(sizes) + ALIGN * SECTOR
        out.parent.mkdir(parents=True, exist_ok=True)
        partitions = []
        with open(out, "wb") as f:
            f.truncate(total)
            lba = ALIGN
            for (guid, name), size in zip(
                    [(ESP_GUID, "ESP"), (BASIC_GUID, "GGRECOVERY"), (BASIC_GUID, "GGKIT")], sizes):
                sectors = size // SECTOR
                partitions.append((guid, name, lba, lba + sectors - 1))
                lba += sectors
            write_gpt(f, total // SECTOR, partitions)
            for (_, _, first, _), img in zip(partitions, [esp_img, rec_img, kit_img]):
                f.seek(first * SECTOR)
                with open(img, "rb") as src:
                    sparse_copy(src, f)
                img.unlink()  # free staging space before the next partition
        print(f"image {out}: {total} bytes")
        for (guid, name, first, last), size in zip(partitions, sizes):
            listing = run(["mdir", "-i", f"{out}@@{first * SECTOR}", "::"]).splitlines()
            print(f"  {name}: {size // 1024**2} MiB at LBA {first}; {listing[0].strip() if listing else ''}")
    return 0



def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kit", required=True)
    dest = ap.add_mutually_exclusive_group(required=True)
    dest.add_argument("--out", default="",
                      help="pack to this image path (no sidecar written)")
    dest.add_argument("--install-to", default="", metavar="LSM_ROOT",
                      help="publish to LSM_ROOT/goldengate/installer.img "
                           "with its kit sidecar (the location LSM "
                           "Manager/lsmd preflight reads)")
    ap.add_argument("--esp", default="", help="dir containing EFI/ (used verbatim)")
    ap.add_argument("--opencore-zip", default="")
    ap.add_argument("--config", default="", help="generic config.plist for the ESP")
    ap.add_argument("--virtualsmc-zip", default="")
    ap.add_argument("--hfsplus", default="")
    ap.add_argument("--reims-set", default="", help="reims-vgpu guest/prebuilt dir; injects kext set into ESP")
    ap.add_argument("--basesystem", default="", help="Tahoe BaseSystem.dmg")
    ap.add_argument("--chunklist", default="")
    ap.add_argument("--allow-missing-recovery", action="store_true",
                    help="pack an empty GGRECOVERY partition (boot test only; no Recovery entry)")
    ap.add_argument("--split-oversize", action="store_true",
                    help="split kit files >= 4 GiB for FAT32 (split-manifest.json)")
    ap.add_argument("--esp-mib", type=int, default=512)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)

    if not args.install_to:
        return pack_image(args, args.out)

    kit = Path(args.kit).expanduser()
    hao, _embed = kit_metadata(kit)
    if len(hao) != 40:
        print(f"--install-to requires kit.json to record the hao-runtime "
              f"commit (build-installer-kit.py --hao-runtime-commit <sha>); "
              f"LSM refuses an installer without it in the sidecar",
              file=sys.stderr)
        return 2
    dest_dir = Path(args.install_to).expanduser() / "goldengate"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "installer.img"
    if dest.exists() and dest.stat().st_size > 0 and not args.force:
        print(f"refusing to overwrite {dest} (use --force)", file=sys.stderr)
        return 2
    # Pack beside the destination so publish is an atomic rename on
    # the same filesystem; a failed pack leaves dest untouched.
    packed = dest_dir / f".installer.img.pack-{os.getpid()}.tmp"
    packed.unlink(missing_ok=True)
    try:
        rc = pack_image(args, packed)
        if rc != 0:
            return rc
        publish_installer(packed, args.install_to, kit)
        return 0
    finally:
        packed.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
