#!/usr/bin/env python3
"""Fetch ld64.lld for the guest toolchain from an LLVM release tarball.

The guest has no clang/SDK, so hao-embed links stubs with ld64.lld
directly (patches/hao-runtime-app-identities.patch). The binary comes
from the official LLVM macOS X64 release bundle
(LLVM-<version>-macOS-X64.tar.xz from llvm/llvm-project releases) or
an equivalent local build; only bin/lld is extracted (ld64.lld is the
same multi-call binary under its Mach-O name, and the toolchain keeps
both names).

No version or hash is pinned in this script on purpose: the operator
passes the exact release URL and its sha256 (from the release page /
its .jsonl signature bundle), and the download is refused on any
mismatch -- never change a sha256 to make a different file fit.
Record the pair used in the kit build log; toolchain.json records the
extracted binary's sha256.

  fetch-ld64-lld.py --url https://github.com/llvm/llvm-project/releases/download/llvmorg-<v>/LLVM-<v>-macOS-X64.tar.xz \
      --sha256 <hex> --out DIR
  fetch-ld64-lld.py --tarball LLVM-<v>-macOS-X64.tar.xz --sha256 <hex> --out DIR
"""
import argparse
import hashlib
import os
import sys
import tarfile
import urllib.request
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def extract_lld(tarball, out):
    """Extract bin/lld (or bin/ld64.lld) from the LLVM tarball into
    out/ld64.lld. Refuses absolute/traversing members and links."""
    with tarfile.open(tarball, "r:*") as tf:
        member = None
        for m in tf.getmembers():
            parts = Path(m.name).parts
            if len(parts) >= 2 and parts[-2:] == ("bin", "lld") and m.isfile():
                member = m
                break
            if len(parts) >= 2 and parts[-2:] == ("bin", "ld64.lld") \
                    and m.isfile() and member is None:
                member = m
        if member is None:
            raise SystemExit(f"no bin/lld in {tarball}")
        src = tf.extractfile(member)
        if src is None:
            raise SystemExit(f"cannot read {member.name} in {tarball}")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        with open(tmp, "wb") as f:
            while True:
                block = src.read(1 << 20)
                if not block:
                    break
                f.write(block)
        os.chmod(tmp, 0o755)
        os.replace(tmp, out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="LLVM macOS X64 release tarball URL")
    src.add_argument("--tarball", help="already-downloaded tarball")
    ap.add_argument("--sha256", required=True,
                    help="expected sha256 of the tarball (operator-pinned)")
    ap.add_argument("--out", required=True,
                    help="directory to write ld64.lld into")
    args = ap.parse_args(argv)

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    if args.url:
        if not args.url.startswith("https://"):
            print("refusing non-https URL", file=sys.stderr)
            return 1
        tarball = out / "llvm-macos-x64.tar.xz"
        print(f"downloading {args.url}")
        urllib.request.urlretrieve(args.url, tarball)
    else:
        tarball = Path(args.tarball).expanduser()
    got = sha256(tarball)
    if got != args.sha256.lower():
        print(f"sha256 mismatch: {got} != {args.sha256}; refusing",
              file=sys.stderr)
        return 1
    dest = out / "ld64.lld"
    extract_lld(tarball, dest)
    print(f"ld64.lld: {dest} sha256 {sha256(dest)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
