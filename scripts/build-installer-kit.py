#!/usr/bin/env python3
"""Stage a Golden Gate self-installer kit (no Tahoe install required).

The kit is what gets packed next to a Tahoe Recovery BaseSystem and an
OpenCore ESP; the actual assembly runs inside the target VM's Recovery
(see docs/self-installer.md and scripts/recovery-install.sh). This script
only stages and checks files -- it never writes to a disk or volume.

  scripts/build-installer-kit.py --inputs DIR --out KIT_DIR \
      [--hao-patcher ~/workspace/repos/hao-patcher] \
      [--artifacts DIR] [--allow-incomplete] [--link]

KIT_DIR layout:
  inputs/          verified downloads (hardlink with --link, else copy)
  self-built/      artifacts produced in the Tahoe guest (see inputs.json)
  hao-patcher/     pipeline + kc-binder + patches needed in Recovery (subset)
  packs/           gpu-reims-vgpu pack from this repo
  scripts/         recovery-install.sh + fetch-inputs.py + inputs.json
  kit.json         manifest: every staged file with sha256, missing list

Without --allow-incomplete, missing self-built artifacts are an error:
a kit that cannot assemble must not look ready.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CHUNK = 1 << 20

# Expected self-built artifact paths under --artifacts (relative). Produced in
# the existing x86_64 Tahoe guest / from the downloads; see docs/self-installer.md.
SELF_BUILT = [
    "darwin27_kernel",
    "golden_gate_userspace",
    "prelinked/BootKernelExtensions.kc",
    "prelinked/BootKernelExtensions.kc.elides",
    "prelinked/SystemKernelExtensions.kc",
    "prelinked/prelinked.json",
    "intel_commpage_abi.hpp",
    "IntelCommpage.kext",
    "kernel_repair_efi",
    "kernel_repair_binding",
    "tahoe_kmutil",
    "tahoe_kc_builder/libKernelCollectionBuilder.dylib",
    "hao_runtime/payload-manifest.json",
    "reims_vgpu_guest_set/set.toml",
]
# hao-patcher subset the Recovery assembly needs (pure Python / recipes).
HAO_SUBSET = [
    "pipeline/patches.py", "pipeline/prelinked_kc.py", "pipeline/materialize.py",
    "pipeline/ledger.py", "pipeline/profiles/generic.json",
    "pipeline/targets/generic.json", "pipeline/sets", "pipeline/order.txt",
    "src/kernel/kc-binder", "src/kernel/foundation/commpage_build.py",
    "patches", "packs",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def stage_file(src, dst, link=False):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    if link:
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def stage_tree(src, dst, link=False):
    """Copy a file or directory tree; return list of staged relative paths."""
    out = []
    if src.is_file():
        stage_file(src, dst, link)
        return [dst]
    for p in sorted(src.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            d = dst / p.relative_to(src)
            stage_file(p, d, link)
            out.append(d)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", required=True, help="dir filled by fetch-inputs.py")
    ap.add_argument("--out", required=True, help="kit directory to create (must not be an existing non-empty dir)")
    ap.add_argument("--hao-patcher", default="", help="hao-patcher checkout to stage the Recovery subset from")
    ap.add_argument("--artifacts", default="", help="dir with self-built artifacts (SELF_BUILT layout)")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="stage anyway and record what is missing in kit.json")
    ap.add_argument("--link", action="store_true", help="hardlink inputs instead of copying (same filesystem)")
    args = ap.parse_args(argv)

    manifest = json.loads((HERE / "self-installer" / "inputs.json").read_text())
    inputs = Path(args.inputs).expanduser()
    out = Path(args.out).expanduser()
    if out.exists() and any(out.iterdir()):
        print(f"refusing to stage into non-empty {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)

    staged, missing = [], []

    for e in manifest["inputs"]:
        src = inputs / e["file"]
        if not src.is_file():
            missing.append(f"input {e['name']} ({e['file']}) -- run scripts/fetch-inputs.py")
            continue
        got = sha256(src)
        if got != e["sha256"]:
            missing.append(f"input {e['name']} sha256 mismatch: {got} != {e['sha256']}")
            continue
        dst = out / "inputs" / e["file"]
        stage_file(src, dst, args.link)
        staged.append(dst)
        print(f"input      {e['name']}")

    artifacts = Path(args.artifacts).expanduser() if args.artifacts else None
    for rel in SELF_BUILT:
        src = (artifacts / rel) if artifacts else None
        if src is None or not src.exists():
            missing.append(f"self-built {rel}")
            continue
        staged += stage_tree(src, out / "self-built" / rel, args.link)
        print(f"self-built {rel}")

    if args.hao_patcher:
        hao = Path(args.hao_patcher).expanduser()
        for rel in HAO_SUBSET:
            src = hao / rel
            if not src.exists():
                missing.append(f"hao-patcher subset {rel} (not in {hao})")
                continue
            staged += stage_tree(src, out / "hao-patcher" / rel)
        print("hao-patcher subset staged")
    else:
        missing.append("hao-patcher subset (--hao-patcher not given)")

    pack = REPO / "packs" / "gpu-reims-vgpu"
    if pack.is_dir():
        staged += stage_tree(pack, out / "packs" / "gpu-reims-vgpu")
        print("pack       gpu-reims-vgpu")
    else:
        missing.append("packs/gpu-reims-vgpu")

    for name in ("recovery-install.sh", "fetch-inputs.py"):
        src = HERE / name
        if src.is_file():
            stage_file(src, out / "scripts" / name)
            staged.append(out / "scripts" / name)
    stage_file(HERE / "self-installer" / "inputs.json", out / "scripts" / "inputs.json")
    staged.append(out / "scripts" / "inputs.json")

    kit = {
        "format": 1,
        "golden_build": manifest.get("golden_build"),
        "donor_build": manifest.get("donor_build"),
        "profile": "generic+gpu-reims-vgpu",
        "complete": not missing,
        "missing": missing,
        "files": [
            {"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(staged)
        ],
    }
    (out / "kit.json").write_text(json.dumps(kit, indent=1, sort_keys=True) + "\n")
    print(f"kit {out}: {len(staged)} files, complete={kit['complete']}")
    for m in missing:
        print(f"  MISSING {m}")
    if missing and not args.allow_incomplete:
        print("kit is incomplete; see docs/self-installer.md for how each piece is produced", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
