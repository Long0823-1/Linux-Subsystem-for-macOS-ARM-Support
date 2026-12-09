#!/usr/bin/env python3
"""Fetch / verify the unauthenticated Golden Gate self-installer inputs.

Downloads are resumable (HTTP Range), written to <file>.part and renamed only
after the SHA256 from scripts/self-installer/inputs.json matches. A file that
already verifies is skipped. Nothing is executed; Apple/third-party archives
are only stored. Run big downloads on the Arch host, not in a small VM:

  scripts/fetch-inputs.py --dest ~/gg-self-installer-exp/inputs
  scripts/fetch-inputs.py --dest DIR --check          # verify only
  scripts/fetch-inputs.py --dest DIR --only kdk,opencore_release

Exit status: 0 all selected inputs present+verified, 1 otherwise.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "self-installer" / "inputs.json"
CHUNK = 1 << 20


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(path):
    data = json.loads(Path(path).read_text())
    if data.get("format") != 1 or not data.get("inputs"):
        raise SystemExit(f"bad manifest: {path}")
    for e in data["inputs"]:
        for k in ("name", "file", "url", "sha256"):
            if not e.get(k):
                raise SystemExit(f"manifest entry missing {k}: {e}")
        if "/" in e["file"] or e["file"] in (".", ".."):
            raise SystemExit(f"unsafe file name in manifest: {e['file']}")
    return data


def fetch_one(entry, dest, check_only=False, opener=None):
    """Return (status, detail). status: ok|missing|mismatch|downloaded|error"""
    target = dest / entry["file"]
    if target.is_file():
        got = sha256(target)
        if got == entry["sha256"]:
            return "ok", f"{target.stat().st_size} bytes, sha256 verified"
        return "mismatch", f"sha256 {got} != pinned {entry['sha256']} (left untouched)"
    if check_only:
        return "missing", entry["url"]
    part = dest / (entry["file"] + ".part")
    url = entry["url"]
    try:
        if url.startswith("file://"):
            src = Path(urllib.request.url2pathname(url[7:]))
            shutil.copyfile(src, part)
        else:
            have = part.stat().st_size if part.exists() else 0
            req = urllib.request.Request(url, headers={"User-Agent": "gg-self-installer/fetch-inputs"})
            if have:
                req.add_header("Range", f"bytes={have}-")
            open_fn = opener or urllib.request.urlopen
            with open_fn(req) as resp:
                status = getattr(resp, "status", 200)
                mode = "ab" if (have and status == 206) else "wb"
                if have and status != 206:
                    print(f"  server ignored Range, restarting {entry['file']}", flush=True)
                done = have if mode == "ab" else 0
                with open(part, mode) as out:
                    while True:
                        block = resp.read(CHUNK)
                        if not block:
                            break
                        out.write(block)
                        done += len(block)
                        if done % (256 << 20) < CHUNK:
                            print(f"  {entry['file']}: {done / 2**30:.2f} GiB", flush=True)
    except Exception as e:  # keep .part for resume
        return "error", f"{type(e).__name__}: {e} (.part kept for resume)"
    got = sha256(part)
    if got != entry["sha256"]:
        return "mismatch", f"downloaded sha256 {got} != pinned {entry['sha256']} (.part kept, not renamed)"
    os.replace(part, target)
    return "downloaded", f"{target.stat().st_size} bytes, sha256 verified"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", required=True, help="input directory (created if needed)")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--only", default="", help="comma-separated input names")
    ap.add_argument("--check", action="store_true", help="verify only, download nothing")
    args = ap.parse_args(argv)
    manifest = load_manifest(args.manifest)
    dest = Path(args.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    entries = [e for e in manifest["inputs"] if not only or e["name"] in only]
    if only and len(entries) != len(only):
        known = {e["name"] for e in manifest["inputs"]}
        print(f"unknown --only names: {sorted(only - known)}", file=sys.stderr)
        return 2
    free = shutil.disk_usage(dest).free
    print(f"dest {dest}  free {free / 2**30:.1f} GiB  inputs {len(entries)}"
          f"  golden {manifest.get('golden_build')} donor {manifest.get('donor_build')}")
    bad = 0
    for e in entries:
        status, detail = fetch_one(e, dest, check_only=args.check)
        print(f"{status:10} {e['name']:22} {detail}", flush=True)
        if status not in ("ok", "downloaded"):
            bad += 1
    print("RESULT", "OK" if bad == 0 else f"{bad} input(s) not ready")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
