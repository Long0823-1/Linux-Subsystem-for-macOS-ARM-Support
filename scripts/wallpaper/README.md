# Wallpaper fixups (Golden Gate black wallpaper)

- `fixup-dock.py` — Dock: `spaceBecameFirst:onDisplay:` gate bypass +
  `spacesSpansDisplays` objc stub returns NO.
- `fixup-wallpaperagent.py` — WallpaperAgent: export-controller
  "missing main display" / "missing resolved first space" bail-outs
  become unconditional fall-through to the success path, and the
  coordinator ContentSettings equality function (sole callers: the
  eight "No rebuild needed - state is unchanged" sites) is stubbed
  to return false so surfaces rebuild on every coordinator update.

Both reuse the icon-cache fixup machinery (per-slice patch, ad-hoc
re-sign preserving identifier/entitlements/bound slots, hao stub
cdhash rebind). Verified 2026-12-11 as launchd overrides on the live
Golden Gate VM: both patched processes run; export "missing …",
coordinator "No rebuild needed", and (with the store's
ChoiceDescriptor Files populated as `[{relative: "file://…"}]`)
"Failed transformation of image choice" errors all stop, and the
store initializes as a perDisplaySpace image choice. Desktop
wallpaper still renders black (Dock layer-20 fullscreen window is an
empty surface; WallpaperAgent owns no window); see docs/status.md.
Not yet wired into assembly fixup or deployed to the System volume.

## Assertion breakthrough (2026-12-11)

Root cause of earlier helper/inject failures: `@_silgen_name("_$s9Wallpaper…")`
with a body defines a local empty function; the framework was never called.
Correct import is an extension-method declaration without body and without
the leading underscore (`$s9Wallpaper…`, undefined symbol + Tu thunk), plus
the metadata accessor (`…CMa`) to pass the real metatype as self to the
allocating init `cfC`. Manager metadata must be realized (`…ManagerCMa`)
before the fake-object Manager init, or firstSpaces encoding crashes.

With that, Dock-injected, Finder-injected, and entitled standalone helper
clients all reach WallpaperAgent: `Take Assertion 1 display: …, space: ,
contentType: desktop` → `Added Client Assertion`, and the runtime resolves
the image content. `inject/wphelper.swift` is the entitled helper
(hao-embed, com.apple.private.wallpaper); `inject/wpinject.swift` is the
LC_LOAD_DYLIB inject variant (needs disable-library-validation added to the
host entitlements at re-sign).

Still black: the DisplayAssertion CALayerHost (ivar +56) must be hosted.
NSWindow creation hangs in GG and NSApplication.shared.windows is empty in
Dock/Finder. Raw SkyLight window creation
(SLSNewWindowWithOpaqueShapeAndContext type=5, tags
[0x00019400, 0x80040040], CAContext remoteContext setLayer, transaction
order/level/commit) creates a window (outWid nonzero) but even a solid red
layer does not appear, at wallpaper level or level 1000.

## Layer hosting experiments (2026-12-11)

Static analysis of WallpaperAgent's OffscreenWindow (0x1001abbb4) and
Dock's identical call (0x100135458) pinned the exact sequence:
tagSize is the tag **bit count 64** (Dock passes constant 0x40;
tagSize=2 fails with rc=1000, no window), window creation first, then
inside `CATransaction.withTransaction(disabledActions: true)`:
setColorSpace(display) → setLayer → anchorPoint (0,0) → bounds
(0,0,w,h) → SLSTransaction property kCGSWindowTitle, resolution =
scaleFactor, order (1,0), level = CGWindowLevelForKey(desktop)-2,
commit method 3. No CATransaction.flush, no AddWindowToSpace.

`inject/redprobe.swift` (native x86_64, launchd gui/501) reproduces
that sequence exactly (`wa=1`) and still renders black: window is
onscreen, alpha 1, bounds fullscreen, tags read back
[0x19400, 0x80042040], but the surface stays empty (QMP screendump
pixel 0,0,0). Also black: level 1000/0, commit 1/2 (0 hangs),
localContext, contextWithCGSConnection, contents CGImage, sublayer,
CAPluginLayer, mutate-after-commit, setNeedsDisplay, flush (native
flush does not hang), AddWindowToSpace, direct SLSOrderWindow,
window types 2/3 (0/1/4 rc=1000, 6-8 hang), tags zero.
`inject/wpinject2.swift` (Dock LC_LOAD_DYLIB inject, arm64) hosts a
red layer at level 1000 and the assertion CALayerHost at desktop-2
from inside Dock: both windows created, both black. NSWindow
creation hangs on Dock's main thread too. Dock's own layer-20
fullscreen window is likewise an empty surface.

So CAContext layer content is not composited for these windows in GG
at all; the remaining suspects are a narrowret-style BOOL
misjudgement in the Dock/WallpaperAgent/WindowServer hosting path
(as with iconservicesagent) or a missing display association on the
context (displayId reads 0). Not yet wired into assembly fixup or
deployed to the System volume.

Dock-side analysis adds: Dock itself never receives a CALayerHost and
never creates a wallpaper window ("Bypassing wallpaper window
creation in the Dock"); `spaceBecameFirst:onDisplay:` only calls
`Wallpaper.Manager.makeFirstSpace`, so assertion-to-hosting lives
inside Wallpaper.framework (client side, in Dock's process) or
WallpaperAgent. Dock's generic WALayerKitWindow sequence (context
with CGS connection before window creation, tags OR mask
0x1000800000800000, CGSSetWindowLevel, CaptureOnlyEventRegion=YES,
CATransaction setLayer→setColorSpace→commit, order in superclass)
was also reproduced (`redprobe dock=1`, with/without order, level
20/1000, mask on/off): still black. No narrowret candidate exists
in Dock's wallpaper path (all BOOL checks are tbz/tbnz bit0 or
masked); next analysis target is Wallpaper.framework's
Manager.makeFirstSpace internals.
