#!/bin/sh
# Golden Gate self-installer: run INSIDE the target VM's Tahoe Recovery
# (Terminal), with the kit volume mounted. Tahoe is never installed; its
# Recovery is only the assembly environment. Default is a dry run that
# checks the kit and prints the plan -- it writes nothing.
#
#   sh recovery-install.sh --kit /Volumes/GGKIT
#   sh recovery-install.sh --kit /Volumes/GGKIT --target-disk disk2 \
#       --work /Volumes/GGWORK/gg-local \
#       --execute --i-understand-this-erases-the-target
#
# Wiring (docs/self-installer.md; hao-patcher is the authority for the
# assembly itself -- this script only connects the kit to hao's entry):
#   1. verify kit.json completeness + every staged file's sha256
#      (split files from a FAT32 kit volume are rejoined into --work first)
#   2. unpack kit Python (x86_64) into --work -- Recovery has no 3.12+
#   3. patches.py plan generic-reims --packs base,generic,gpu-reims-vgpu must succeed
#   4. verify self-built/prelinked KC against prelinked.json, and that the
#      hao relocatable kit carries the same prelinked set in its
#      darwin27-kernel hook folder (kc-hook installs it; Recovery kmutil
#      is kernel-only and cannot link the target's kexts)
#   5. hao assembly entry: kit/hao-kit/assembly-source/golden-assemble.sh
#      KIT LOCAL --disk diskN --confirm-disk diskN --no-cryptex-cache
#      (the same command hao install runs; golden-image.py then does, in
#      order: layout/GPT+APFS, Golden Gate System copy, Data/Preboot/
#      Recovery/VM volumes, firmlinks, Tahoe Preboot+Recovery, OpenCore
#      ESP, hardware overlay, set recipes incl. darwin27-kernel KC link
#      or prelinked install, cryptex cache build, snapshot/bless, post
#      recipes incl. hao-opencore kc-binder bind+stamp and the
#      reims-vgpu kext set, final ESP export)
#   6. post-assembly fixups: target ESP AICPM pair disabled +
#      DummyPowerManagement, then iconservicesagent cbz->tbz patch on
#      the target System volume (RW mount, re-sign, hao stub cdhash
#      rebind, bless --create-snapshot; scripts/icon-cache/
#      fixup-iconservicesagent.py). Either failing stops explicitly;
#      the ESP fixup runs first so an agent failure cannot undo it.
# The target disk is never guessed: --target-disk diskN is required for
# --execute, must differ from the kit/work disks, and golden-image.py's
# DiskTarget re-checks it before erasing. If kit/hao-kit (the relocatable
# kit golden-run --stage-kit produces) is absent, --execute stops with
# rc=3 before any write, listing what is missing: the raw inputs and
# self-built rows in this kit are what that staging consumes, they are
# not themselves an assembly input.
set -eu

KIT=""
TARGET_DISK=""
WORK=""
EXECUTE=0
CONFIRM=0
RESUME=""
while [ $# -gt 0 ]; do
    case "$1" in
        --kit) KIT="$2"; shift 2 ;;
        --target-disk) TARGET_DISK="$2"; shift 2 ;;
        --work) WORK="$2"; shift 2 ;;
        --resume) RESUME="$2"; shift 2 ;;
        --execute) EXECUTE=1; shift ;;
        --i-understand-this-erases-the-target) CONFIRM=1; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
[ -n "$KIT" ] || { echo "usage: $0 --kit /Volumes/<kit> [--target-disk diskN --work DIR --execute --i-understand-this-erases-the-target]" >&2; exit 2; }
[ -f "$KIT/kit.json" ] || { echo "no kit.json in $KIT -- not a kit volume" >&2; exit 1; }

# Recovery lacks libpanel/libncurses (kit CPython links them); gg-libs
# in the kit root carries compatible builds. Inherited by hao-kit py.
if [ -d "$KIT/gg-libs" ]; then
    DYLD_LIBRARY_PATH="$KIT/gg-libs${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
    export DYLD_LIBRARY_PATH
fi

echo "== environment =="
uname -a || true
sw_vers 2>/dev/null || echo "(not macOS: dry-run checks only)"
echo "kit: $KIT  target-disk: ${TARGET_DISK:-<not given>}  work: ${WORK:-<not given>}  execute: $EXECUTE"

# Step 0: Python. Tahoe Recovery has NO python3 in PATH (measured
# 2026-12-09: "python3: command not found"), so unpack the kit CPython
# first and use it for every check below.
PYBIN=$(command -v python3 || true)
if [ -z "$PYBIN" ]; then
    PYBASE="${WORK:-${TMPDIR:-/tmp}/gg-recovery}"
    mkdir -p "$PYBASE"
    if [ ! -x "$PYBASE/py/bin/python3.12" ]; then
        PYTAR0=""
        for c in "$KIT"/inputs/cpython-*-x86_64-apple-darwin-install_only.tar.gz; do
            [ -f "$c" ] && PYTAR0="$c" && break
        done
        [ -n "$PYTAR0" ] || { echo "no python3 and kit has no CPython tarball" >&2; exit 3; }
        mkdir -p "$PYBASE/py"
        tar -xzf "$PYTAR0" -C "$PYBASE/py" --strip-components=1
    fi
    PYBIN="$PYBASE/py/bin/python3.12"
fi
"$PYBIN" --version

# Step 1: kit completeness + hashes.
# Files split for a FAT32 kit volume (split-manifest.json, written by
# pack-installer-image.py --split-oversize) are verified by part hash and,
# when --work is given, rejoined there; the joined file is hash-checked
# against kit.json like any other staged file.
"$PYBIN" - "$KIT" "$WORK" <<'PY'
import hashlib, json, os, sys
kit, work = sys.argv[1], sys.argv[2]
data = json.load(open(os.path.join(kit, "kit.json")))
print("kit golden=%s donor=%s profile=%s complete=%s files=%d" % (
    data.get("golden_build"), data.get("donor_build"),
    data.get("profile"), data.get("complete"), len(data.get("files", []))))
for m in data.get("missing", []):
    print("  MISSING", m)
split = {}
sp = os.path.join(kit, "split-manifest.json")
if os.path.isfile(sp):
    split = json.load(open(sp)).get("files", {})
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()
bad = 0
for f in data.get("files", []):
    p = os.path.join(kit, f["path"])
    if f["path"] in split:
        parts = split[f["path"]]["parts"]
        for part in parts:
            pp = os.path.join(kit, part["path"])
            if not os.path.isfile(pp) or sha256(pp) != part["sha256"]:
                print("  SPLIT PART BAD", part["path"]); bad += 1
        if bad:
            continue
        if work:
            dst = os.path.join(work, "joined", f["path"])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as out:
                for part in parts:
                    with open(os.path.join(kit, part["path"]), "rb") as fh:
                        while True:
                            block = fh.read(1 << 20)
                            if not block:
                                break
                            out.write(block)
            if sha256(dst) != f["sha256"]:
                print("  JOINED HASH MISMATCH", f["path"]); bad += 1
            else:
                print("  joined", f["path"])
        else:
            print("  split (parts OK, no --work to join)", f["path"])
        continue
    if not os.path.isfile(p):
        print("  ABSENT", f["path"]); bad += 1; continue
    if sha256(p) != f["sha256"]:
        print("  HASH MISMATCH", f["path"]); bad += 1
print("kit check:", "OK" if bad == 0 and data.get("complete") else "NOT READY (%d bad)" % bad)
sys.exit(0 if bad == 0 and data.get("complete") else 1)
PY

echo "== plan =="
cat <<'EOF'
1. kit verified (above)
2. unpack inputs/cpython-3.12.14+20260924-x86_64-apple-darwin-install_only.tar.gz -> <work>/py
3. hao-patcher/pipeline/patches.py plan "$KIT/hao-patcher/pipeline/sets/generic-reims.txt" "$KIT/hao-patcher/pipeline/targets/generic.json" 26B131/25G342 --packs base,generic,gpu-reims-vgpu
4. verify self-built/prelinked KC vs prelinked.json; hao-kit hook prelinked/ must match
5. hao-kit/assembly-source/golden-assemble.sh hao-kit <work>/local \
     --disk <diskN> --confirm-disk <diskN> --no-cryptex-cache
   (layout -> System/Data materialize -> firmlinks -> ESP -> recipes:
    prelinked KC install, cryptex, snapshot, hao-opencore kc-binder
    bind/stamp, reims-vgpu kext set, final ESP)
6. post-assembly fixups: ESP AICPM pair disabled + DummyPowerManagement;
   target System volume RW-mounted, iconservicesagent patched
   (cbz->tbz, re-signed, hao stub cdhash rebound), bless --create-snapshot
EOF

if [ "$EXECUTE" -eq 0 ]; then
    echo "dry run: nothing written. Re-run with --execute on the target VM."
    exit 0
fi

# --- execute: explicit target, environment gates (mirror hao builder.py
# environment_refusal: root, CSR_ALLOW_UNRESTRICTED_FS, AMFI relaxed) ---
[ -n "$TARGET_DISK" ] || { echo "--execute needs --target-disk diskN (whole disk, never guessed)" >&2; exit 2; }
[ "$CONFIRM" -eq 1 ] || { echo "--execute needs --i-understand-this-erases-the-target" >&2; exit 2; }
[ -n "$WORK" ] || { echo "--execute needs --work DIR (writable, on a disk that is not erased; HFS+/APFS, not FAT/exFAT)" >&2; exit 2; }
case "$TARGET_DISK" in
    disk[0-9]|disk[0-9][0-9]) ;;
    *) echo "refusing target-disk '$TARGET_DISK': want a whole disk like disk2" >&2; exit 2 ;;
esac
if [ "${GG_RECOVERY_INSTALL_TEST:-}" != "1" ]; then
    [ "$(uname -s)" = "Darwin" ] || { echo "execute only runs in the target VM's macOS Recovery" >&2; exit 1; }
    [ "$(id -u)" -eq 0 ] || { echo "execute needs root (Recovery Terminal: sudo -i; no password is guessed here)" >&2; exit 1; }
    csrutil status 2>/dev/null | grep -qi "disabled" || {
        echo "SIP filesystem protection must be off (hao assembly formats APFS and makes firmlinks);" >&2
        echo "boot through the installer OpenCore ESP, whose config relaxes it" >&2; exit 1; }
    case " $(nvram boot-args 2>/dev/null | cut -f2) " in
        *" amfi_get_out_of_my_way=1 "*|*" amfi=0x80 "*) ;;
        *) echo "AMFI is not relaxed (need amfi_get_out_of_my_way=1 boot-arg from the installer ESP)" >&2; exit 1 ;;
    esac
    diskutil info "/dev/$TARGET_DISK" >/dev/null || { echo "/dev/$TARGET_DISK is not a disk" >&2; exit 1; }
    # kit and work must not live on the disk being erased
    for d in "$KIT" "$WORK"; do
        src=$(df "$d" 2>/dev/null | awk 'NR==2{print $1}')
        case "$src" in
            "/dev/$TARGET_DISK"|"/dev/${TARGET_DISK}s"*)
                echo "refusing: $d is on target $TARGET_DISK ($src)" >&2; exit 1 ;;
        esac
    done
fi
mkdir -p "$WORK"
# System tools of the Recovery (codesign/bless/diskutil/mount are in its
# command set); overridable only so synthetic tests can mock them.
DISKUTIL="${GG_DISKUTIL:-diskutil}"
BLESS="${GG_BLESS:-bless}"
MOUNT="${GG_MOUNT:-mount}"
ICON_FIXUP="${GG_ICON_FIXUP:-$KIT/scripts/fixup-iconservicesagent.py}"

# Step 2: kit Python.
PYTAR=""
for c in "$KIT"/inputs/cpython-*-x86_64-apple-darwin-install_only.tar.gz \
         "$WORK"/joined/inputs/cpython-*-x86_64-apple-darwin-install_only.tar.gz; do
    [ -f "$c" ] && PYTAR="$c" && break
done
[ -n "$PYTAR" ] || { echo "kit has no x86_64 CPython tarball under inputs/" >&2; exit 3; }
if [ ! -x "$WORK/py/bin/python3.12" ]; then
    mkdir -p "$WORK/py"
    tar -xzf "$PYTAR" -C "$WORK/py" --strip-components=1
fi
"$WORK/py/bin/python3.12" --version

# Step 3: patch plan must succeed for the generic + reims-vgpu selection.
# (In the hao checkout layout patches.py resolves sets/targets/packs
# relative to itself; the kit stages that subset under hao-patcher/.)
if [ -f "$KIT/hao-patcher/pipeline/patches.py" ]; then
    "$WORK/py/bin/python3.12" -I -B "$KIT/hao-patcher/pipeline/patches.py" \
        plan "$KIT/hao-patcher/pipeline/sets/generic-reims.txt" "$KIT/hao-patcher/pipeline/targets/generic.json" 26B131/25G342 --packs base,generic,gpu-reims-vgpu \
        > "$WORK/patch-plan.txt" || {
        echo "patches.py plan failed; see $WORK/patch-plan.txt" >&2; exit 1; }
    echo "patch plan: $(wc -l < "$WORK/patch-plan.txt") recipes -> $WORK/patch-plan.txt"
else
    echo "kit has no hao-patcher subset; cannot check the patch plan" >&2; exit 3
fi

# Step 4: prelinked KC verification (self-built copy vs its manifest).
"$PYBIN" - "$KIT" <<'PY'
import hashlib, json, os, sys
kit = sys.argv[1]
base = os.path.join(kit, "self-built", "prelinked")
manifest = os.path.join(base, "prelinked.json")
if not os.path.isfile(manifest):
    print("no self-built/prelinked/prelinked.json: the install would have to")
    print("link the KC in Recovery, whose kmutil is kernel-only -- not wired")
    sys.exit(3)
data = json.load(open(manifest))
for name, want in sorted(data.get("files", {}).items()):
    p = os.path.join(base, name)
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != want:
        print("prelinked KC hash mismatch:", name); sys.exit(1)
    print("prelinked OK", name)
PY

# Step 5: hao relocatable kit -> golden-assemble.sh (hao install's entry).
HAOKIT="$KIT/hao-kit"
missing=""
[ -f "$HAOKIT/kit.json" ] || missing="$missing hao-kit/kit.json"
[ -f "$HAOKIT/assembly-source/golden-assemble.sh" ] || missing="$missing hao-kit/assembly-source/golden-assemble.sh"
[ -x "$HAOKIT/py-x86_64/bin/python3.12" ] || missing="$missing hao-kit/py-x86_64/bin/python3.12"
[ -d "$HAOKIT/hooks" ] || missing="$missing hao-kit/hooks/"
[ -d "$HAOKIT/post" ] || missing="$missing hao-kit/post/"
if [ -n "$missing" ]; then
    echo "execute: hao relocatable kit is not staged in this kit; missing:$missing" >&2
    echo "Stage it with golden-run --stage-kit (consumes this kit's inputs and" >&2
    echo "self-built rows) and rebuild the kit with build-installer-kit.py --hao-kit." >&2
    echo "Stopping before any write to /dev/$TARGET_DISK." >&2
    exit 3
fi
# The prelinked set kc-hook installs must be the verified one.
hook_prelinked=""
for d in "$HAOKIT"/hooks/*/prelinked; do
    [ -f "$d/prelinked.json" ] && hook_prelinked="$d" && break
done
if [ -z "$hook_prelinked" ]; then
    echo "hao-kit hooks carry no prelinked/ KC set; Recovery cannot link it" >&2
    echo "(kmutil kernel-only). Re-stage with prelinked KC, or --no-prelinked-kc" >&2
    echo "staging on a builder that links as root. Stopping before any write." >&2
    exit 3
fi
"$PYBIN" - "$KIT/self-built/prelinked/prelinked.json" "$hook_prelinked/prelinked.json" <<'PY'
import json, sys
a = json.load(open(sys.argv[1])); b = json.load(open(sys.argv[2]))
if a.get("files") != b.get("files") or a.get("kernel_sha256") != b.get("kernel_sha256"):
    print("hao-kit prelinked set differs from the verified self-built set")
    sys.exit(1)
print("hao-kit prelinked set matches self-built set")
PY

# FAT32 kit volumes carry oversize files as .partNNN splits; the hao
# pipeline opens the original paths and writes through some of them, so
# materialize a real local copy of hao-kit on the work volume with split
# files rejoined in place. (A symlink forest failed: finalize hit
# "Too many levels of symbolic links" in the extensions donor tree.)
if find "$HAOKIT" -name '*.part[0-9][0-9][0-9]' -print -quit 2>/dev/null | grep -q .; then
    echo "materializing local hao-kit (real copy + rejoined splits)"
    rm -rf "$WORK/hao-kit-local"
    ditto "$HAOKIT" "$WORK/hao-kit-local"
    "$PYBIN" - "$WORK/hao-kit-local" <<'PYEOF'
import os, shutil, sys
dst = sys.argv[1]
parts = {}
for root, dirs, files in os.walk(dst):
    for name in files:
        if len(name) > 8 and name[-8:-3] == ".part" and name[-3:].isdigit():
            orig, idx = name[:-8], name[-3:]
            parts.setdefault(os.path.join(root, orig), []).append(
                (int(idx), os.path.join(root, name)))
for orig, lst in sorted(parts.items()):
    lst.sort()
    print("rejoin", orig, len(lst), "parts")
    with open(orig, "wb") as fh:
        for _, sp in lst:
            with open(sp, "rb") as pf:
                shutil.copyfileobj(pf, fh, 1 << 20)
    for _, sp in lst:
        os.unlink(sp)
PYEOF
    HAOKIT="$WORK/hao-kit-local"
fi

# Post-assembly fixup prerequisites are checked BEFORE the target disk
# is erased: discovering a missing fixup script or codesign afterwards
# would leave an assembled system with placeholder icons and no way to
# patch it in this run.
[ -f "$ICON_FIXUP" ] || {
    echo "kit has no scripts/fixup-iconservicesagent.py; rebuild the kit" >&2
    echo "(build-installer-kit.py stages it). Stopping before any write." >&2
    exit 3; }
for tool in "$DISKUTIL" "$BLESS" "$MOUNT" "${GG_CODESIGN:-codesign}"; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "required Recovery tool not found: $tool" >&2
        echo "Stopping before any write to /dev/$TARGET_DISK." >&2
        exit 3; }
done

LOCAL="$WORK/local"
mkdir -p "$LOCAL"
echo "== assemble: golden-assemble.sh $HAOKIT $LOCAL --disk $TARGET_DISK =="
set -- sh "$HAOKIT/assembly-source/golden-assemble.sh" "$HAOKIT" "$LOCAL" \
    --disk "$TARGET_DISK" --confirm-disk "$TARGET_DISK" --no-cryptex-cache
[ -z "$RESUME" ] || set -- "$@" --resume "$RESUME"
"$@"

# Post-assembly ESP fixup: the target ESP config is generated by the hao
# generic recipe and enables AppleIntelCPUPowerManagement(+Client).
# Measured 2026-12-10: with that pair enabled the first boot spins in
# the kernel after launchd dyld ignition (hao never starts); disabling
# it (plus DummyPowerManagement) boots to Setup Assistant/desktop.
echo "== ESP fixup: disable AICPM pair, DummyPowerManagement =="
ESP_PART=$("$DISKUTIL" list -plist "/dev/$TARGET_DISK" | "$PYBIN" -c '
import plistlib, sys
d = plistlib.loads(sys.stdin.buffer.read())
for disk in d.get("AllDisksAndPartitions", []):
    for part in disk.get("Partitions", []):
        if part.get("Content") == "EFI":
            print(part["DeviceIdentifier"]); raise SystemExit
sys.exit(1)
') || { echo "no EFI partition on $TARGET_DISK" >&2; exit 1; }
"$DISKUTIL" mount "$ESP_PART" >/dev/null
ESP_MNT=$("$DISKUTIL" info -plist "$ESP_PART" | "$PYBIN" -c '
import plistlib, sys
print(plistlib.loads(sys.stdin.buffer.read())["MountPoint"])
')
"$PYBIN" - "$ESP_MNT/EFI/OC/config.plist" <<'PYEOF2'
import plistlib, sys
path = sys.argv[1]
with open(path, "rb") as fh:
    cfg = plistlib.load(fh)
changed = []
for entry in cfg.get("Kernel", {}).get("Add", []):
    if entry.get("BundlePath") in (
            "AppleIntelCPUPowerManagement.kext",
            "AppleIntelCPUPowerManagementClient.kext") and entry.get("Enabled"):
        entry["Enabled"] = False
        changed.append(entry["BundlePath"] + " disabled")
emulate = cfg.setdefault("Kernel", {}).setdefault("Emulate", {})
if emulate.get("DummyPowerManagement") is not True:
    emulate["DummyPowerManagement"] = True
    changed.append("DummyPowerManagement=true")
if changed:
    with open(path, "wb") as fh:
        plistlib.dump(cfg, fh)
print("target ESP fixup: " + (", ".join(changed) or "already applied"))
PYEOF2
"$DISKUTIL" unmount "$ESP_PART" >/dev/null

# Post-assembly iconservicesagent fixup: hao's narrowret table lacks
# _ISProcessIsRoot, so the assembled user agent rejects every peer
# (placeholder icons) unless its ARM cbz test is patched, re-signed and
# the hao stub's carried cdhash rebound (docs/status.md 2026-12-10/11;
# verified by hand via Recovery RW mount + bless snapshot). The ESP
# fixup above is already applied and is not touched here. Any failure
# stops explicitly: the assembled system is left un-blessed by this
# step, never silently half-patched.
echo "== iconservicesagent fixup: patch, re-sign, stub rebind, snapshot =="
SYS_PART=$("$DISKUTIL" apfs list -plist | "$PYBIN" -c '
import plistlib, sys
target = sys.argv[1]
d = plistlib.loads(sys.stdin.buffer.read())
found = []
for container in d.get("Containers", []):
    stores = [s.get("DeviceIdentifier", "") for s in container.get("PhysicalStores", [])]
    if not any(s == target or s.startswith(target + "s") for s in stores):
        continue
    for vol in container.get("Volumes", []):
        if "System" in vol.get("Roles", []):
            found.append(vol["DeviceIdentifier"])
if len(found) != 1:
    print("found %d System volumes on %s (want 1)" % (len(found), target), file=sys.stderr)
    sys.exit(1)
print(found[0])
' "$TARGET_DISK") || {
    echo "cannot identify the target System volume on $TARGET_DISK;" >&2
    echo "assembly and ESP fixup are done, iconservicesagent is NOT patched." >&2
    exit 1; }
SYS_MNT="$WORK/system-rw"
mkdir -p "$SYS_MNT"
# RW mount of the System volume itself (not its boot snapshot), the
# form hao's live patch uses: mount -o nobrowse -t apfs.
"$MOUNT" -o nobrowse -t apfs "/dev/$SYS_PART" "$SYS_MNT" || {
    echo "RW mount of System volume $SYS_PART failed;" >&2
    echo "assembly and ESP fixup are done, iconservicesagent is NOT patched." >&2
    exit 1; }
agent_fail() {
    echo "iconservicesagent fixup failed: $1" >&2
    echo "assembly and ESP fixup are done; no new snapshot was blessed." >&2
    "$DISKUTIL" unmount "$SYS_MNT" >/dev/null 2>&1 || true
    exit 1
}
AGENT="$SYS_MNT/System/Library/CoreServices/iconservicesagent"
[ -f "$AGENT" ] || agent_fail "no $AGENT on the target System volume"
cp "$AGENT" "$WORK/iconservicesagent.orig" || agent_fail "cannot back up the agent"
"$PYBIN" "$ICON_FIXUP" "$WORK/iconservicesagent.orig" \
    "$WORK/iconservicesagent.patched" || agent_fail "patch/re-sign/rebind refused (above)"
# Write in place: same inode, mode and owner as the assembled agent.
cat "$WORK/iconservicesagent.patched" > "$AGENT" || agent_fail "cannot write $AGENT"
cmp -s "$WORK/iconservicesagent.patched" "$AGENT" || agent_fail "written agent differs from patched copy"
# Intel bless refuses snapshot options without --bootefi (golden-image.py
# snapshot_command); the OCLP form also finds Preboot itself.
case "$(uname -m)" in
    x86_64) "$BLESS" --folder "$SYS_MNT/System/Library/CoreServices" \
                --bootefi --create-snapshot || agent_fail "bless --create-snapshot failed" ;;
    *)      "$BLESS" --mount "$SYS_MNT" --create-snapshot \
                || agent_fail "bless --create-snapshot failed" ;;
esac
"$DISKUTIL" unmount "$SYS_MNT" >/dev/null || {
    echo "warning: could not unmount $SYS_MNT; unmount it before rebooting" >&2; }
echo "iconservicesagent fixup: patched agent blessed as the boot snapshot"

echo "assembly finished. Set the startup disk to the new System volume and reboot"
echo "through the target disk's OpenCore ESP (golden-image.py exported it)."
