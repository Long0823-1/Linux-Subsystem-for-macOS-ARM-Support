#!/usr/bin/env python3
"""The hao-app-identities registry: format, validation, atomic rewrite.

One row per prepared executable, tab-separated, '#' comments:

  stub_cdhash  reference_cdhash  arch  executable_path  bundle_id
  signing_identifier  team_id|-  entitlements_sha256
  provisioning_profile_sha256|-  hao_runtime_commit  generation

This is the exact format the patched hao-runtime reader
(patches/hao-runtime-app-identities.patch, src/idlist.c) accepts; the
validation here mirrors it so the privileged preparer never writes a
row the reader would silently drop. The reader additionally requires
the file and every directory above it to be root-owned, not writable
by group/other, not a symlink and without an extended ACL -- the
installer creates /Library/Application Support/LSM that way and only
the preparer (root) rewrites the registry.

Usage:
  registry.py check FILE          validate; print row count
  registry.py format < row.json   one JSON object -> one registry line
"""
import json
import os
import re
import sys
import tempfile

FIELDS = ("stub_cdhash", "reference_cdhash", "arch", "executable_path",
          "bundle_id", "signing_identifier", "team_id",
          "entitlements_sha256", "provisioning_profile_sha256",
          "hao_runtime_commit", "generation")
CDHASH = re.compile(r"^[0-9a-fA-F]{40}$")
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
COMMIT = re.compile(r"^([0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
FIELD = re.compile(r"^[A-Za-z0-9._-]+$")
ARCHES = ("arm64", "arm64e")


class RegistryError(ValueError):
    pass


def valid_app_path(path):
    """Mirror of app_path() in the patched src/idlist.c."""
    if not isinstance(path, str) or not path.startswith("/"):
        return False
    if any(s in path for s in ("/./", "//", "/../", "\t", "\n")):
        return False
    rest = None
    if path.startswith("/Applications/"):
        rest = path[len("/Applications/"):]
    elif path.startswith("/Users/"):
        parts = path.split("/")
        # ['', 'Users', user, 'Applications', ...]
        if len(parts) > 4 and parts[2] and parts[3] == "Applications":
            rest = "/".join(parts[4:])
    if not rest:
        return False
    # A .app component at any depth under the allowed root
    # (/Applications/Utilities/Foo.app/...), with a member after it.
    parts = rest.split("/")
    return any(len(c) > 4 and c.endswith(".app") and i + 1 < len(parts)
               and parts[-1] for i, c in enumerate(parts))


def validate_row(row):
    """row: dict with FIELDS keys. Raises RegistryError; returns row."""
    for name in FIELDS:
        if name not in row:
            raise RegistryError(f"missing field {name}")
    if not CDHASH.match(str(row["stub_cdhash"])):
        raise RegistryError("stub_cdhash is not 40 hex")
    if not CDHASH.match(str(row["reference_cdhash"])):
        raise RegistryError("reference_cdhash is not 40 hex")
    if str(row["stub_cdhash"]).lower() == str(row["reference_cdhash"]).lower():
        raise RegistryError("stub and reference cdhash are identical")
    if row["arch"] not in ARCHES:
        raise RegistryError(f"arch {row['arch']!r} is not arm64/arm64e")
    if not valid_app_path(row["executable_path"]):
        raise RegistryError(
            f"executable_path {row['executable_path']!r} is not inside an "
            ".app under /Applications or /Users/<user>/Applications")
    if len(row["executable_path"].encode()) + 1 > 1024:
        raise RegistryError("executable_path too long for the reader")
    for name in ("bundle_id", "signing_identifier"):
        v = str(row[name])
        if v != "-" and (not FIELD.match(v) or len(v) > 255):
            raise RegistryError(f"{name} {v!r} has characters the reader rejects")
    team = str(row["team_id"])
    if team != "-" and (not FIELD.match(team) or len(team) > 64):
        raise RegistryError(f"team_id {team!r} is invalid")
    if str(row["entitlements_sha256"]) != "-" and \
            not SHA256.match(str(row["entitlements_sha256"])):
        raise RegistryError("entitlements_sha256 is not 64 hex or -")
    profile = str(row["provisioning_profile_sha256"])
    if profile != "-" and not SHA256.match(profile):
        raise RegistryError("provisioning_profile_sha256 is not 64 hex or -")
    if str(row["hao_runtime_commit"]) != "-" and \
            not COMMIT.match(str(row["hao_runtime_commit"])):
        raise RegistryError("hao_runtime_commit is not a 40/64 hex commit")
    gen = str(row["generation"])
    if not gen.isdigit() or len(gen) > 10:
        raise RegistryError("generation is not a decimal integer")
    return row


def format_row(row):
    validate_row(row)
    return "\t".join(str(row[name]) for name in FIELDS)


def parse_line(line):
    parts = line.rstrip("\r\n").rstrip(" \t").split("\t")
    if len(parts) != len(FIELDS):
        raise RegistryError(f"expected {len(FIELDS)} tab-separated fields, "
                            f"got {len(parts)}")
    return validate_row(dict(zip(FIELDS, parts)))


def parse_registry(text):
    """All rows; duplicate stub cdhashes and chains are refused, as the
    reader drops them (a preparer bug must be loud, not silent)."""
    rows = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        try:
            rows.append(parse_line(line))
        except RegistryError as e:
            raise RegistryError(f"line {lineno}: {e}") from e
    stubs = [r["stub_cdhash"].lower() for r in rows]
    if len(set(stubs)) != len(stubs):
        raise RegistryError("duplicate stub_cdhash rows")
    refs = {r["reference_cdhash"].lower() for r in rows}
    if refs & set(stubs):
        raise RegistryError("a reference cdhash is itself a stub (chain)")
    paths = [r["executable_path"] for r in rows]
    if len(set(paths)) != len(paths):
        raise RegistryError("duplicate executable_path rows")
    return rows


def render_registry(rows, header="# hao-app-identities: LSM privileged preparer only\n"):
    return header + "".join(format_row(r) + "\n" for r in rows)


def write_registry(path, rows):
    """Atomic whole-file rewrite, root-owned 0644, no symlink following
    at the final component (the reader refuses group/other-writable
    and symlinked registries)."""
    text = render_registry(rows)
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".hao-app-identities.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "check":
        try:
            rows = parse_registry(open(argv[1]).read())
        except (OSError, RegistryError) as e:
            print(f"registry: {e}", file=sys.stderr)
            return 1
        print(f"registry OK: {len(rows)} rows")
        return 0
    if argv == ["format"]:
        try:
            print(format_row(json.load(sys.stdin)))
        except (ValueError, RegistryError) as e:
            print(f"registry: {e}", file=sys.stderr)
            return 1
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
