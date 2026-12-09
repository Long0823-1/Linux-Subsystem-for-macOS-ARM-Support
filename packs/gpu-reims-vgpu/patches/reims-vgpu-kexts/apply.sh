#!/bin/sh
# reims-vgpu-kexts (post, after opencore-generic; pack gpu-reims-vgpu): the reims-vgpu guest kext set
# (Graft, ReimsGraphics, RgfxGate) into the ESP's OpenCore, with their Kernel > Add entries.
# Interface follows hao's opencore-generic apply.sh: $P is this recipe's directory (inputs under
# $P/inputs/<row>), $ESP is the mounted EFI partition.
set -eu
PY=${OCLP_PYTHON:-python3}
"$PY" -I "$P/src/apply.py" "$ESP" "$P/inputs/reims_vgpu_guest_set"
# plutil is macOS-only; the assembly runs on a Mac, but keep Linux static checks runnable.
if command -v plutil >/dev/null 2>&1; then
 plutil -lint "$ESP/EFI/OC/config.plist"
fi
