#!/bin/sh
# Install the arm64-app guest toolchain + identity registry skeleton
# onto a target Data volume (Recovery post-assembly fixup, offline
# setup/repair, guest-agent install -- all call this same script).
#
#   install-guest-toolchain.sh --toolchain DIR --data-volume DIR \
#       --system-volume DIR [--python PYBIN]
#
# Tahoe is a complete no-op: without /usr/libexec/hao on the System
# volume there is no hao runtime to prepare apps for, and nothing is
# written. On GoldenGate it installs, root-owned:
#   <Data>/usr/local/lib/lsm/hao-embed/  (whole; the preparer's
#       default toolchain dir, symlinked from LSM/arm64-toolchain)
#   <Data>/Library/Application Support/LSM/hao-app-identities
#       (created empty if absent; an existing registry is NEVER
#        overwritten -- it is the preparer's state)
#   <Data>/Library/Application Support/LSM/arm64-identity-policy.json
#   <Data>/Library/Application Support/LSM/originals/  (0700)
# The registry directory chain must satisfy the reader (root-owned,
# not group/other-writable, no symlinks, no ACLs), so modes are set
# explicitly here. The toolchain manifest's hashes are verified
# before anything is copied.
set -eu

TOOLCHAIN="" DATA="" SYSTEM="" PYBIN="python3"
while [ $# -gt 0 ]; do
    case "$1" in
        --toolchain) TOOLCHAIN="$2"; shift 2 ;;
        --data-volume) DATA="$2"; shift 2 ;;
        --system-volume) SYSTEM="$2"; shift 2 ;;
        --python) PYBIN="$2"; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
[ -n "$TOOLCHAIN" ] && [ -n "$DATA" ] && [ -n "$SYSTEM" ] || {
    echo "usage: $0 --toolchain DIR --data-volume DIR --system-volume DIR [--python PYBIN]" >&2
    exit 2; }

if [ ! -e "$SYSTEM/usr/libexec/hao" ]; then
    echo "arm64-app toolchain: no /usr/libexec/hao on the System volume (Tahoe); no-op"
    exit 0
fi
[ -f "$TOOLCHAIN/toolchain.json" ] || {
    echo "no toolchain.json in $TOOLCHAIN" >&2; exit 1; }

"$PYBIN" - "$TOOLCHAIN" <<'PY'
import hashlib, json, os, sys
root = sys.argv[1]
manifest = json.load(open(os.path.join(root, "toolchain.json")))
if not manifest.get("hao_runtime_commit"):
    sys.exit("toolchain.json records no hao_runtime_commit")
listed = set()
for f in manifest.get("files", []):
    rel = f["path"]
    if rel.startswith("/") or ".." in rel.split("/"):
        sys.exit(f"toolchain manifest path escapes root: {rel}")
    listed.add(rel)
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        sys.exit(f"toolchain file absent: {f['path']}")
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    if h != f["sha256"]:
        sys.exit(f"toolchain hash mismatch: {f['path']}")
for dirpath, _dirs, names in os.walk(root):
    for n in names:
        rel = os.path.relpath(os.path.join(dirpath, n), root)
        if rel != "toolchain.json" and rel not in listed:
            sys.exit(f"toolchain file not in manifest: {rel}")
print("arm64-app toolchain verified: hao-runtime %s, %d files"
      % (manifest["hao_runtime_commit"][:12], len(manifest["files"])))
PY

LSM_DIR="$DATA/Library/Application Support/LSM"
if [ -L "$LSM_DIR" ] || [ -L "$LSM_DIR/hao-app-identities" ]; then
    echo "refusing symlinked registry path under $LSM_DIR" >&2; exit 1
fi
mkdir -p "$LSM_DIR" "$DATA/Library/Application Support"
chmod 755 "$DATA/Library" "$DATA/Library/Application Support" "$LSM_DIR" 2>/dev/null || true

# Replace the toolchain whole (staging beside it, then rename), so a
# half-copied toolchain is never the live one.
TC_PARENT="$DATA/usr/local/lib/lsm"
mkdir -p "$TC_PARENT"
STAGE="$TC_PARENT/.hao-embed.new.$$"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$TOOLCHAIN/." "$STAGE/"
# Unpack the guest Python beside the embed tool; the preparer runs
# hao-embed with this interpreter, never the CLT shim.
if [ -f "$STAGE/python.tar.gz" ]; then
    mkdir -p "$STAGE/python"
    tar --no-same-owner -xzf "$STAGE/python.tar.gz" -C "$STAGE/python" --strip-components=1
    rm -f "$STAGE/python.tar.gz"
fi
chmod -R a+rX "$STAGE"
# Root preparer executes this tree: nothing group/other-writable.
chmod -R go-w "$STAGE"
find "$STAGE" -perm -6000 -exec chmod a-s {} + 2>/dev/null || true
chmod 755 "$STAGE/hao-embed" "$STAGE/bin/ld64.lld" "$STAGE/bin/lld" \
          "$STAGE/build/hao-stub" "$STAGE/registry.py" 2>/dev/null || true
rm -rf "$TC_PARENT/hao-embed.old"
[ ! -e "$TC_PARENT/hao-embed" ] || mv "$TC_PARENT/hao-embed" "$TC_PARENT/hao-embed.old"
mv "$STAGE" "$TC_PARENT/hao-embed"
rm -rf "$TC_PARENT/hao-embed.old"
rm -rf "$LSM_DIR/arm64-toolchain"
ln -s "../../../usr/local/lib/lsm/hao-embed" "$LSM_DIR/arm64-toolchain"

# Registry: create empty if absent, never overwrite. 0644 root-owned
# is what the reader requires (group/other must not write).
if [ ! -e "$LSM_DIR/hao-app-identities" ]; then
    printf '# hao-app-identities: LSM privileged preparer only\n' \
        > "$LSM_DIR/hao-app-identities"
    echo "arm64-app registry created (empty)"
else
    echo "arm64-app registry kept (existing)"
fi
chmod 644 "$LSM_DIR/hao-app-identities"

# Quarantine / TCC policy the preparer enforces (docs/arm64-app-identity.md):
# quarantine is never stripped silently; TCC grants are never minted,
# only matched through the requirement bridge or migrated.
cat > "$LSM_DIR/arm64-identity-policy.json" <<'EOF'
{
  "format": 1,
  "quarantine": "never-strip-silently",
  "gatekeeper": "embedded-stub-is-adhoc-spctl-refuses; prepare only after user approval record, keep quarantine xattr on the bundle",
  "tcc": "requirement-bridge-first; migrate existing grants only; never auto-grant",
  "registry": "/Library/Application Support/LSM/hao-app-identities",
  "toolchain": "/Library/Application Support/LSM/arm64-toolchain"
}
EOF
chmod 644 "$LSM_DIR/arm64-identity-policy.json"

mkdir -p "$LSM_DIR/originals"
chmod 700 "$LSM_DIR/originals"

if [ "${LSM_ARM64_TEST:-}" != "1" ]; then
    chown -R root:wheel "$TC_PARENT/hao-embed" "$LSM_DIR/hao-app-identities" \
        "$LSM_DIR/arm64-identity-policy.json" "$LSM_DIR/originals" "$LSM_DIR"
fi
echo "arm64-app toolchain installed: /usr/local/lib/lsm/hao-embed"
