#!/bin/sh
# Run in Tahoe Recovery Terminal: sh /Volumes/GGKIT/gg-run.sh
# Selects work/target disks BY SIZE (enumeration order flips between
# boots; guessing diskN erased the installer image once). Installer
# disk carries GGKIT and is never a candidate.
set -u
# Tahoe Recovery lacks libpanel/libncurses that kit CPython links;
# gg-libs carries ncurses-5.9 builds renamed to the 5.4 install names.
export DYLD_LIBRARY_PATH="/Volumes/GGKIT/gg-libs${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
WORKDISK=""; TARGET=""
# Scan past disk3: with the installer overlay, BaseSystem image,
# LSMPAYLOAD USB and synthesized APFS containers attached, the
# target/work disks enumerate as disk4+ (measured 2026-12-17:
# work=disk0 171.8, installer=disk1, target=disk4 85.9; the old
# disk0-disk3 loop reported "disk selection failed" and assembly
# never started).
for d in disk0 disk1 disk2 disk3 disk4 disk5 disk6 disk7 disk8 disk9; do
  sz=$(diskutil info "$d" 2>/dev/null | awk '/Disk Size:/{print $3}')
  echo "$d size=$sz"
  case "$sz" in
    171.8|214.7) WORKDISK="$d" ;;
    85.9) TARGET="$d" ;;
  esac
done
echo "work=$WORKDISK target=$TARGET"
[ -n "$WORKDISK" ] && [ -n "$TARGET" ] || { echo "disk selection failed"; exit 1; }
[ -f /Volumes/GGKIT/kit.json ] || { echo "GGKIT not mounted"; exit 1; }
# Do not erase even the work disk for a kit that cannot install ARM apps.
for f in "${GG_ARM64_INSTALL:-/Volumes/GGKIT/scripts/install-guest-toolchain.sh}" \
         "${GG_ARM64_TOOLCHAIN:-/Volumes/GGKIT/arm64-toolchain}/toolchain.json"; do
  [ -f "$f" ] || { echo "kit is missing post-assembly fixup file: $f"; exit 3; }
done
# installer disk must differ from both
inst=$(df /Volumes/GGKIT | awk 'NR==2{print $1}')
case "$inst" in
  "/dev/${WORKDISK}"*|"/dev/${TARGET}"*) echo "kit is on work/target disk: $inst"; exit 1 ;;
esac
diskutil eraseDisk JHFS+ GGWORK "$WORKDISK" || exit 1
ls /Volumes
ACCOUNT_ARG=""
if [ -f /Volumes/LSMPAYLOAD/lsm-offline-setup.sh ]; then
  ACCOUNT_ARG="--account-payload /Volumes/LSMPAYLOAD"
  echo "account payload: /Volumes/LSMPAYLOAD"
fi
# shellcheck disable=SC2086
nohup sh -c '
  sh /Volumes/GGKIT/scripts/recovery-install.sh "$@"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo LSM_INSTALL_OK
  else
    echo "LSM_INSTALL_FAILED:$rc"
  fi
  exit "$rc"
' gg-install --kit /Volumes/GGKIT \
  --target-disk "$TARGET" --work /Volumes/GGWORK/gg-local \
  $ACCOUNT_ARG \
  --execute --i-understand-this-erases-the-target \
  > /Volumes/GGWORK/install.log 2>&1 &
echo "install started pid $! target=$TARGET"
