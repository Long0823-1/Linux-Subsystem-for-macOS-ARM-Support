#!/usr/bin/env python3
"""Dock wallpaper fixup: patch + re-sign + stub rebind (icon-cache machinery).

  fixup-dock.py IN OUT [--codesign PATH]

IN is the installed (hao-embedded) Dock. Two changes per ARM slice:

1. `spaceBecameFirst:onDisplay:`'s spacesSpansDisplays gate
   (tbz w0,#0,+0x64) becomes an unconditional branch, so
   Wallpaper.Manager.makeFirstSpace is supplied even though
   spacesSpansDisplays reads true on the single Golden Gate display.
2. The objc stub for the `spacesSpansDisplays` selector returns NO
   (mov w0,#0; ret), so every other Dock gate that branches on it
   (handleDisplayReconfig included) takes the per-display path.
   The stub byte pattern is slice-specific (selref page differs);
   a slice must match the gate plus exactly one stub pattern.

Re-signing and hao stub cdhash rebinding are
scripts/icon-cache/fixup-iconservicesagent.py's, unchanged.
Refuses unless every site is found exactly once (or already patched).
"""
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "fixup_iconservicesagent",
    Path(__file__).resolve().parent.parent / "icon-cache" /
    "fixup-iconservicesagent.py")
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
    if matched < 2:
        raise fix.Refused("matched only %d sites" % matched)
    return bytes(out), already


fix.patch_arm = patch_arm

if __name__ == "__main__":
    raise SystemExit(fix.main())
