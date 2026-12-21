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
  hao-patcher/     pipeline + kc-binder + patches needed in Recovery (subset,
                   with the gpu-reims-vgpu pack overlaid: GPUS vocabulary,
                   packs/gpu-reims-vgpu.json, patches/reims-vgpu-kexts,
                   sets/generic-reims.txt, target facts.gpu)
  hao-kit/         hao relocatable kit from golden-run --stage-kit, when
                   --hao-kit is given; recovery-install.sh --execute runs
                   its assembly-source/golden-assemble.sh onto the target
  arm64-toolchain/ guest hao-embed toolchain (scripts/arm64-app-identity/
                   build-guest-toolchain.py), when --arm64-toolchain is
                   given; recovery-install.sh installs it on the target
                   Data volume with the identity registry skeleton
  packs/           gpu-reims-vgpu pack from this repo
  scripts/         recovery-install.sh + fetch-inputs.py + inputs.json
  kit.json         manifest: every staged file with sha256, missing list

Without --allow-incomplete, missing self-built artifacts are an error:
a kit that cannot assemble must not look ready.

--recovery-only stages only what recovery-install.sh --execute actually
reads in the target Recovery: inputs/cpython-*-x86_64-*.tar.gz (kit
Python), self-built/prelinked/ (verified against the hao-kit hook copy),
the hao-patcher subset (patch plan check), packs/, scripts/ and hao-kit/
itself. The other inputs and self-built rows are what golden-run
--stage-kit consumed to produce hao-kit; they are already inside it and
recovery-install.sh never opens them, so carrying them again (kit3 was
761 files / 107.7GB before hao-kit) only makes the kit unpackable.
complete keeps its meaning -- every piece the Recovery assembly needs
is present and hash-checked, hao-kit with its prelinked KC included --
and kit.json records "recovery_only": true so the two kit shapes are
never confused.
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
# What recovery-install.sh --execute reads (see its steps 1-5): the kit
# Python tarball and the verified prelinked KC set. Everything else in
# inputs/ and self-built/ was consumed by golden-run --stage-kit and is
# already inside hao-kit/.
RECOVERY_INPUTS = ["python_x86_64"]
RECOVERY_SELF_BUILT = [rel for rel in SELF_BUILT if rel.startswith("prelinked/")]
# hao-patcher subset the Recovery assembly needs (pure Python / recipes).
HAO_SUBSET = [
    "pipeline/patches.py", "pipeline/prelinked_kc.py", "pipeline/materialize.py",
    "pipeline/ledger.py", "pipeline/lock.py", "pipeline/inputs",
    "pipeline/incremental.py", "pipeline/manifest.py",
    "src/host-tools/edit-engine/src/spec.py",
    "pipeline/profiles/generic.json",
    "pipeline/targets/generic.json", "pipeline/sets", "pipeline/order.txt",
    "src/kernel/kc-binder", "src/kernel/foundation/commpage_build.py",
    "patches", "packs",
]


# Private BOOL narrowret entries libhao must carry (patches/
# hao-runtime-narrowret-iconservices.patch + -rendering.patch).  The
# rendering set is the 55-entry candidate set verified 2026-12-11;
# the exact single culprit has not been bisected.
NARROWRET_SYMBOLS = (
    '_BSEqualObjects', '_CGAffineTransformIsRectilinear', '_CGAffineTransformIsSingular',
    '_CGColorCurveEqualToGammaCurve', '_CGColorMatrixIsIdentity', '_CGColorSpaceContainsFlexGTCInfo',
    '_CGColorSpaceEqualToColorSpace', '_CGColorSpaceEqualToColorSpaceIgnoringRange', '_CGColorSpaceIsHLGBased',
    '_CGColorSpaceIsUncalibrated', '_CGFloatIsValid', '_CGFunctionIsIdentity',
    '_CGImageHasAlpha', '_CGImageIsSubimage', '_CGImageTextureDataSupportsTiledLayout',
    '_CGPathIsArc', '_CGPathIsEllipse', '_CGPathIsEllipseWithTransform',
    '_CGPathIsLine', '_CGPathIsPrimitive', '_CGPathIsRectWithTransform',
    '_CGPathIsRegion', '_CGPathIsRoundedRect', '_CGPathIsRoundedRectWithTransform',
    '_CGPathIsUnevenCornersRoundedRectWithTransform', '_CGPatternIsColored', '_CGPatternIsOpaque',
    '_CGRegionContainsPoint', '_CGRegionContainsRect', '_CGRegionContainsRegion',
    '_CGRegionEqualToRegion', '_CGRegionIsEmpty', '_CGRegionIsRect',
    '_CGRegionIsValid', '_CGSRegionIsEmpty', '_CGSRegionsEqual',
    '_CGXCurrentDisplayModeIsDeep', '_CGXDisplayDeviceIsHMD', '_CGXDisplayDeviceSurfaceIsReady',
    '_CGXFullScreenAppIsRunning', '_CGXIsHDREnabled', '_CoreDisplay_Display_IsReady',
    '_CoreDisplay_IsXGPresent', '_IOHIDEventIsAbsolute', '_IOIteratorIsValid',
    '_IOSurfaceHasDataProperty', '_IOSurfaceSupportsProtectionOptions', '_WSDisplayIsCanonicalMirrorMaster',
    '__CFMZEnabled', '__CFRunLoopCurrentIsMain', '__CGXIsAmbientDisplayEnabled',
    '__CGXIsHDREnabled', '__CGXIsHDRSupported', '__CGXMachineSupportsLowPowerVideo',
    '__LSIsActivationTokenValidForTarget',
)
NARROWRET_REQUIRED = ("_ISProcessIsRoot", "_ISShouldSkipCacheForIcon",
                      *NARROWRET_SYMBOLS)

# Optional cache recipes (hao-kit post/ + optional.json "skipped").
# These used to gate completeness: on 2026-12-10 their absence coincided
# with blank Finder/Dock icons and a black desktop. That was later
# root-caused to narrowret BOOL misjudgement, not the missing caches:
# with the narrowret libhao, patched Dock/WallpaperAgent and the
# entitled wphelper, the current Golden Gate desktop keeps wallpaper
# and icons across reboots with no harvested caches at all
# (docs/status.md, 2026-12-11). The cache gate is therefore advisory:
# skipped cache recipes are recorded explicitly in kit.json
# ("optional_cache") and printed, but they no longer decide
# "complete" -- narrowret/embed/wphelper/prelinked and the other
# checks still do. A skipped recipe that is NOT one of these cache
# recipes, or an unreadable optional.json, still gates: we cannot
# claim a skip we do not understand is harmless.
OPTIONAL_CACHE_RECIPES = (
    "golden-gate-user-seed", "golden-gate-user-template",
    "golden-gate-font-registry", "golden-gate-icon-caches",
)
OPTIONAL_CACHE_TOKENS = ("user-seed", "user-template",
                         "font-registry", "icon-caches")
OPTIONAL_CACHE_REASON = (
    "optional cache recipes skipped, advisory only: the current "
    "Golden Gate desktop keeps wallpaper and Finder/Dock icons "
    "without harvested user-seed/user-template/font-registry/"
    "icon-caches once the narrowret libhao, patched "
    "Dock/WallpaperAgent and entitled wphelper are in place "
    "(verified across reboots 2026-12-11; see docs/status.md). "
    "complete is decided by the narrowret/embed/wphelper/prelinked "
    "and other gates, not by these caches.")


def is_optional_cache_recipe(name):
    return any(tok in str(name) for tok in OPTIONAL_CACHE_TOKENS)


# App-identity bridge markers (patches/hao-runtime-app-identities.patch):
# libhao (trust.c) and libhao_codeid.a (Security.framework carrier) must
# carry the hao-app-identities registry reader, or third-party app stubs
# get no requirement bridge and TCC csreq matching fails. A payload built
# without the patch must not look complete.
APP_IDENTITY_MARKERS = (b"/Library/Application Support/LSM",
                        b"hao-app-identities")
ARM64_TOOLCHAIN_REQUIRED = (
    "toolchain.json", "hao-embed", "hao_codesig.py", "hao_fat.py",
    "hao_macho.py", "hao_root.py", "stub_identity_gate.py",
    "build/hao-stub", "build/front/stub.o", "build/libhao.dylib",
    "build/libhao_identity.dylib", "build/libhao_codeid.a",
    "build/libSystem.tbd", "sdk/libSystem.tbd",
    "bin/ld64.lld", "bin/lld", "bin/clang", "python.tar.gz",
    "registry.py")


def check_libhao_app_identity(path, label, missing):
    blob = path.read_bytes()
    for marker in APP_IDENTITY_MARKERS:
        if marker not in blob:
            missing.append(
                f"{label} app-identity registry reader "
                f"({marker.decode()} absent; rebuild hao-runtime with "
                "patches/hao-runtime-app-identities.patch and "
                "regenerate the payload + codeid carrier)")


# Export-trie empty-edge fix (patches/hao-runtime-export-trie-empty-
# edge.patch): libhao must carry the marker string, or strict-prefix
# exports (VLC's _config_ChainParse beside _config_ChainParseOptions)
# never resolve and VLC shows hundreds of unresolved imports.
EXPORT_TRIE_MARKER = b"hao-export-trie-empty-edge"


def check_libhao_export_trie(path, label, missing):
    if EXPORT_TRIE_MARKER not in path.read_bytes():
        missing.append(
            f"{label} export-trie empty-edge fix "
            "(hao-export-trie-empty-edge marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-export-trie-empty-edge.patch and "
            "regenerate the payload + toolchain libhao)")


# VLC/Electron/Homebrew fix (patches/hao-runtime-vlc-electron-
# homebrew.patch): legacy bind streams may end at the declared bound
# without DONE (Sparkle), __objc_empty_vtable binds to absolute 0, and
# the hao stub injects Electron launch args from hao-app-launch-args.
# A libhao without these strings breaks VLC GUI and Finder/open
# Electron launches, so it must not look complete.
VLC_ELECTRON_MARKERS = (b"hao-app-launch-args", b"__objc_empty_vtable")

# VideoToolbox callback fix (patches/hao-runtime-videotoolbox-
# callback.patch): VTDecompressionSessionCreate's callback record must
# get a signature thunk, or the CMTime arguments are marshalled by the
# plain register bridge and every decoded frame is dropped (VLC
# VideoToolbox playback black). The layout name is the marker.
VIDEOTOOLBOX_MARKER = b"VTDecompressionOutputCallbackRecord"


def check_libhao_videotoolbox(path, label, missing):
    if VIDEOTOOLBOX_MARKER not in path.read_bytes():
        missing.append(
            f"{label} VideoToolbox callback fix "
            "(VTDecompressionOutputCallbackRecord marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-videotoolbox-callback.patch and "
            "regenerate the payload + toolchain libhao)")


# Bare-name dlopen fix (patches/hao-runtime-bare-dlopen-runpath.patch):
# guest code dlopening a bare library name (OBS's graphics module
# libobs-opengl.dylib) must resolve through the guest caller's
# runpaths, or native dyld refuses the ARM file in the app's
# Frameworks and OBS fails video initialization. The verbose
# message string is the marker.
BARE_DLOPEN_MARKER = b"hao-bare-dlopen-runpath"


def check_libhao_bare_dlopen(path, label, missing):
    if BARE_DLOPEN_MARKER not in path.read_bytes():
        missing.append(
            f"{label} bare-name dlopen runpath fix "
            "(hao-bare-dlopen-runpath marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-bare-dlopen-runpath.patch and "
            "regenerate the payload + toolchain libhao)")


# 16 KiB slide fix (patches/hao-runtime-image-16k-slide.patch): PIE
# images and the dyld cache must slide by a multiple of the arm64
# page, or V8 ThreadIsolation brk-crashes the VS Code renderer.
IMAGE_SLIDE_MARKER = b"hao-image-16k-slide"


def check_libhao_image_slide(path, label, missing):
    if IMAGE_SLIDE_MARKER not in path.read_bytes():
        missing.append(
            f"{label} 16 KiB image slide fix "
            "(hao-image-16k-slide marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-image-16k-slide.patch and "
            "regenerate the payload + toolchain libhao)")


# Probe mask query fix (patches/hao-runtime-probe-mask-query.patch):
# hao_probe_safe must ask the kernel for the signal mask, or a mask
# changed past the interposers spins probed arguments forever (Zed
# ~800% CPU at hao_probe_read8).
PROBE_MASK_MARKER = b"hao-probe-mask-query"


def check_libhao_probe_mask(path, label, missing):
    if PROBE_MASK_MARKER not in path.read_bytes():
        missing.append(
            f"{label} probe mask query fix "
            "(hao-probe-mask-query marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-probe-mask-query.patch and "
            "regenerate the payload + toolchain libhao)")


# OpenGL stackargs fix (patches/hao-runtime-gl-stackargs.patch):
# glBlitFramebuffer and glCopyImageSubData(NV) pack narrow stack
# arguments at natural size on Apple arm64; without stackargs table
# entries the bridge copies the guest stack verbatim and native
# OpenGL reads the filter from the wrong SysV slot (OBS preview
# GL_INVALID_ENUM every frame). The table name is the marker.
GL_STACKARGS_MARKER = b"_glBlitFramebuffer"


def check_libhao_gl_stackargs(path, label, missing):
    if GL_STACKARGS_MARKER not in path.read_bytes():
        missing.append(
            f"{label} OpenGL stackargs fix "
            "(_glBlitFramebuffer marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-gl-stackargs.patch and "
            "regenerate the payload + toolchain libhao)")


# Generated-code interpretation (patches/hao-runtime-generated-code-
# interp.patch): guest JIT output (wasmtime in Zed's WASM extensions)
# is arm64 code in guest-mapped executable memory; without it the
# branch target reaches the native bridge and hao_bridge_refused
# aborts the process.
GENERATED_CODE_MARKER = b"hao-generated-code-interp"


def check_libhao_generated_code(path, label, missing):
    if GENERATED_CODE_MARKER not in path.read_bytes():
        missing.append(
            f"{label} generated-code interpretation "
            "(hao-generated-code-interp marker absent; rebuild "
            "hao-runtime with "
            "patches/hao-runtime-generated-code-interp.patch and "
            "regenerate the payload + toolchain libhao)")


def check_libhao_vlc_electron(path, label, missing):
    blob = path.read_bytes()
    for marker in VLC_ELECTRON_MARKERS:
        if marker not in blob:
            missing.append(
                f"{label} VLC/Electron/Homebrew fix "
                f"({marker.decode()} absent; rebuild hao-runtime with "
                "patches/hao-runtime-vlc-electron-homebrew.patch and "
                "regenerate the payload + toolchain libhao)")


def check_libhao_narrowret(path, label, missing):
    """Append a missing entry per narrowret symbol absent from path."""
    blob = path.read_bytes()
    for sym in NARROWRET_REQUIRED:
        if sym.encode() not in blob:
            missing.append(
                f"{label} narrowret {sym} "
                "(regenerate payload with "
                "patches/hao-runtime-narrowret-iconservices.patch + "
                "patches/hao-runtime-narrowret-rendering.patch)")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def check_overlay_plan(hao_kit, missing):
    """Verify the installer overlay inputs against the assembly plan."""
    plan_path = hao_kit / "overlay-plan.json"
    try:
        plan = json.loads(plan_path.read_text())
        steps = plan["steps"]
        if plan.get("format") != 1 or not isinstance(steps, list) or not steps:
            raise ValueError("invalid plan format or steps")
        for step in steps:
            files = step["files"]
            if not isinstance(files, list):
                raise ValueError("invalid files list")
            for entry in files:
                rel = Path(entry["path"])
                if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                    raise ValueError("invalid overlay path")
                source = hao_kit / "overlay-files" / rel
                if not source.is_file() or sha256(source) != entry["sha256"]:
                    missing.append(f"hao-kit overlay-plan hash mismatch: {rel}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        missing.append(f"hao-kit overlay-plan invalid: {exc}")


def check_hao_payload_manifests(hao_kit, missing):
    """Verify hao_runtime payload-manifest cross-pins inside hao-kit.

    hao-install.py hash_rest refuses a payload whose files do not match
    payload-manifest.json. Replacing libhao rewrites build.json (its
    embedded libhao hash), so the manifest pin for build.json must be
    regenerated too; run 36 failed in Recovery on exactly that stale
    pin. Check every staged hao_runtime copy before building.
    """
    manifests = sorted(hao_kit.glob("**/hao_runtime/payload-manifest.json"))
    if not manifests:
        missing.append("hao-kit hao_runtime payload-manifest.json (none found)")
        return
    for manifest_path in manifests:
        payload = manifest_path.parent
        label = manifest_path.relative_to(hao_kit).as_posix()
        try:
            files = json.loads(manifest_path.read_text())["files"]
            if not isinstance(files, dict) or not files:
                raise ValueError("invalid files map")
            for rel, pin in sorted(files.items()):
                path = Path(rel)
                if path.is_absolute() or ".." in path.parts or not path.parts:
                    raise ValueError(f"invalid payload path {rel}")
                source = payload / path
                if not source.is_file() or sha256(source) != pin:
                    missing.append(
                        f"hao-kit payload-manifest hash mismatch: {label}: {rel}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            missing.append(f"hao-kit payload-manifest invalid: {label}: {exc}")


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


# The reims-vgpu post recipe (post/*-reims-vgpu-kexts) adds these
# kexts to the OpenCore config, but the hao-opencore recipe that
# validates that config (post/*-hao-opencore/src/config-reasons.json
# + kext-provenance.json) is generated without them: a fresh assembly
# then refuses its own config ("no reason recorded for
# kext:Graft.kext" class of failure, measured 2026-12-11; the fresh
# install only completed after hand-patching both JSONs in the host
# kit and in the guest-local copy). Stage-time fix: after hao-kit is
# staged, add the reason + provenance (per-file sha256 of the staged
# guest set) for every reims kext present, in the staged copy only.
REIMS_KEXT_REASONS = {
    "Graft.kext":
        "generic image only (reims-vgpu-kexts, pack gpu-reims-vgpu): "
        "binds and routes the owned reims-graphics guest kexts into "
        "the running System KC; loads before its consumers",
    "ReimsGraphics.kext":
        "generic image only (reims-vgpu-kexts, pack gpu-reims-vgpu): "
        "IOFramebuffer/IOAccelerator/RgfxDeviceControl for the "
        "reims-graphics PCI device (1234:5247); publishes the "
        "reims-graphics Metal plugin",
    "RgfxGate.kext":
        "generic image only (reims-vgpu-kexts, pack gpu-reims-vgpu): "
        "installs the reims-graphics Metal bundle under "
        "/Library/GPUBundles at boot and admits it",
}
REIMS_KEXT_PROVENANCE = {
    "kind": "reims-vgpu-prebuilt",
    "source": "steelbrain/reims-vgpu guest/prebuilt (set.toml "
              "sha256-pinned executables), staged as "
              "reims_vgpu_guest_set",
    "note": "generic image only (reims-vgpu-kexts, pack "
            "gpu-reims-vgpu): byte-identical to the staged guest "
            "set, whose executables apply.py checks against set.toml",
}


def write_json_replacing(path, data):
    """Write JSON via a sibling temp file + rename, so a hardlinked
    staged copy (--link) never modifies the source hao-kit."""
    tmp = path.with_name(path.name + ".tmp-lsm-kit")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def patch_reims_kext_reasons(out, missing):
    """Add config-reasons/kext-provenance entries for the reims-vgpu
    kexts to the staged hao-kit copy. Returns the kext names whose
    entries are present after patching; anything unpatchable gates
    completeness via `missing` instead of failing silently in
    Recovery."""
    hao = out / "hao-kit"
    if not hao.is_dir():
        return []
    setdirs = sorted(hao.glob(
        "post/*reims-vgpu-kexts/inputs/reims_vgpu_guest_set"))
    srcdirs = sorted(hao.glob("post/*hao-opencore/src"))
    if not setdirs or not srcdirs:
        missing.append(
            "hao-kit reims-vgpu kext reasons "
            "(post/*reims-vgpu-kexts/inputs/reims_vgpu_guest_set and "
            "post/*hao-opencore/src must both be staged; without "
            "them the hao-opencore recipe refuses the reims kexts "
            "in its own config)")
        return []
    kexts = {}
    for setdir in setdirs:
        for kext in sorted(setdir.glob("*.kext")):
            if kext.is_dir():
                kexts[kext.name] = kext
    if not kexts:
        missing.append(
            "hao-kit reims-vgpu kexts (guest set staged but holds "
            "no .kext bundles)")
        return []
    done = []
    for name, folder in sorted(kexts.items()):
        if name not in REIMS_KEXT_REASONS:
            missing.append(
                f"hao-kit reims-vgpu kext {name} has no recorded "
                "config reason (add it to REIMS_KEXT_REASONS in "
                "scripts/build-installer-kit.py)")
            continue
        files = {}
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                files[p.relative_to(folder).as_posix()] = sha256(p)
        for src in srcdirs:
            for fname, key, value in (
                    ("config-reasons.json", f"kext:{name}",
                     REIMS_KEXT_REASONS[name]),
                    ("kext-provenance.json", name,
                     dict(REIMS_KEXT_PROVENANCE, files=files))):
                path = src / fname
                try:
                    data = json.loads(path.read_text())
                    if not isinstance(data, dict):
                        raise ValueError("not a JSON object")
                except (OSError, ValueError):
                    missing.append(
                        f"hao-kit {path.relative_to(out).as_posix()} "
                        "unreadable (cannot record the reims-vgpu "
                        "kext entries the hao-opencore recipe "
                        "requires)")
                    continue
                if data.get(key) != value:
                    data[key] = value
                    write_json_replacing(path, data)
        done.append(name)
    return done


def overlay_reims_pack(out):
    """Overlay packs/gpu-reims-vgpu into the staged hao-patcher subset so
    `patches.py plan sets/generic-reims.txt targets/generic.json
    26B131/25G342 --packs base,generic,gpu-reims-vgpu` succeeds in
    Recovery. Mirrors the upstream changes listed in the pack README;
    the hao checkout itself is never modified. Returns staged paths."""
    pack = REPO / "packs" / "gpu-reims-vgpu"
    base = out / "hao-patcher"
    if not pack.is_dir() or not (base / "pipeline" / "patches.py").is_file():
        return []
    staged = []
    # 1. GPUS vocabulary in the staged patches.py copy only.
    pp = base / "pipeline" / "patches.py"
    text = pp.read_text()
    if "'reims-vgpu'" not in text:
        anchor = "'amd-terascale', 'amd-gcn', 'amd-polaris', 'amd-vega', 'amd-navi')"
        if anchor not in text:
            raise SystemExit("patches.py GPUS anchor not found; overlay needs updating")
        pp.write_text(text.replace(anchor, anchor[:-1] + ", 'reims-vgpu')"))
    staged.append(pp)
    # 2. pack + recipe.
    dst = base / "packs" / "gpu-reims-vgpu.json"
    stage_file(pack / "pack.json", dst); staged.append(dst)
    staged += stage_tree(pack / "patches" / "reims-vgpu-kexts",
                         base / "patches" / "reims-vgpu-kexts")
    # 3. set: generic + reims-vgpu-kexts after opencore-generic.
    generic = base / "pipeline" / "sets" / "generic.txt"
    if generic.is_file():
        lines = generic.read_text().splitlines()
        out_lines = []
        for line in lines:
            out_lines.append(line)
            if line.strip() == "opencore-generic":
                out_lines.append("reims-vgpu-kexts")
        dst = base / "pipeline" / "sets" / "generic-reims.txt"
        dst.write_text("\n".join(out_lines) + "\n")
        staged.append(dst)
    # 4. target facts.gpu so the recipe's requires are met.
    target = base / "pipeline" / "targets" / "generic.json"
    if target.is_file():
        data = json.loads(target.read_text())
        data.setdefault("facts", {})["gpu"] = ["reims-vgpu"]
        target.write_text(json.dumps(data, indent=1) + "\n")
        staged.append(target)
    # staged list may already hold pp/target via HAO_SUBSET; dedupe by path
    seen, uniq = set(), []
    for p in staged:
        if p not in seen:
            seen.add(p); uniq.append(p)
    return uniq


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", required=True, help="dir filled by fetch-inputs.py")
    ap.add_argument("--out", required=True, help="kit directory to create (must not be an existing non-empty dir)")
    ap.add_argument("--hao-patcher", default="", help="hao-patcher checkout to stage the Recovery subset from")
    ap.add_argument("--artifacts", default="", help="dir with self-built artifacts (SELF_BUILT layout)")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="stage anyway and record what is missing in kit.json")
    ap.add_argument("--link", action="store_true", help="hardlink inputs instead of copying (same filesystem)")
    ap.add_argument("--hao-kit", default="",
                    help="hao relocatable kit dir (golden-run --stage-kit output) to stage as hao-kit/; "
                         "without it the kit cannot assemble and recovery-install.sh --execute stops rc=3")
    ap.add_argument("--wphelper-app", default="",
                    help="prebuilt entitled wphelper.app (scripts/wallpaper/inject/wphelper.swift; "
                         "universal, Wallpaper.framework linked, ad-hoc signed with "
                         "scripts/wallpaper/wphelper.entitlements) to stage for the "
                         "post-assembly wallpaper helper LaunchAgent")
    ap.add_argument("--hao-runtime-commit", default="",
                    help="hao-runtime commit the payload was built from "
                         "(recorded in kit.json; LSM compares it with "
                         "upstream HEAD at install time and refuses a "
                         "kit built from an older hao-runtime)")
    ap.add_argument("--arm64-toolchain", default="",
                    help="guest arm64-app toolchain dir "
                         "(scripts/arm64-app-identity/build-guest-toolchain.py "
                         "output) to stage as arm64-toolchain/; its "
                         "hao_runtime_commit must equal --hao-runtime-commit")
    ap.add_argument("--recovery-only", action="store_true",
                    help="stage only what recovery-install.sh --execute reads (cpython tar, "
                         "self-built/prelinked, hao-patcher subset, packs, scripts, hao-kit); "
                         "the other inputs/self-built rows are already inside hao-kit")
    args = ap.parse_args(argv)

    manifest = json.loads((HERE / "self-installer" / "inputs.json").read_text())
    inputs = Path(args.inputs).expanduser()
    out = Path(args.out).expanduser()
    if out.exists() and any(out.iterdir()):
        print(f"refusing to stage into non-empty {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)

    staged, missing = [], []
    optional_cache = {
        "gate": "advisory (recorded, not part of complete)",
        "reason": OPTIONAL_CACHE_REASON,
        "hao_kit_given": bool(args.hao_kit),
        "post_recipes_present": [],
        "post_recipes_absent": [],
        "optional_json_skipped": None,
        "skipped": [],
    }
    libhao_checked = []
    reims_kext_reasons = []

    for e in manifest["inputs"]:
        if args.recovery_only and e["name"] not in RECOVERY_INPUTS:
            continue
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
    for rel in (RECOVERY_SELF_BUILT if args.recovery_only else SELF_BUILT):
        src = (artifacts / rel) if artifacts else None
        if src is None or not src.exists():
            missing.append(f"self-built {rel}")
            continue
        staged += stage_tree(src, out / "self-built" / rel, args.link)
        print(f"self-built {rel}")

    # Narrowret gate: a hao_runtime payload whose libhao lacks the
    # private BOOL entries makes iconservicesagent reject every peer
    # (placeholder icons) and leaves fresh CAContext layer trees black
    # (desktop wallpaper included). Refuse to call such a kit complete;
    # regenerate the payload with both narrowret patches applied and do
    # not reuse AOT caches generated with an older libhao bridge.
    if artifacts:
        libhao = artifacts / "hao_runtime/root/usr/lib/hao/libhao.dylib"
        if libhao.exists():
            libhao_checked.append(str(libhao))
            check_libhao_narrowret(libhao, "hao_runtime libhao", missing)
            check_libhao_export_trie(libhao, "hao_runtime libhao", missing)
            check_libhao_vlc_electron(libhao, "hao_runtime libhao", missing)
            check_libhao_videotoolbox(libhao, "hao_runtime libhao", missing)
            check_libhao_bare_dlopen(libhao, "hao_runtime libhao", missing)
            check_libhao_image_slide(libhao, "hao_runtime libhao", missing)
            check_libhao_probe_mask(libhao, "hao_runtime libhao", missing)
            check_libhao_gl_stackargs(libhao, "hao_runtime libhao", missing)
            check_libhao_generated_code(libhao, "hao_runtime libhao", missing)
    # The artifacts copy alone is not enough: in --recovery-only mode
    # artifacts carries only prelinked/, so an absent artifacts libhao
    # used to let the narrowret gate pass silently. The hao-kit check
    # below inspects every libhao.dylib copy inside hao-kit itself
    # (hooks/post/overlay copies) and gates when none is found, so a
    # kit cannot be complete with narrowret unverified.

    overlay = []
    if args.hao_patcher:
        hao = Path(args.hao_patcher).expanduser()
        for rel in HAO_SUBSET:
            src = hao / rel
            if not src.exists():
                missing.append(f"hao-patcher subset {rel} (not in {hao})")
                continue
            staged += stage_tree(src, out / "hao-patcher" / rel)
        print("hao-patcher subset staged")
        overlay = overlay_reims_pack(out)
        staged += overlay
        if overlay:
            print("gpu-reims-vgpu pack overlaid into hao-patcher subset")
    else:
        missing.append("hao-patcher subset (--hao-patcher not given)")

    if args.hao_kit:
        hao_kit = Path(args.hao_kit).expanduser()
        check_overlay_plan(hao_kit, missing)
        check_hao_payload_manifests(hao_kit, missing)
        for rel in ("kit.json", "assembly-source/golden-assemble.sh",
                    "py-x86_64/bin/python3.12", "hooks", "post"):
            if not (hao_kit / rel).exists():
                missing.append(f"hao-kit {rel} (not in {hao_kit})")
        if args.recovery_only and not list(hao_kit.glob("hooks/*/prelinked/prelinked.json")):
            # Recovery kmutil links kernel-only; without the prelinked set
            # in the darwin27-kernel hook the assembly cannot link the KC.
            missing.append("hao-kit hooks/*/prelinked/prelinked.json "
                           "(recovery-only kit needs the prelinked KC staged)")
        # Optional cache recipes: advisory, never silent. Absent post/
        # recipes and cache entries in optional.json "skipped" are
        # recorded in kit.json optional_cache with the reason (see
        # OPTIONAL_CACHE_REASON) and printed, but do not gate
        # completeness -- the cache-less desktop is verified working
        # (docs/status.md 2026-12-11). Unknown skipped recipes and an
        # unreadable optional.json still gate.
        for recipe in OPTIONAL_CACHE_RECIPES:
            if list(hao_kit.glob(f"post/*{recipe}*")):
                optional_cache["post_recipes_present"].append(recipe)
            else:
                optional_cache["post_recipes_absent"].append(recipe)
                optional_cache["skipped"].append(recipe)
        optional = hao_kit / "optional.json"
        if optional.is_file():
            try:
                skipped = json.loads(optional.read_text()).get("skipped", [])
                # Real hao-kit optional.json records skipped as a dict
                # {recipe: {"group": ..., "reason": ...}}; older/synthetic
                # kits use a plain list of recipe names. Accept both and
                # normalize to names (the dict reasons stay in the staged
                # hao-kit/optional.json itself).
                if isinstance(skipped, dict):
                    skipped = list(skipped)
                if (not isinstance(skipped, list)
                        or not all(isinstance(n, str) for n in skipped)):
                    raise ValueError(
                        "optional.json skipped is not a list or dict")
            except (OSError, ValueError):
                optional_cache["optional_json_skipped"] = "<unreadable>"
                missing.append("hao-kit optional.json unreadable "
                               "(cannot tell which recipes were skipped)")
            else:
                optional_cache["optional_json_skipped"] = skipped
                for name in skipped:
                    if is_optional_cache_recipe(name):
                        if name not in optional_cache["skipped"]:
                            optional_cache["skipped"].append(name)
                    else:
                        missing.append(
                            f"hao-kit optional recipe skipped: {name} "
                            "(not an optional cache recipe; unknown skips "
                            "still gate completeness)")
        # Narrowret gate on the hao-kit payload itself: every
        # libhao.dylib copy in the kit (hooks/post/overlay) must carry
        # the entries, and at least one copy must exist. This closes
        # the --recovery-only bypass where artifacts/ has no libhao.
        hao_libhaos = sorted(hao_kit.rglob("libhao.dylib")) \
            if hao_kit.is_dir() else []
        if not hao_libhaos:
            missing.append(
                "hao-kit libhao.dylib (none found under hao-kit; "
                "narrowret entries unverified -- regenerate the hao "
                "payload with both narrowret patches and re-stage)")
        for libhao in hao_libhaos:
            rel = libhao.relative_to(hao_kit).as_posix()
            libhao_checked.append(f"hao-kit/{rel}")
            check_libhao_narrowret(libhao, f"hao-kit {rel}", missing)
            check_libhao_app_identity(libhao, f"hao-kit {rel}", missing)
            check_libhao_export_trie(libhao, f"hao-kit {rel}", missing)
            check_libhao_vlc_electron(libhao, f"hao-kit {rel}", missing)
            check_libhao_videotoolbox(libhao, f"hao-kit {rel}", missing)
            check_libhao_bare_dlopen(libhao, f"hao-kit {rel}", missing)
            check_libhao_image_slide(libhao, f"hao-kit {rel}", missing)
            check_libhao_probe_mask(libhao, f"hao-kit {rel}", missing)
            check_libhao_gl_stackargs(libhao, f"hao-kit {rel}", missing)
            check_libhao_generated_code(libhao, f"hao-kit {rel}", missing)
        # Codeid carrier gate: the Security.framework requirement
        # bridge lives in the codeid_carrier artifact injected into
        # the OS cryptex dyld cache at assembly time, NOT in the hao
        # payload. A kit whose libhao carries the registry reader
        # but whose carrier predates the app-identities patch would
        # pass the libhao gate yet ship no bridge (measured gap
        # 2026-12-17), so every libhao_codeid.a copy in hao-kit must
        # carry the markers too, and at least one must exist.
        hao_codeids = sorted(hao_kit.rglob("libhao_codeid.a")) \
            if hao_kit.is_dir() else []
        if not hao_codeids:
            missing.append(
                "hao-kit libhao_codeid.a (none found under hao-kit; "
                "codeid carrier unverified -- regenerate the carrier "
                "from a hao-runtime tree with "
                "patches/hao-runtime-app-identities.patch and "
                "re-stage)")
        for codeid in hao_codeids:
            rel = codeid.relative_to(hao_kit).as_posix()
            libhao_checked.append(f"hao-kit/{rel}")
            check_libhao_app_identity(codeid, f"hao-kit {rel}", missing)
        if (hao_kit / "kit.json").is_file():
            staged += stage_tree(hao_kit, out / "hao-kit", args.link)
            print("hao-kit staged")
            # The hao-opencore recipe validates its config against
            # config-reasons/kext-provenance, which the generated
            # kit lacks for the reims-vgpu kexts the neighbouring
            # post recipe adds; record them in the staged copy
            # (source hao-kit untouched, hardlinks broken by the
            # rename-write) or gate completeness.
            reims_kext_reasons = patch_reims_kext_reasons(out, missing)
            if reims_kext_reasons:
                print("hao-kit reims-vgpu kext reasons recorded: "
                      + ", ".join(reims_kext_reasons))
    else:
        missing.append("hao-kit relocatable kit (--hao-kit not given; golden-run --stage-kit)")

    pack = REPO / "packs" / "gpu-reims-vgpu"
    if pack.is_dir():
        staged += stage_tree(pack, out / "packs" / "gpu-reims-vgpu")
        print("pack       gpu-reims-vgpu")
    else:
        missing.append("packs/gpu-reims-vgpu")

    for name in ("recovery-install.sh", "fetch-inputs.py", "pack-installer-image.py", "gg-run.sh"):
        src = HERE / name
        if src.is_file():
            stage_file(src, out / "scripts" / name)
            staged.append(out / "scripts" / name)
    if (HERE / "gg-run.sh").is_file():
        stage_file(HERE / "gg-run.sh", out / "gg-run.sh")
        staged.append(out / "gg-run.sh")
    # gg-libs: ncurses/panel dylibs kit CPython needs in Recovery
    # (built from ncurses-5.9, renamed to 5.4 install names; see
    # docs/self-installer.md). Staged when present next to the kit inputs.
    gg_libs = REPO / "packs" / "gg-libs"
    if gg_libs.is_dir():
        staged += stage_tree(gg_libs, out / "gg-libs")
        print("gg-libs staged")
    else:
        missing.append("packs/gg-libs (libpanel.5.4/libncurses.5.4 for Recovery CPython)")
    stage_file(HERE / "self-installer" / "inputs.json", out / "scripts" / "inputs.json")
    staged.append(out / "scripts" / "inputs.json")
    # iconservicesagent cbz->tbz patch + re-sign + hao stub cdhash
    # rebind for the post-assembly fixup in recovery-install.sh (narrow
    # BOOL return; see docs/status.md). codesign/bless/diskutil/mount
    # are Recovery system tools, so only the scripts ride in the kit;
    # recovery-install.sh refuses to erase without them.
    for name in ("patch-iconservicesagent.py", "fixup-iconservicesagent.py"):
        src = HERE / "icon-cache" / name
        if src.is_file():
            stage_file(src, out / "scripts" / name)
            staged.append(out / "scripts" / name)
        else:
            missing.append(f"scripts/icon-cache/{name}")
    # Wallpaper fixups ride flat beside fixup-iconservicesagent.py (their
    # import falls back to the sibling copy), plus the helper LaunchAgent.
    for name in ("fixup-dock.py", "fixup-wallpaperagent.py",
                 "local.wphelper.plist"):
        src = HERE / "wallpaper" / name
        if src.is_file():
            stage_file(src, out / "scripts" / name)
            staged.append(out / "scripts" / name)
        else:
            missing.append(f"scripts/wallpaper/{name}")
    # The entitled wallpaper helper is a prebuilt universal app; Recovery
    # cannot build/sign it. Without it the assembled desktop has no
    # DisplayAssertion client hosting the wallpaper layer (black desktop),
    # so a kit without it is incomplete, never silently ready.
    wphelper = Path(args.wphelper_app).expanduser() if args.wphelper_app else None
    if wphelper and (wphelper / "Contents/MacOS/wphelper").is_file():
        staged += stage_tree(wphelper, out / "scripts" / "wphelper.app")
        print("wphelper.app staged")
    else:
        missing.append(
            "wphelper.app (--wphelper-app not given or no "
            "Contents/MacOS/wphelper; build scripts/wallpaper/inject/"
            "wphelper.swift universal + Wallpaper.framework, sign with "
            "scripts/wallpaper/wphelper.entitlements)")
    # The fixups rebind the hao stubs the assembly embeds, so the
    # hao-kit payload must actually embed iconservicesagent, Dock and
    # WallpaperAgent: its embed
    # manifest (hooks/<hao-runtime>/inputs/hao_runtime/embed/
    # manifest.json, the payload kc-hook.sh hands hao-install.py) must
    # list it. A kit whose payload does not embed the agent would
    # assemble a system the fixup must refuse.
    if args.hao_kit:
        hao_kit = Path(args.hao_kit).expanduser()
        manifests = sorted(hao_kit.glob("hooks/*/inputs/hao_runtime/embed/manifest.json"))
        wanted = {
            "System/Library/CoreServices/iconservicesagent",
            "System/Library/CoreServices/Dock.app/Contents/MacOS/Dock",
            "System/Library/CoreServices/WallpaperAgent.app/Contents/MacOS/WallpaperAgent",
        }
        listed = set()
        for embed_manifest in manifests:
            try:
                entries = json.loads(embed_manifest.read_text()).get("files", [])
            except (OSError, ValueError):
                entries = []
            listed |= {e.get("path") for e in entries if isinstance(e, dict)}
        for agent in sorted(wanted - listed):
            missing.append(
                f"hao-kit embed manifest entry for {agent} "
                "(hooks/*/inputs/hao_runtime/embed/manifest.json must list "
                f"{agent}; the post-assembly fixup rebinds its hao stub)")

    # Guest arm64-app toolchain: hao-embed + stub inputs + ld64.lld +
    # Python, installed on the target Data volume by
    # recovery-install.sh (install-guest-toolchain.sh). Without it a
    # fresh GoldenGate cannot prepare arm64-only apps (guest python/
    # clang/ld are CLT shims; hao-stub/stub.o are not in the image),
    # so a kit without it is incomplete, never silently ready.
    arm64_toolchain = None
    if args.arm64_toolchain:
        tc = Path(args.arm64_toolchain).expanduser()
        manifest_path = tc / "toolchain.json"
        try:
            tc_manifest = json.loads(manifest_path.read_text())
        except (OSError, ValueError):
            tc_manifest = None
            missing.append("arm64-toolchain toolchain.json unreadable "
                           "(rebuild with scripts/arm64-app-identity/"
                           "build-guest-toolchain.py)")
        if tc_manifest is not None:
            arm64_toolchain = {
                "hao_runtime_commit":
                    tc_manifest.get("hao_runtime_commit"),
                "files": len(tc_manifest.get("files", [])),
            }
            for rel in ARM64_TOOLCHAIN_REQUIRED:
                if not (tc / rel).is_file():
                    missing.append(f"arm64-toolchain {rel} (not in {tc})")
            for entry in tc_manifest.get("files", []):
                rel = entry.get("path", "")
                if rel.startswith("/") or ".." in rel.split("/"):
                    missing.append(
                        f"arm64-toolchain manifest path escapes root: {rel}")
                    continue
                p = tc / rel
                if not p.is_file() or sha256(p) != entry.get("sha256"):
                    missing.append(
                        f"arm64-toolchain {entry.get('path')} "
                        "hash mismatch vs toolchain.json")
            tc_libhao = tc / "build" / "libhao.dylib"
            if tc_libhao.is_file():
                check_libhao_narrowret(tc_libhao,
                                       "arm64-toolchain libhao", missing)
                check_libhao_app_identity(tc_libhao,
                                          "arm64-toolchain libhao", missing)
                check_libhao_export_trie(tc_libhao,
                                         "arm64-toolchain libhao", missing)
                check_libhao_vlc_electron(tc_libhao,
                                          "arm64-toolchain libhao", missing)
                check_libhao_videotoolbox(tc_libhao,
                                           "arm64-toolchain libhao", missing)
                check_libhao_bare_dlopen(tc_libhao,
                                           "arm64-toolchain libhao", missing)
                check_libhao_image_slide(tc_libhao,
                                         "arm64-toolchain libhao", missing)
                check_libhao_probe_mask(tc_libhao,
                                        "arm64-toolchain libhao", missing)
                check_libhao_gl_stackargs(tc_libhao,
                                          "arm64-toolchain libhao", missing)
                check_libhao_generated_code(tc_libhao,
                                            "arm64-toolchain libhao", missing)
            tc_codeid = tc / "build" / "libhao_codeid.a"
            if tc_codeid.is_file():
                check_libhao_app_identity(tc_codeid,
                                          "arm64-toolchain libhao_codeid.a",
                                          missing)
            staged += stage_tree(tc, out / "arm64-toolchain", args.link)
            print("arm64-toolchain staged")
    else:
        missing.append(
            "arm64-toolchain (--arm64-toolchain not given; build with "
            "scripts/arm64-app-identity/build-guest-toolchain.py -- "
            "fresh GoldenGate cannot prepare arm64-only apps without it)")
    for name in ("install-guest-toolchain.sh",):
        src = HERE / "arm64-app-identity" / name
        if src.is_file():
            stage_file(src, out / "scripts" / name)
            staged.append(out / "scripts" / name)
        else:
            missing.append(f"scripts/arm64-app-identity/{name}")

    staged = sorted(set(staged))
    hao_commit = (args.hao_runtime_commit
                  or __import__("os").environ.get(
                      "LSM_GG_HAO_RUNTIME_COMMIT", ""))
    if not hao_commit:
        missing.append(
            "hao-runtime commit not recorded (--hao-runtime-commit "
            "<sha> of the hao-runtime the payload was built from; "
            "without it LSM cannot check hao-runtime freshness and "
            "refuses the kit at install time)")
    if arm64_toolchain is not None and hao_commit and \
            arm64_toolchain["hao_runtime_commit"] != hao_commit:
        missing.append(
            "arm64-toolchain hao-runtime commit "
            f"{arm64_toolchain['hao_runtime_commit']} != kit "
            f"hao-runtime commit {hao_commit} (stubs must be built by "
            "the hao-runtime that runs them; rebuild the toolchain "
            "from the current upstream HEAD)")
    kit = {
        "hao_runtime_commit": hao_commit or None,
        "arm64_toolchain": arm64_toolchain,
        "format": 1,
        "golden_build": manifest.get("golden_build"),
        "donor_build": manifest.get("donor_build"),
        "profile": "generic+gpu-reims-vgpu",
        "recovery_only": bool(args.recovery_only),
        "hao_overlay": [p.relative_to(out).as_posix() for p in overlay],
        "complete": not missing,
        "missing": missing,
        "optional_cache": optional_cache,
        "libhao_narrowret_checked": libhao_checked,
        "libhao_export_trie_checked": [
            p for p in libhao_checked if p.endswith("libhao.dylib")],
        "libhao_vlc_electron_homebrew_checked": [
            p for p in libhao_checked if p.endswith("libhao.dylib")],
        "reims_kext_reasons": reims_kext_reasons,
        "files": [
            {"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(staged)
        ],
    }
    (out / "kit.json").write_text(json.dumps(kit, indent=1, sort_keys=True) + "\n")
    print(f"kit {out}: {len(staged)} files, complete={kit['complete']}")
    for name in optional_cache["skipped"]:
        print(f"  CACHE SKIPPED (advisory, recorded in kit.json "
              f"optional_cache) {name}")
    if optional_cache["skipped"]:
        print(f"  cache skip reason: {OPTIONAL_CACHE_REASON}")
    for m in missing:
        print(f"  MISSING {m}")
    if missing and not args.allow_incomplete:
        print("kit is incomplete; see docs/self-installer.md for how each piece is produced", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
