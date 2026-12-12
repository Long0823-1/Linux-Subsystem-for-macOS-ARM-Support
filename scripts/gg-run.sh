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
for d in disk0 disk1 disk2 disk3; do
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
nohup sh /Volumes/GGKIT/scripts/recovery-install.sh --kit /Volumes/GGKIT \
  --target-disk "$TARGET" --work /Volumes/GGWORK/gg-local \
  $ACCOUNT_ARG \
  --execute --i-understand-this-erases-the-target \
  > /Volumes/GGWORK/install.log 2>&1 &
echo "install started pid $! target=$TARGET"
