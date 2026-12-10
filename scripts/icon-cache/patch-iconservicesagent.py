#!/usr/bin/env python3
"""Patch iconservicesagent's _ISProcessIsRoot test: cbz w0 -> tbz w0,#0.

Root cause (2026-12-10, macOS 27.2.1/26B131 under hao): the native x86_64
IconServices _ISProcessIsRoot returns BOOL in AL only; EAX upper bits are
garbage (measured 0x5000 for uid 501 in both Golden Gate and Tahoe). The
arm64 caller does `cbz w0` after the call, expecting a zero-extended BOOL.
hao's bridge passes the full EAX through because _ISProcessIsRoot (a private
framework function) is missing from hao-runtime's narrowret table
(src/narrowret_gen.inc, generated from SDK imports). The user agent therefore
believes it is root and rejects every peer with effective uid > 500:
Finder/Dock/System Settings get NSXPCConnectionInterrupted (4097), app icons
stay placeholders, Finder spins retrying.

The proper fix is in hao-runtime: add _ISProcessIsRoot (and
_ISShouldSkipCacheForIcon) to the narrow-return table with kind 'B' and
rebuild the payload. This script is the assembly-time workaround: in both
ARM slices of iconservicesagent, change the `cbz w0` after the
_ISProcessIsRoot call to `tbz w0,#0`, which tests only the BOOL bit. The
root agent (uid 0, BOOL=1) still rejects uid>500 peers; the user agent
(BOOL=0) accepts them. After patching, the binary must be re-signed and the
hao stub's carried ARM cdhash updated (hao-embed), or hao refuses to start
it ("its ARM code is not the code its x86_64 slice was made for").

Usage: patch-iconservicesagent.py <path-to-iconservicesagent-copy>
The file is patched in place. Each ARM slice must contain exactly one
cbz w0 followed within 32 bytes by `cmp w0,#0x1f4` (the peer uid check).
"""
import struct
import sys

CBZ = bytes.fromhex("a0000034")   # cbz w0, +0x14
CMP = bytes.fromhex("1fd00771")   # cmp w0, #0x1f4 (500)


def main(path):
    d = bytearray(open(path, "rb").read())
    magic, nfat = struct.unpack_from(">II", d, 0)
    if magic != 0xCAFEBABE:
        sys.exit(f"not a fat Mach-O: magic {magic:#x}")
    patched = []
    for i in range(nfat):
        cputype, sub, off, size, _align = struct.unpack_from(">iiIII", d, 8 + i * 20)
        if (cputype & 0xFFFFFFFF) != 0x100000C:  # arm64 slices only
            continue
        sl = bytes(d[off:off + size])
        hits = []
        pos = 0
        while True:
            idx = sl.find(CBZ, pos)
            if idx < 0:
                break
            if CMP in sl[idx:idx + 32]:
                hits.append(idx)
            pos = idx + 4
        if len(hits) != 1:
            sys.exit(f"slice {i} (subtype {sub & 0xFFFFFFFF:#x}): "
                     f"expected 1 cbz/cmp site, found {len(hits)}")
        p = off + hits[0]
        d[p + 3] = 0x36  # cbz w0 -> tbz w0,#0 (same offset)
        patched.append(p)
        print(f"slice {i}: patched at file offset {p} (slice offset {hits[0]:#x})")
    if not patched:
        sys.exit("no ARM slices found")
    open(path, "wb").write(d)
    print(f"patched {len(patched)} slice(s) in {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
