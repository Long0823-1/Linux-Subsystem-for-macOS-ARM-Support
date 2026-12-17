#!/usr/bin/env python3
"""clang-driver shim for hao-embed in the guest (no CLT clang/SDK).

hao-embed relinks stubs through one known clang invocation; this shim
translates exactly that shape to a direct ld64.lld call and refuses
anything else. -lSystem resolves to the toolchain's sdk/libSystem.tbd
(generated from stub.o's undefined symbols by
build-guest-toolchain.py). The patched hao-embed --ld64-lld route
does the same translation internally; this shim keeps an unpatched
hao-embed working when the preparer puts toolchain/bin first in PATH.

Toolchain root: $LSM_HAO_TOOLCHAIN, else this file's parent's parent.
ld64.lld: $LSM_LD64_LLD, else <toolchain>/bin/ld64.lld.
"""
import os
import subprocess
import sys


def translate(argv, toolchain):
    """clang argv (without argv0) -> ld64.lld argv (without argv0).
    Raises ValueError on anything outside the known shape."""
    out = []
    minos = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-arch":
            if argv[i + 1] != "x86_64":
                raise ValueError(f"arch {argv[i + 1]}")
            out += ["-arch", "x86_64"]
            i += 2
        elif a.startswith("-mmacosx-version-min="):
            minos = a.split("=", 1)[1]
            i += 1
        elif a == "-lSystem":
            out.append(os.path.join(toolchain, "sdk", "libSystem.tbd"))
            i += 1
        elif a.startswith("-Wl,"):
            out += a[4:].split(",")
            i += 1
        elif a == "-o":
            out += ["-o", argv[i + 1]]
            i += 2
        elif a.startswith("-L") or a.startswith("-l") or a.endswith(".tbd") \
                or a.endswith(".o"):
            out.append(a)
            i += 1
        else:
            raise ValueError(f"unexpected clang argument {a!r}")
    if minos is None:
        raise ValueError("no -mmacosx-version-min")
    if "-arch" not in out:
        raise ValueError("no -arch")
    # -platform_version goes right after -arch x86_64.
    i = out.index("-arch") + 2
    return out[:i] + ["-platform_version", "macos", minos, minos] + out[i:]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    toolchain = os.environ.get("LSM_HAO_TOOLCHAIN") or os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))
    lld = os.environ.get("LSM_LD64_LLD") or os.path.join(
        toolchain, "bin", "ld64.lld")
    try:
        args = translate(argv, toolchain)
    except (ValueError, IndexError) as e:
        print(f"hao clang shim: {e}", file=sys.stderr)
        return 2
    if not os.path.isfile(lld):
        print(f"hao clang shim: ld64.lld missing: {lld}", file=sys.stderr)
        return 2
    return subprocess.run([lld] + args).returncode


if __name__ == "__main__":
    raise SystemExit(main())
