#!/usr/bin/env python3
"""Install the reims-vgpu guest kext set into an OpenCore ESP.

Usage: apply.py ESP SET_DIR

SET_DIR is upstream reims-vgpu's prebuilt x86_64 guest set (guest/prebuilt):
set.toml plus the .kext bundles it names, in load order. Every executable is
checked against the sha256 set.toml pins before anything is written; a
mismatch refuses the whole install. The bundles are copied to EFI/OC/Kexts
and their Kernel > Add entries are (re)written in EFI/OC/config.plist, which
opencore-generic must have written already. Re-running is idempotent: entries
for these BundlePaths are replaced, in set order, at the end of Kernel > Add
(after the generic model's own kexts, so Graft loads before its consumers and
after VirtualSMC/Lilu).
"""

import hashlib
import os
import plistlib
import shutil
import sys
import tomllib


def fail(msg):
    print("reims-vgpu-kexts: %s" % msg, file=sys.stderr)
    return 1


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv):
    if len(argv) != 3:
        return fail("usage: apply.py ESP SET_DIR")
    esp, set_dir = argv[1], argv[2]
    oc = os.path.join(esp, "EFI", "OC")
    config_path = os.path.join(oc, "config.plist")
    if not os.path.isfile(config_path):
        return fail("%s missing: opencore-generic must run first" % config_path)
    set_toml = os.path.join(set_dir, "set.toml")
    if not os.path.isfile(set_toml):
        return fail("%s missing: not a reims-vgpu prebuilt guest set" % set_toml)
    with open(set_toml, "rb") as f:
        spec = tomllib.load(f)
    if spec.get("format") != 1:
        return fail("set.toml format %r is not 1" % (spec.get("format"),))
    kexts = spec.get("kext") or []
    if not kexts:
        return fail("set.toml names no kexts")

    # Verify everything before writing anything.
    for entry in kexts:
        bundle = entry["BundlePath"]
        exe = os.path.join(set_dir, bundle, entry["ExecutablePath"])
        if not os.path.isfile(exe):
            return fail("%s missing from the set" % exe)
        want = entry.get("sha256")
        if want and sha256(exe) != want:
            return fail("%s sha256 does not match set.toml; refusing" % exe)
        plist = os.path.join(set_dir, bundle, entry["PlistPath"])
        if not os.path.isfile(plist):
            return fail("%s missing from the set" % plist)

    kexts_dir = os.path.join(oc, "Kexts")
    os.makedirs(kexts_dir, exist_ok=True)
    for entry in kexts:
        src = os.path.join(set_dir, entry["BundlePath"])
        dst = os.path.join(kexts_dir, entry["BundlePath"])
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

    with open(config_path, "rb") as f:
        config = plistlib.load(f)
    kernel = config.setdefault("Kernel", {})
    add = kernel.setdefault("Add", [])
    ours = {e["BundlePath"] for e in kexts}
    add[:] = [e for e in add if e.get("BundlePath") not in ours]
    for entry in kexts:
        add.append({
            "Arch": entry.get("Arch", "x86_64"),
            "BundlePath": entry["BundlePath"],
            "Comment": entry.get("Comment", ""),
            "Enabled": True,
            "ExecutablePath": entry["ExecutablePath"],
            "MaxKernel": entry.get("MaxKernel", ""),
            "MinKernel": entry.get("MinKernel", ""),
            "PlistPath": entry["PlistPath"],
        })
    with open(config_path, "wb") as f:
        plistlib.dump(config, f, fmt=plistlib.FMT_XML, sort_keys=True)
    print("reims-vgpu-kexts: installed %s into %s"
          % (", ".join(e["BundlePath"] for e in kexts), oc))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
