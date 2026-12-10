#!/usr/bin/env python3
"""Assembly-time iconservicesagent fixup: patch + re-sign + stub rebind.

  fixup-iconservicesagent.py IN OUT [--codesign PATH]

IN is the installed (hao-embedded) iconservicesagent: Apple's ARM slices
followed by hao-runtime's x86_64 stub, whose __TEXT,__hao_slice record
names the ARM slice hao runs by cdhash. OUT is the same file with:

1. every ARM slice's `_ISProcessIsRoot` test patched cbz w0 -> tbz w0,#0
   (patch-iconservicesagent.py; the native x86_64 BOOL return leaves
   garbage in EAX's upper bits, so the unpatched user agent believes it
   is root and rejects every peer -- docs/status.md 2026-12-10);
2. each ARM slice re-signed ad hoc with its own identifier and
   entitlements (hardened runtime kept when the original was a platform
   or hardened-runtime binary, as hao-embed signs), special slots -1/-3
   (Info.plist / resource seal) preserved when the original bound them;
3. the stub's carried ARM cdhash updated to the patched bound slice,
   its LC_UUID recomputed by hao-embed's rule (stub_uuid), and the stub
   re-signed ad hoc with its own identifier, entitlements and flags.

Step 3 is what `hao-embed` would produce from the patched slices; the
kit does not carry hao-embed itself (it needs a stub build directory and
ld), so this follows the in-tree precedent of hao-patcher's
golden-gate-control-center-guards (cc_guards.py), which rebinds a stub
the same way and is byte-identical to hao-embed's output there.
Standard library and codesign only; codesign is a Recovery system tool
(/usr/bin/codesign).

Refuses (exit 1, nothing written) unless IN is laid out as hao-embed
lays out an embedded program, the stub names exactly one ARM slice,
the stub LC_UUID follows hao-embed's rule, and every ARM slice has
exactly one patch site (or is already patched, for a re-run).
"""
import argparse
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

CPU_ARM64, CPU_X86_64 = 0x0100000C, 0x01000007
ALIGN_LOG2 = 14
SLICE_SECTION = (b"__TEXT", b"__hao_slice")
SLICE_MAGIC = b"haoslice"
STUB_UUID_NAMESPACE = uuid.UUID("6c1f2a4e-9b0d-5e2f-8a51-3d7c0e94b6a1")  # hao-embed
CS_ADHOC, CS_RUNTIME, CS_PLATFORM_BINARY = 0x2, 0x10000, 0x4000000
HASHES = {1: hashlib.sha1, 2: hashlib.sha256, 3: hashlib.sha256, 4: hashlib.sha384}
BOUND_SLOTS = (1, 3)  # Info.plist, resource seal
CBZ = bytes.fromhex("a0000034")   # cbz w0, +0x14
TBZ = bytes.fromhex("a0000036")   # tbz w0, #0, +0x14
CMP = bytes.fromhex("1fd00771")   # cmp w0, #0x1f4 (500)


class Refused(Exception):
    pass


def fat_slices(data):
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise Refused("not a fat32 file")
    n = struct.unpack_from(">I", data, 4)[0]
    if not 1 <= n <= 8:
        raise Refused("bad fat header")
    out = []
    for k in range(n):
        cpu, sub, off, size, _align = struct.unpack_from(">iIIII", data, 8 + 20 * k)
        if off + size > len(data):
            raise Refused("a slice runs past the file")
        out.append((cpu, sub, data[off:off + size]))
    return out


def fat_build(parts):
    """hao_fat.combine layout: 16 KiB aligned, in order, no tail padding."""
    align = 1 << ALIGN_LOG2
    head = struct.pack(">II", 0xCAFEBABE, len(parts))
    offset, table, body = align, b"", b""
    for k, (cpu, sub, payload) in enumerate(parts):
        table += struct.pack(">iIIII", cpu, sub, offset, len(payload), ALIGN_LOG2)
        pad = -len(payload) % align if k + 1 < len(parts) else 0
        body += payload + b"\0" * pad
        offset += len(payload) + pad
    head += table
    return head + b"\0" * (align - len(head)) + body


def load_commands(mo):
    if mo[:4] != b"\xcf\xfa\xed\xfe":
        raise Refused("not a thin 64-bit Mach-O")
    ncmds, sizeofcmds = struct.unpack_from("<II", mo, 16)
    at, out = 32, []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", mo, at)
        if size < 8 or at + size > 32 + sizeofcmds:
            raise Refused("bad load command")
        out.append((cmd, at, size))
        at += size
    return out


def macho_uuid(mo):
    found = [bytes(mo[at + 8:at + 24]) for cmd, at, size in load_commands(mo)
             if cmd == 0x1B and size >= 24]
    if len(found) != 1:
        raise Refused("not one LC_UUID")
    return found[0]


def section(mo, seg, sect):
    for cmd, at, _ in load_commands(mo):
        if cmd != 0x19:
            continue
        for k in range(struct.unpack_from("<I", mo, at + 64)[0]):
            s = at + 72 + 80 * k
            if mo[s + 16:s + 32].rstrip(b"\0") == seg and mo[s:s + 16].rstrip(b"\0") == sect:
                return struct.unpack_from("<I", mo, s + 48)[0], struct.unpack_from("<Q", mo, s + 40)[0]
    raise Refused("no %s,%s section" % (seg.decode(), sect.decode()))


def sections_digest(mo):
    """hao-embed sections_digest (see tools/hao-embed in hao-runtime)."""
    h = hashlib.sha256()
    for cmd, off, size in load_commands(mo):
        if cmd != 0x19:
            continue
        nsect = int.from_bytes(mo[off + 64:off + 68], "little")
        for k in range(min(nsect, (size - 72) // 80)):
            so = off + 72 + 80 * k
            ssize = int.from_bytes(mo[so + 40:so + 48], "little")
            foff = int.from_bytes(mo[so + 48:so + 52], "little")
            kind = mo[so + 64]
            h.update(bytes(mo[so:so + 48]) + bytes([kind]))
            if kind not in (1, 12, 18):  # zerofill kinds carry no bytes
                h.update(bytes(mo[foff:foff + ssize]))
    return h.hexdigest()


def stub_uuid(arm, stub):
    name = "arm64-uuid:" + uuid.UUID(bytes=macho_uuid(arm)).hex
    return uuid.uuid5(STUB_UUID_NAMESPACE,
                      name + ";x86_64-sections:" + sections_digest(stub)).bytes


def set_uuid(mo, u):
    out = bytearray(mo)
    for cmd, at, _size in load_commands(out):
        if cmd == 0x1B:
            out[at + 8:at + 24] = u
    return bytes(out)


def signature(mo):
    """The preferred CodeDirectory's facts plus every CD's place/specials."""
    sig = [at for cmd, at, _ in load_commands(mo) if cmd == 0x1D]
    if len(sig) != 1:
        raise Refused("not one LC_CODE_SIGNATURE")
    dataoff, datasize = struct.unpack_from("<II", mo, sig[0] + 8)
    blob = mo[dataoff:dataoff + datasize]
    if len(blob) < 12:
        raise Refused("signature blob too small")
    magic, _length, count = struct.unpack_from(">III", blob, 0)
    if magic != 0xFADE0CC0:
        raise Refused("no SuperBlob")
    best, cds, ents = None, [], None
    rank = {1: 1, 3: 2, 2: 3, 4: 4}
    for k in range(count):
        _kind, off = struct.unpack_from(">II", blob, 12 + 8 * k)
        bmagic, blen = struct.unpack_from(">II", blob, off)
        if bmagic == 0xFADE0C02:
            cd = blob[off:off + blen]
            flags, hash_off, ident_off, n_special, n_code, limit = \
                struct.unpack_from(">IIIIII", cd, 12)
            hash_size, hash_type, page = cd[36], cd[37], cd[39]
            special = {i: bytes(cd[hash_off - hash_size * i:
                                    hash_off - hash_size * (i - 1)])
                       for i in range(1, n_special + 1)}
            cds.append(dict(offset=dataoff + off, hash_type=hash_type,
                            hash_size=hash_size, n_special=n_special,
                            hash_offset=hash_off, special=special))
            if hash_type in rank and (best is None or rank[hash_type] > rank[best["hash_type"]]):
                best = dict(cdhash=HASHES[hash_type](cd).digest()[:20],
                            hash_type=hash_type, flags=flags,
                            identifier=cd[ident_off:cd.index(b"\0", ident_off)].decode(),
                            limit=limit, page=page, n_code=n_code, special=special,
                            code=[bytes(cd[hash_off + hash_size * i:
                                           hash_off + hash_size * (i + 1)])
                                  for i in range(n_code)])
        elif bmagic == 0xFADE7171:
            ents = bytes(blob[off + 8:off + blen])
    if best is None:
        raise Refused("no CodeDirectory")
    best["cds"], best["entitlements"] = cds, ents
    return best


def code_valid(mo, sig):
    page = 1 << sig["page"]
    h = HASHES[sig["hash_type"]]
    for i, want in enumerate(sig["code"]):
        if h(mo[i * page:min((i + 1) * page, sig["limit"])]).digest()[:len(want)] != want:
            return False
    return sig["n_code"] == (sig["limit"] + page - 1) // page


def preserve_bound_slots(mo, original_sig):
    """Copy nonzero special slots -1/-3 from the original signature into
    the re-signed MO, per CodeDirectory hash type (cc_guards bind())."""
    out = bytearray(mo)
    for cd in signature(mo)["cds"]:
        orig = [c for c in original_sig["cds"] if c["hash_type"] == cd["hash_type"]]
        if not orig:
            continue
        for slot in BOUND_SLOTS:
            want = orig[0]["special"].get(slot, b"")
            if not want or not any(want):
                continue
            if slot > cd["n_special"]:
                raise Refused("re-signed slice has no special slot -%d to preserve" % slot)
            at = cd["offset"] + cd["hash_offset"] - slot * cd["hash_size"]
            out[at:at + cd["hash_size"]] = want[:cd["hash_size"]]
    return bytes(out)


def codesign(mo, identifier, entitlements, runtime, work, name, codesign_bin):
    path = Path(work) / name
    path.write_bytes(mo)
    cmd = [codesign_bin, "-f", "-s", "-", "-i", identifier]
    if entitlements is not None:
        ents = Path(work) / (name + ".entitlements")
        ents.write_bytes(entitlements)
        cmd += ["--entitlements", str(ents)]
    if runtime:
        cmd += ["-o", "runtime"]
    run = subprocess.run(cmd + [str(path)], capture_output=True, text=True)
    if run.returncode:
        raise Refused("codesign %s: %s" % (name, run.stderr.strip()))
    check = subprocess.run([codesign_bin, "--verify", "--strict", str(path)],
                           capture_output=True, text=True)
    if check.returncode:
        raise Refused("codesign --verify %s: %s" % (name, check.stderr.strip()))
    return path.read_bytes()


def patch_arm(mo):
    """(patched bytes, already_patched) for one ARM slice."""
    def sites(pattern):
        hits, pos = [], 0
        while True:
            idx = mo.find(pattern, pos)
            if idx < 0:
                return hits
            if CMP in mo[idx:idx + 32]:
                hits.append(idx)
            pos = idx + 4
    cbz, tbz = sites(CBZ), sites(TBZ)
    if len(cbz) == 1 and not tbz:
        out = bytearray(mo)
        out[cbz[0] + 3] = 0x36  # cbz w0 -> tbz w0,#0, same branch offset
        return bytes(out), False
    if len(tbz) == 1 and not cbz:
        return mo, True
    raise Refused("expected exactly one cbz/tbz patch site, found cbz=%d tbz=%d"
                  % (len(cbz), len(tbz)))


def slice_record(sig):
    return SLICE_MAGIC + bytes([1, sig["hash_type"], 0, 0]) + sig["cdhash"]


def make(data, work, codesign_bin):
    """(output bytes, facts) or Refused."""
    parts = fat_slices(data)
    if fat_build(parts) != data:
        raise Refused("not laid out as hao-embed lays out an embedded program")
    stubs = [p for p in parts if p[0] == CPU_X86_64]
    arms = [p for p in parts if p[0] == CPU_ARM64]
    if len(stubs) != 1 or not arms or parts[-1] != stubs[0] \
            or len(arms) + 1 != len(parts):
        raise Refused("expected ARM slices followed by one x86_64 hao stub")
    stub = stubs[0][2]
    rec_off, rec_size = section(stub, *SLICE_SECTION)
    if rec_size != 32:
        raise Refused("stub __hao_slice record is not 32 bytes")
    record = stub[rec_off:rec_off + 32]
    bound = [i for i, p in enumerate(parts)
             if p[0] == CPU_ARM64 and record == slice_record(signature(p[2]))]
    if len(bound) != 1:
        raise Refused("stub names %d ARM slices (want exactly 1)" % len(bound))
    bound = bound[0]
    if macho_uuid(stub) != stub_uuid(parts[bound][2], stub):
        raise Refused("stub LC_UUID does not follow hao-embed's rule")
    ssig = signature(stub)
    if not ssig["flags"] & CS_ADHOC:
        raise Refused("stub is not ad-hoc signed as hao-embed signs it")

    out_parts, facts = [], {"slices": []}
    new_bound = None
    for i, (cpu, sub, payload) in enumerate(parts):
        if cpu == CPU_X86_64:
            out_parts.append(None)  # filled after the ARM slices
            continue
        patched, already = patch_arm(payload)
        if already and i == bound:
            # Re-run on an already fixed file: keep every slice as is.
            if all(patch_arm(p[2])[1] for p in arms):
                return data, {"already": True}
            raise Refused("bound slice already patched but another ARM slice is not")
        osig = signature(payload)
        runtime = bool(osig["flags"] & (CS_RUNTIME | CS_PLATFORM_BINARY))
        signed = codesign(patched, osig["identifier"], osig["entitlements"],
                          runtime, work, "arm-%d" % i, codesign_bin)
        signed = preserve_bound_slots(signed, osig)
        nsig = signature(signed)
        want_flags = CS_ADHOC | (CS_RUNTIME if runtime else 0)
        if not code_valid(signed, nsig) or nsig["identifier"] != osig["identifier"] \
                or nsig["entitlements"] != osig["entitlements"] \
                or nsig["flags"] != want_flags:
            raise Refused("re-signed ARM slice %d does not read back as made" % i)
        facts["slices"].append(dict(index=i, subtype=sub & 0xFFFFFFFF,
                                    cdhash_before=osig["cdhash"].hex(),
                                    cdhash_after=nsig["cdhash"].hex()))
        if i == bound:
            new_bound = (signed, nsig)
        out_parts.append((cpu, sub, signed))

    signed, nsig = new_bound
    restub = bytearray(stub)
    restub[rec_off:rec_off + 32] = slice_record(nsig)
    restub = set_uuid(bytes(restub), stub_uuid(signed, bytes(restub)))
    restub = codesign(restub, ssig["identifier"], ssig["entitlements"],
                      bool(ssig["flags"] & CS_RUNTIME), work, "x86_64", codesign_bin)
    restub = preserve_bound_slots(restub, ssig)
    rsig = signature(restub)
    if not code_valid(restub, rsig) or rsig["identifier"] != ssig["identifier"] \
            or rsig["entitlements"] != ssig["entitlements"] \
            or rsig["flags"] != ssig["flags"] \
            or restub[rec_off:rec_off + 32] != slice_record(nsig) \
            or macho_uuid(restub) != stub_uuid(signed, restub):
        raise Refused("re-signed stub does not read back as made")
    out_parts[-1] = (CPU_X86_64, stubs[0][1], restub)
    facts["bound_slice"] = bound
    facts["stub_cdhash_before"] = ssig["cdhash"].hex()
    facts["stub_cdhash_after"] = rsig["cdhash"].hex()
    facts["already"] = False
    return fat_build(out_parts), facts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--codesign", default=os.environ.get("GG_CODESIGN", "codesign"))
    args = ap.parse_args(argv)
    data = Path(args.input).read_bytes()
    try:
        with tempfile.TemporaryDirectory(prefix="gg-iconfix-") as work:
            out, facts = make(data, work, args.codesign)
    except Refused as e:
        print("iconservicesagent fixup refused: %s" % e, file=sys.stderr)
        return 1
    tmp = args.output + ".tmp"
    Path(tmp).write_bytes(out)
    os.replace(tmp, args.output)
    if facts["already"]:
        print("iconservicesagent: already patched, copied unchanged")
    else:
        for s in facts["slices"]:
            print("iconservicesagent: ARM slice %(index)d cdhash "
                  "%(cdhash_before)s -> %(cdhash_after)s" % s)
        print("iconservicesagent: stub rebound to slice %d, cdhash %s -> %s"
              % (facts["bound_slice"], facts["stub_cdhash_before"],
                 facts["stub_cdhash_after"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
