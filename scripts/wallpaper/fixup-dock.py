#!/usr/bin/env python3
"""Dock wallpaper fixup: patch + re-sign + stub rebind (icon-cache machinery).

  fixup-dock.py IN OUT [--codesign PATH]

IN is the installed (hao-embedded) Dock. Three changes per ARM slice:

1. `spaceBecameFirst:onDisplay:`'s spacesSpansDisplays gate
   (tbz w0,#0,+0x64) becomes an unconditional branch, so
   Wallpaper.Manager.makeFirstSpace is supplied even though
   spacesSpansDisplays reads true on the single Golden Gate display.
2. The objc stub for the `spacesSpansDisplays` selector returns NO
   (mov w0,#0; ret), so every other Dock gate that branches on it
   (handleDisplayReconfig included) takes the per-display path.
   The stub byte pattern is slice-specific (selref page differs);
   a slice must match the gate plus exactly one stub pattern.
3. WallpaperAgentDesktopPictureManager.activate's epilogue branches
   into a cave that fires `[self spaceBecameFirst:onDisplay:]` once
   with the current first user space uuid and main display uuid,
   exactly as the four existing callers do. Dock has no path that
   notifies the current first space at startup, so without this the
   WallpaperAgent client assertion is never taken and the desktop
   wallpaper stays black. The cave reuses the (now unreachable)
   "Bypassing wallpaper window creation in the Dock" os_log block:
   its cbz becomes an unconditional branch over it. Arguments come
   from existing routes only ([[gSpaces
   firstUserSpaceForDisplay:CGMainDisplayID()] uuid] and the
   internal displayUUIDString helper); a nil display uuid skips
   silently. Side effect: that one log line disappears.

Re-signing and hao stub cdhash rebinding are
scripts/icon-cache/fixup-iconservicesagent.py's, unchanged.
Refuses unless every site is found exactly once (or already patched).
"""
import importlib.util
import sys
from pathlib import Path

_here = Path(__file__).resolve().parent
_candidates = (_here / "fixup-iconservicesagent.py",
               _here.parent / "icon-cache" / "fixup-iconservicesagent.py")
_spec = importlib.util.spec_from_file_location(
    "fixup_iconservicesagent",
    next(p for p in _candidates if p.is_file()))
fix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fix)

RET_NO = bytes.fromhex("00008052c0035fd6")  # mov w0,#0; ret
SITES = [
    # spaceBecameFirst gate: tbz w0,#0,+0x64 -> b +0x64
    (bytes.fromhex("20030036b98773a9e00319aa"),
     bytes.fromhex("19000014b98773a9e00319aa")),
    # spacesSpansDisplays objc stub, ARM slice 0
    (bytes.fromhex("410600f021e046f9110500b031220b91300240f9"
                   "110a1fd7200020d4200020d4"),
     RET_NO + bytes.fromhex("110500b031220b91300240f9"
                            "110a1fd7200020d4200020d4")),
    # spacesSpansDisplays objc stub, ARM slice 1
    (bytes.fromhex("410600f021e046f9110500b031420b91300240f9"
                   "110a1fd7200020d4200020d4"),
     RET_NO + bytes.fromhex("110500b031420b91300240f9"
                            "110a1fd7200020d4200020d4")),
    # activate: cbz over os_log block + cave, ARM slice 0 (112B)
    (bytes.fromhex("80030034400080520100809299570594fb0300aa1f000079"
                   "e0f8ffb000000091630c009063002091421f0012e10314aa"
                   "e4031baa450080527a530594e0031baa0100809202008092"
                   "8e570594e00314aa9c550594088f40f8e00319aae10317aa"
                   "f10318aa119fe0f211093fd709000014"),
     bytes.fromhex("1c000014fe0f1ff86e4a0594f703002a281200d000f145f9"
                   "e203172ad67205942da10594f50300aae003172ae3e60494"
                   "810100b4f80301aab2410594f60300aae00318aa9b560594"
                   "e00313aae20315aae30316aa709b0594e00316aa99550594"
                   "fe0741f8bf4301d116000014200020d4")),
    # activate: cbz over os_log block + cave, ARM slice 1 (112B)
    (bytes.fromhex("800300344000805201008092f72a0594fb0300aa1f000079"
                   "00f9ffd000000091030c00b063002991421f0012e10314aa"
                   "e4031baa45008052d8260594e0031baa0100809202008092"
                   "ec2a0594e00314aafa280594088f40f8e00319aae10317aa"
                   "f10318aa119fe0f211093fd709000014"),
     bytes.fromhex("1c000014fe0f1ff8cc1d0594f703002ac81100f000f145f9"
                   "e203172a374605948e740594f50300aae003172a09bd0494"
                   "810100b4f80301aa10150594f60300aae00318aaf9290594"
                   "e00313aae20315aae30316aad16e0594e00316aaf7280594"
                   "fe0741f8bf4301d116000014200020d4")),
    # activate epilogue hook -> b cave, ARM slice 0 (16B context)
    (bytes.fromhex("e00314aa82550594bf4301d1fd7b45a9"),
     bytes.fromhex("e00314aa82550594d2ffff17fd7b45a9")),
    # activate epilogue hook -> b cave, ARM slice 1 (16B context)
    (bytes.fromhex("e00314aae0280594bf4301d1fd7b45a9"),
     bytes.fromhex("e00314aae0280594d2ffff17fd7b45a9")),
]


def patch_arm(mo):
    out = bytearray(mo)
    already = True
    matched = 0
    for gate, patched in SITES:
        def sites(pat):
            hits, p = [], 0
            while True:
                i = mo.find(pat, p)
                if i < 0:
                    return hits
                hits.append(i)
                p = i + 4
        g, p = sites(gate), sites(patched)
        if len(g) == 1 and not p:
            out[g[0]:g[0] + len(gate)] = patched
            already = False
            matched += 1
        elif len(p) == 1 and not g:
            matched += 1
        elif not g and not p:
            pass  # stub pattern belongs to the other slice
        else:
            raise fix.Refused(
                "expected exactly one site, found gate=%d patched=%d"
                % (len(g), len(p)))
    if matched < 4:
        raise fix.Refused("matched only %d sites" % matched)
    return bytes(out), already


fix.patch_arm = patch_arm

if __name__ == "__main__":
    raise SystemExit(fix.main())
