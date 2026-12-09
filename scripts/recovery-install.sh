#!/bin/sh
# Golden Gate self-installer: run INSIDE the target VM's Tahoe Recovery
# (Terminal), with the kit volume mounted. Tahoe is never installed; its
# Recovery is only the assembly environment. Default is a dry run that
# checks the kit and prints the plan -- it writes nothing.
#
#   sh recovery-install.sh --kit /Volumes/GGKIT [--target /Volumes/<target>]
#   sh recovery-install.sh --kit /Volumes/GGKIT --target /Volumes/<target> \
#       --execute --i-understand-this-erases-the-target
#
# Assembly order (docs/self-installer.md):
#   1. verify kit.json completeness + every staged file's sha256
#   2. unpack kit Python (x86_64) -- Recovery has no usable Python 3.12+
#   3. patches.py plan generic (+gpu-reims-vgpu) must succeed
#   4. materialize Golden Gate System/Data on the target volume
#      (hao pipeline; firmlinks + boot snapshot are created here, in Recovery)
#   5. install prelinked Boot/System KC (Recovery kmutil is kernel-only,
#      so the kit's prelinked KC is installed, sha256-checked)
#   6. kc-binder bind against that Boot KC -> kernel repairs + commpage
#      table stamp into IntelCommpage.kext
#   7. OpenCore ESP: generic base + hao-opencore repairs + reims-vgpu
#      kext set (packs/gpu-reims-vgpu apply, set.toml sha256-checked)
# Steps 4-7 need the hao pipeline assembly entry point; until that is
# wired for a Recovery-only run this script stops after step 3 in
# --execute mode too, saying so. It never guesses a target volume.
set -eu

KIT=""
TARGET=""
EXECUTE=0
CONFIRM=0
while [ $# -gt 0 ]; do
    case "$1" in
        --kit) KIT="$2"; shift 2 ;;
        --target) TARGET="$2"; shift 2 ;;
        --execute) EXECUTE=1; shift ;;
        --i-understand-this-erases-the-target) CONFIRM=1; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
[ -n "$KIT" ] || { echo "usage: $0 --kit /Volumes/<kit> [--target /Volumes/<target>]" >&2; exit 2; }
[ -f "$KIT/kit.json" ] || { echo "no kit.json in $KIT -- not a kit volume" >&2; exit 1; }

echo "== environment =="
uname -a || true
sw_vers 2>/dev/null || echo "(not macOS: dry-run checks only)"
echo "kit: $KIT  target: ${TARGET:-<not given>}  execute: $EXECUTE"

# Step 1: kit completeness + hashes. python3 in Recovery is 3.9; keep this
# check 3.9-compatible. The kit Python (3.12) is for the pipeline itself.
python3 - "$KIT" <<'PY'
import hashlib, json, os, sys
kit = sys.argv[1]
data = json.load(open(os.path.join(kit, "kit.json")))
print("kit golden=%s donor=%s profile=%s complete=%s files=%d" % (
    data.get("golden_build"), data.get("donor_build"),
    data.get("profile"), data.get("complete"), len(data.get("files", []))))
for m in data.get("missing", []):
    print("  MISSING", m)
bad = 0
for f in data.get("files", []):
    p = os.path.join(kit, f["path"])
    if not os.path.isfile(p):
        print("  ABSENT", f["path"]); bad += 1; continue
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != f["sha256"]:
        print("  HASH MISMATCH", f["path"]); bad += 1
print("kit check:", "OK" if bad == 0 and data.get("complete") else "NOT READY (%d bad)" % bad)
sys.exit(0 if bad == 0 and data.get("complete") else 1)
PY

echo "== plan =="
cat <<'EOF'
1. kit verified (above)
2. unpack inputs/cpython-3.12.14+20260924-x86_64-apple-darwin-install_only.tar.gz
3. hao-patcher/pipeline/patches.py plan generic (+gpu-reims-vgpu pack)
4. materialize Golden Gate System/Data on target (firmlinks, boot snapshot)
5. install self-built/prelinked Boot+System KC (sha256 vs prelinked.json)
6. kc-binder bind --boot-kc <BootKC> ; stamp IntelCommpage.kext
7. OpenCore ESP: generic + kernel repairs + reims-vgpu kext set
EOF

if [ "$EXECUTE" -eq 0 ]; then
    echo "dry run: nothing written. Re-run with --execute on the target VM."
    exit 0
fi
[ -n "$TARGET" ] || { echo "--execute needs --target /Volumes/<target>" >&2; exit 2; }
[ "$CONFIRM" -eq 1 ] || { echo "--execute needs --i-understand-this-erases-the-target" >&2; exit 2; }
[ -d "$TARGET" ] || { echo "target $TARGET is not a mounted volume" >&2; exit 1; }
case "$TARGET" in
    /|/System|/Volumes/Macintosh\ HD|"$KIT")
        echo "refusing target $TARGET" >&2; exit 1 ;;
esac
echo "execute: steps 4-7 (hao pipeline Recovery assembly) are not wired yet;" >&2
echo "stopping before any write. See docs/self-installer.md blockers." >&2
exit 3
