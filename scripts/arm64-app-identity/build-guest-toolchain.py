#!/usr/bin/env python3
"""Assemble the guest arm64-app toolchain the privileged preparer runs.

Layout of the produced directory (installed by
install-guest-toolchain.sh under
/Library/Application Support/LSM/arm64-toolchain):

  toolchain.json          manifest: hao-runtime commit, every file's
                          sha256, ld64.lld provenance
  hao-embed               + hao_codesig.py hao_fat.py hao_macho.py
                          hao_root.py stub_identity_gate.py
  build/hao-stub          stub template (rpaths/minos source)
  build/front/stub.o      relink input
  build/libhao.dylib      (must carry the app-registry reader)
  build/libhao_identity.dylib
  build/libhao_codeid.a   Security.framework carrier input
  build/libSystem.tbd     generated from stub.o's undefined symbols
  bin/ld64.lld, bin/lld   same binary under both names (multi-call)
  bin/clang               driver shim (unpatched hao-embed route)
  sdk/libSystem.tbd       same tbd, for the clang shim
  python.tar.gz           x86_64 CPython install_only tarball
  registry.py             registry format/validation (preparer side)

Inputs are produced where they can be: hao-runtime is built in the
Tahoe guest (docs/hao-runtime-payload.md) with
patches/hao-runtime-app-identities.patch applied on top of the
current upstream HEAD; ld64.lld comes from fetch-ld64-lld.py (LLVM
macOS X64 release) or a local LLVM build; the Python tarball is the
kit's pinned python_x86_64 input. This script only assembles and
verifies -- it refuses a hao-runtime checkout without the patch, a
commit mismatch, or a libhao without the registry reader, so a stale
toolchain cannot be staged silently (the freshness gate compares the
recorded commit with upstream HEAD at install time).
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

EMBED_MODULES = ("hao-embed", "hao_codesig.py", "hao_fat.py",
                 "hao_macho.py", "hao_root.py", "stub_identity_gate.py")
BUILD_INPUTS = ("hao-stub", "front/stub.o", "libhao.dylib",
                "libhao_identity.dylib", "libhao_codeid.a")
# Marker strings the app-identities patch adds; libhao (trust.c) and
# libhao_codeid.a (Security carrier) must both contain them.
REGISTRY_MARKERS = (b"/Library/Application Support/LSM",
                    b"hao-app-identities")
# Marker the export-trie empty-edge patch adds to libhao; without it
# strict-prefix exports never resolve (VLC unresolved imports).
EXPORT_TRIE_MARKER = b"hao-export-trie-empty-edge"
# Markers the VLC/Electron/Homebrew patch adds to libhao (legacy bind
# EOF for Sparkle, absolute-0 __objc_empty_vtable, hao stub argv
# injection from hao-app-launch-args).
VLC_ELECTRON_MARKERS = (b"hao-app-launch-args", b"__objc_empty_vtable")
# Marker the VideoToolbox callback patch adds to libhao (the callback
# record layout name); without it decoded frames are dropped.
VIDEOTOOLBOX_MARKER = b"VTDecompressionOutputCallbackRecord"
# Marker the bare-name dlopen patch adds to libhao; without it OBS
# cannot load its graphics module from Frameworks.
BARE_DLOPEN_MARKER = b"hao-bare-dlopen-runpath"
# Marker the 16 KiB slide patch adds to libhao; without it the VS
# Code renderer brk-crashes in V8 ThreadIsolation.
IMAGE_SLIDE_MARKER = b"hao-image-16k-slide"
# Marker the probe mask query patch adds to libhao; without it Zed
# spins at hao_probe_read8 when the mask changed past the hooks.
PROBE_MASK_MARKER = b"hao-probe-mask-query"
# Marker the OpenGL stackargs patch adds to libhao (the stackargs
# table name); without it OBS preview blits read a garbage filter
# and log GL_INVALID_ENUM every frame.
GL_STACKARGS_MARKER = b"_glBlitFramebuffer"
# Marker the generated-code patch adds to libhao; without it a guest
# JIT's arm64 output (wasmtime in Zed's WASM extensions) reaches the
# native bridge and hao_bridge_refused aborts the process.
GENERATED_CODE_MARKER = b"hao-generated-code-interp"
HERE = Path(__file__).resolve().parent


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git_head(checkout):
    r = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def undefined_symbols(obj, nm):
    """Undefined symbols of a Mach-O object, via nm -u (llvm-nm or nm)."""
    r = subprocess.run([nm, "-u", str(obj)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"{nm} -u {obj} failed: {r.stderr.strip()}")
    syms = []
    for line in r.stdout.splitlines():
        parts = line.split()
        if parts and parts[-1].startswith("_"):
            if not all(c.isalnum() or c in "_$" for c in parts[-1]):
                raise SystemExit(f"unsafe symbol name from nm: {parts[-1]!r}")
            syms.append(parts[-1])
    return sorted(set(syms))


def libsystem_tbd(symbols):
    """Install-name tbd for libSystem exporting exactly the stub
    object's undefined symbols, so ld64.lld binds them two-level to
    libSystem without an SDK. Symbols the stub gets from libhao are
    also listed; ld64.lld prefers the earlier library (libhao is
    linked first), matching the clang route's resolution order."""
    lines = ["--- !tapi-tbd", "tbd-version: 4",
             "targets: [ x86_64-macos ]",
             "install-name: '/usr/lib/libSystem.B.dylib'",
             "current-version: 1356.0.0",
             "compatibility-version: 1.0.0"]
    if symbols:
        lines += ["exports:", "  - targets: [ x86_64-macos ]",
                  "    symbols: [ " + ", ".join(symbols) + " ]"]
    lines.append("...")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hao-runtime", required=True,
                    help="hao-runtime checkout (patched; tools/hao-embed source)")
    ap.add_argument("--build", required=True,
                    help="hao-runtime build dir (hao-stub, front/stub.o, "
                         "libhao.dylib, libhao_identity.dylib, libhao_codeid.a)")
    ap.add_argument("--ld64-lld", required=True,
                    help="ld64.lld binary (fetch-ld64-lld.py output or LLVM build)")
    ap.add_argument("--python-tarball", required=True,
                    help="cpython x86_64-apple-darwin install_only tar.gz "
                         "(the kit's pinned python_x86_64 input)")
    ap.add_argument("--hao-runtime-commit", default="",
                    help="commit the payload was built from; must equal the "
                         "checkout HEAD when given")
    ap.add_argument("--nm", default="nm", help="nm for stub.o undefined symbols")
    ap.add_argument("--out", required=True, help="toolchain dir to create")
    args = ap.parse_args(argv)

    hao = Path(args.hao_runtime).expanduser()
    build = Path(args.build).expanduser()
    out = Path(args.out).expanduser()
    if out.exists() and any(out.iterdir()):
        print(f"refusing to stage into non-empty {out}", file=sys.stderr)
        return 2

    commit = git_head(hao)
    if not commit:
        print(f"no git HEAD in {hao}", file=sys.stderr)
        return 1
    if args.hao_runtime_commit and args.hao_runtime_commit != commit:
        print(f"hao-runtime commit mismatch: checkout {commit} != "
              f"--hao-runtime-commit {args.hao_runtime_commit}; rebuild "
              "from the current upstream HEAD (freshness gate)",
              file=sys.stderr)
        return 1
    # The patch must be in the sources the embed tool and libraries
    # were built from; check both ends.
    idlist = hao / "src" / "idlist.c"
    embed = hao / "tools" / "hao-embed"
    if not idlist.is_file() or b"hao-app-identities" not in idlist.read_bytes():
        print("hao-runtime checkout lacks patches/"
              "hao-runtime-app-identities.patch (src/idlist.c has no "
              "app registry reader)", file=sys.stderr)
        return 1
    if not embed.is_file() or b"--ld64-lld" not in embed.read_bytes():
        print("hao-runtime checkout lacks the hao-embed --ld64-lld "
              "route (apply patches/hao-runtime-app-identities.patch)",
              file=sys.stderr)
        return 1
    missing = [rel for rel in BUILD_INPUTS if not (build / rel).is_file()]
    missing += [f"tools/{m}" for m in EMBED_MODULES
                if not (hao / "tools" / m).is_file()]
    if not Path(args.ld64_lld).expanduser().is_file():
        missing.append(f"ld64.lld ({args.ld64_lld})")
    if not Path(args.python_tarball).expanduser().is_file():
        missing.append(f"python tarball ({args.python_tarball})")
    if missing:
        for m in missing:
            print(f"  MISSING {m}", file=sys.stderr)
        return 1
    for rel in ("libhao.dylib", "libhao_codeid.a"):
        blob = (build / rel).read_bytes()
        absent = [m.decode() for m in REGISTRY_MARKERS if m not in blob]
        if absent:
            print(f"{rel} lacks the app-registry reader ({absent}); "
                  "rebuild hao-runtime with "
                  "patches/hao-runtime-app-identities.patch",
                  file=sys.stderr)
            return 1

    if EXPORT_TRIE_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the export-trie empty-edge fix "
              "(hao-export-trie-empty-edge marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-export-trie-empty-edge.patch",
              file=sys.stderr)
        return 1

    absent = [m.decode() for m in VLC_ELECTRON_MARKERS
              if m not in (build / "libhao.dylib").read_bytes()]
    if absent:
        print(f"libhao.dylib lacks the VLC/Electron/Homebrew fix "
              f"({absent}); rebuild hao-runtime with "
              "patches/hao-runtime-vlc-electron-homebrew.patch",
              file=sys.stderr)
        return 1

    if VIDEOTOOLBOX_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the VideoToolbox callback fix "
              "(VTDecompressionOutputCallbackRecord marker absent); "
              "rebuild hao-runtime with "
              "patches/hao-runtime-videotoolbox-callback.patch",
              file=sys.stderr)
        return 1

    if BARE_DLOPEN_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the bare-name dlopen runpath fix "
              "(hao-bare-dlopen-runpath marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-bare-dlopen-runpath.patch",
              file=sys.stderr)
        return 1

    if IMAGE_SLIDE_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the 16 KiB image slide fix "
              "(hao-image-16k-slide marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-image-16k-slide.patch",
              file=sys.stderr)
        return 1

    if PROBE_MASK_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the probe mask query fix "
              "(hao-probe-mask-query marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-probe-mask-query.patch",
              file=sys.stderr)
        return 1

    if GL_STACKARGS_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks the OpenGL stackargs fix "
              "(_glBlitFramebuffer marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-gl-stackargs.patch",
              file=sys.stderr)
        return 1

    if GENERATED_CODE_MARKER not in (build / "libhao.dylib").read_bytes():
        print("libhao.dylib lacks generated-code interpretation "
              "(hao-generated-code-interp marker absent); rebuild "
              "hao-runtime with "
              "patches/hao-runtime-generated-code-interp.patch",
              file=sys.stderr)
        return 1

    out.mkdir(parents=True, exist_ok=True)
    staged = []

    def stage(src, rel, mode=0o644):
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        os.chmod(dst, mode)
        staged.append(dst)
        return dst

    for m in EMBED_MODULES:
        stage(hao / "tools" / m, m, 0o755 if m == "hao-embed" else 0o644)
    for rel in BUILD_INPUTS:
        stage(build / rel, f"build/{rel}",
              0o755 if rel == "hao-stub" or rel.endswith(".dylib") else 0o644)
    # ld64.lld is a multi-call binary: it must keep its sibling name.
    lld_src = Path(args.ld64_lld).expanduser()
    stage(lld_src, "bin/ld64.lld", 0o755)
    stage(lld_src, "bin/lld", 0o755)
    stage(Path(args.python_tarball).expanduser(), "python.tar.gz")
    stage(HERE / "registry.py", "registry.py", 0o755)
    # bin/clang shim: keeps an unpatched hao-embed (clang-driver route)
    # working when the preparer puts toolchain/bin first in PATH; the
    # patched --ld64-lld route needs no shim. Both are staged.
    stage(HERE / "clang-shim.py", "bin/clang", 0o755)

    symbols = undefined_symbols(build / "front" / "stub.o", args.nm)
    tbd = out / "build" / "libSystem.tbd"
    tbd.write_text(libsystem_tbd(symbols))
    os.chmod(tbd, 0o644)
    staged.append(tbd)
    sdk_tbd = out / "sdk" / "libSystem.tbd"
    sdk_tbd.parent.mkdir(parents=True, exist_ok=True)
    sdk_tbd.write_text(libsystem_tbd(symbols))
    os.chmod(sdk_tbd, 0o644)
    staged.append(sdk_tbd)

    manifest = {
        "format": 1,
        "hao_runtime_commit": commit,
        "registry": "/Library/Application Support/LSM/hao-app-identities",
        "install_dir": "/usr/local/lib/lsm/hao-embed",
        "libsystem_tbd_symbols": symbols,
        "files": [{"path": p.relative_to(out).as_posix(),
                   "size": p.stat().st_size, "sha256": sha256(p)}
                  for p in sorted(staged)],
    }
    (out / "toolchain.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(f"toolchain {out}: {len(staged)} files, "
          f"hao-runtime {commit[:12]}, "
          f"libSystem.tbd {len(symbols)} symbols")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
