#!/bin/sh
# Check whether the hao-runtime a kit was built from is still the
# latest upstream. Golden Gate installs must not silently keep using
# an old pinned hao-runtime: LSM's goldengate-kit-check.py performs
# this comparison on every install (manifest hao_runtime_commit vs
# upstream HEAD) and treats a newer upstream as a stale kit.
#
# Usage: check-hao-runtime.sh [RECORDED_COMMIT]
#   With no argument, prints the upstream HEAD only.
# Exit: 0 current (or upstream unreachable: warning), 3 newer
# upstream exists (rebuild the hao payload + kit), 2 usage.
set -u
REPO=${LSM_GG_HAO_RUNTIME_REPO:-https://github.com/lythka/hao-runtime}
RECORDED=${1:-${LSM_GG_HAO_RUNTIME_COMMIT:-}}
HEAD=$(git ls-remote "$REPO" HEAD 2>/dev/null | awk '{print $1}')
if [ -z "$HEAD" ]; then
  echo "hao-runtime upstream unreachable ($REPO); freshness unverified" >&2
  exit 0
fi
echo "hao-runtime upstream HEAD: $HEAD"
[ -n "$RECORDED" ] || exit 0
echo "hao-runtime recorded:      $RECORDED"
if [ "$HEAD" = "$RECORDED" ]; then
  echo "hao-runtime is current."
  exit 0
fi
cat >&2 <<MSG
A newer hao-runtime exists. Do not install with the old pinned one.
Update path:
  1. Build the new hao-runtime in a Tahoe guest (apply patches/
     hao-runtime-*.patch as needed; see docs/hao-runtime-payload.md).
  2. Regenerate the hao payload (tools/hao-image-payload, with
     patches/hao-runtime-app-identities.patch applied so libhao and
     the Security.framework codeid carrier read the app registry)
     and the hao-kit (golden-run --stage-kit).
  3. Rebuild the guest arm64-app toolchain from the same commit
     (scripts/arm64-app-identity/build-guest-toolchain.py) and stage
     the kit: build-installer-kit.py --recovery-only \\
       --hao-runtime-commit $HEAD --arm64-toolchain <dir> ...
     (docs/arm64-app-identity.md).
  4. pack-installer-image.py --split-oversize, then record the
     manifest: goldengate-kit-check.py --write-manifest \\
       --hao-runtime-commit $HEAD
Existing GoldenGate VMs keep the hao-runtime they were assembled
with; updating one means re-running the Recovery assembly with the
new kit (the payload, stub cdhash list and System snapshot are
assembled together, so swapping libhao alone is not supported).
MSG
exit 3
