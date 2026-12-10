#!/usr/bin/env python3
"""WallpaperAgent wallpaper fixup: patch + re-sign + stub rebind.

  fixup-wallpaperagent.py IN OUT [--codesign PATH]

IN is the installed (hao-embedded) WallpaperAgent. Three defects on
Golden Gate, all patched here:

1. The export controller computes the wallpaper to export for the
   login window; it bails with "missing main display" / "missing
   resolved first space on main display" because DisplaySpacesInfo
   carries no resolved first space. Both bail-out branches (b.ne to
   the success path) become unconditional branches, so export falls
   through with the SystemDefault/allDisplays choice already in hand
   instead of returning an error.

2. The coordinator compares the new ContentSettings state against
   the current one with a dedicated equality function (its only
   eight callers are the eight "No rebuild needed - state is
   unchanged" sites). On Golden Gate the initial state and every
   supplied state compare equal (no resolved display/space), so
   surfaces are never rebuilt. The equality function is stubbed to
   return false, forcing a rebuild on every coordinator update.

Note: the patched binary must run from inside a .app bundle
(POSIXSpawnType=App); a bare copy crash-loops with code-signature
error -67030. In the System volume it replaces the bundle
executable in place, which satisfies this.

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

SITES = [
    # missing main display: b.ne +0xe8 -> b +0xe8
    (bytes.fromhex("41070054f80319aaa08356f8"),
     bytes.fromhex("3a000014f80319aaa08356f8")),
    # missing resolved first space: ldp; b.ne +0x128 -> ldp; b +0x128
    (bytes.fromhex("bb6777a941090054a08356f8"),
     bytes.fromhex("bb6777a94a000014a08356f8")),
]

# ContentSettings equality entry, one pattern per ARM slice (the
# pacibsp encoding differs): keep pacibsp, then mov w0,#0; ret.
REBUILD_SITES = [
    (bytes.fromhex("7f2303d5e2031eaaf3b2fb97"),
     bytes.fromhex("7f2303d500008052c0035fd6")),
    (bytes.fromhex("fea7c1dae2031eaa99ebfb97"),
     bytes.fromhex("fea7c1da00008052c0035fd6")),
]


def _sites(mo, pat):
    hits, p = [], 0
    while True:
        i = mo.find(pat, p)
        if i < 0:
            return hits
        hits.append(i)
        p = i + 4


def patch_arm(mo):
    out = bytearray(mo)
    already = True
    for gate, patched in SITES:
        g, p = _sites(mo, gate), _sites(mo, patched)
        if len(g) == 1 and not p:
            out[g[0]:g[0] + len(gate)] = patched
            already = False
        elif len(p) == 1 and not g:
            pass
        else:
            raise fix.Refused(
                "expected exactly one site, found gate=%d patched=%d"
                % (len(g), len(p)))
    matched = 0
    for gate, patched in REBUILD_SITES:
        g, p = _sites(mo, gate), _sites(mo, patched)
        if len(g) == 1 and not p:
            out[g[0]:g[0] + len(gate)] = patched
            already = False
            matched += 1
        elif len(p) == 1 and not g:
            matched += 1
        elif not g and not p:
            pass
        else:
            raise fix.Refused(
                "rebuild site gate=%d patched=%d" % (len(g), len(p)))
    if matched != 1:
        raise fix.Refused("rebuild site matched %d" % matched)
    return bytes(out), already


fix.patch_arm = patch_arm

if __name__ == "__main__":
    raise SystemExit(fix.main())
