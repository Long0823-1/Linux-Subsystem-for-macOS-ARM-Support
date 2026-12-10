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

## makeFirstSpace / OffscreenWindow internals (2026-12-11, later)

Wallpaper.framework has no on-disk binary (dyld cache only); the
x86_64 slice was dumped from a live GG process (ruby Fiddle dlopen +
`_dyld_get_image_header` + segment walk) and disassembled on Arch.
`Manager.makeFirstSpace` (TEXT+0x2fa06) does **not** acquire an
assertion, receive/host a CALayerHost, or order a window: it
validates the space name (invalid → throws "Invalid Space Name …")
and records the first-space mapping in a Manager dictionary field,
with a change-notification helper call when the value changes.
`Manager` exports contain no hosting API at all (only
makeFirstSpace / makeMainDisplay / init / metadata).
`DisplayAssertion` exports `layer` (CALayer), `display`, `spaceName`
and async inits; WallpaperAgent replies with an assertion
`contextID` (`AssertionReply(id:contextID:)`), so the client side
hosts a CALayerHost for that context — but Dock bypasses window
creation, so in GG nobody hosts it, and WallpaperAgent itself owns
no window (its OffscreenWindow is never created in GG).

WallpaperAgent OffscreenWindow init (arm64e 0x1001abbb4) confirmed:
plain `[CAContext remoteContext]` (no options/displayId), SkyLight
window via wrapper 0x1001ac5e8 → `SLSNewWindowWithOpaqueShapeAndContext`,
then CATransaction closure 0x1001ac6b8 → 0x1001ac218:
setColorSpace(display) → setLayer → anchorPoint (0,0) → bounds →
SLSTransaction title/resolution/order(1,0)/level(desktop-2)/
commit(3). No extra hosting step exists to copy.

New redprobe evidence (native x86_64, launchd gui/501, QMP
screendump pixel checks): the window **is** ordered in and in the
active space when queried after commit settles
(`SLSWindowIsOrderedIn=1`, spaces=[4]; the immediate post-commit
inspect reads false/empty — async). It covers the screen with an
opaque black surface (menu bar area included). `ctx.layer`
readback is correct (bounds 1920x1080, opaque, red backgroundColor,
anchor (0,0)); display colorSpace is valid ("Reims Display" ICC).
Still black with every added variable: `remoteContextWithOptions:`
{ displayId }, setDisplayNumber(main), setDisplayMask(1),
setLevel(1000), setGPURegistryID(Metal device registryID),
sRGB colorSpace override, opaque region = frame instead of NaN
region, mutate+flush+waitForRendering. Context defaults in GG:
displayId=0, displayMask=0, displayNumber=0, GPURegistryID=0,
valid=1, contentsFormat=RGBA8. NSWindow creation hangs in a fresh
native process too (log stops at "nswin creating"), while existing
translated apps' windows render. Conclusion: CAContext layer-tree
content is not rendered into the window surface in GG at all —
the failure is below the hosting sequence (WindowServer/CA
rendering of remote contexts, or a narrowret-style BOOL
misjudgement in that path), not a missing order/space/display
association step. Next: compare against a working remote-context
consumer in GG (e.g. Dock layer-20 window's own context), or
inject into Dock and set the existing layer-20 window's layer
contents directly.

## CAContext rendering layer (2026-12-11, later)

`inject/redprobe2.swift` (WA sequence + periodic mutate) is black in
every variant, QMP screendump pixel (0,0,0) at level 1000:
x86_64 native and arm64 translated clients, CALayerHost sublayer
hosting a second red remote context inside the first, IOSurface
contents (BGRA filled red), setSecure (does not stick, reads back
0), orderAbove:0, and ad-hoc signing with private entitlements
(skylight.desktop-effects / wallpaper / windowmanager /
dock.spaces). commitId increments on every mutate, so client-side
transactions are being issued; the window surface stays opaque
black. NSWindow creation also hangs in a fresh arm64 process
(`inject/probe2.swift` mode=nswin stops at "nswin creating"),
same as native x86_64 and Dock-injected.

WindowServer logs `com.apple.coreanimation:Render` errors
(level E) correlating with probe runs (message text hidden by
os_log compose failure under hao). QuartzCore x86_64 __TEXT was
dumped from a live GG process; the likely format string is
"rendering error %s" (TEXT+0x440b20, xrefs 0x587bb / 0xe673c /
0x11b091), fed by an error code from a vtable call. hao-runtime's
narrowret table (SDK imports only) contains no private
SkyLight/CA BOOL functions, so a narrowret-style BOOL
misjudgement inside translated WindowServer's render path
remains the prime suspect; the exact function is not yet pinned.

Working consumers in GG for comparison: Notification Center
widget windows, loginwindow lock-screen wallpaper, and the Dock
bar itself all render, while a fresh CAContext layer tree does
not. Dock injection to set the existing layer-20 window's layer
contents directly was not run this round (execution-risk check
on the injection route; needs explicit user approval).
Wallpaper still black; no System deployment, no assembly fixup
wiring, reboot persistence unverified. Tahoe unchanged (build in
/tmp only), Arch free 29GB, GG disk backup kept.

## Resolution (2026-12-11)

The rendering-layer failure was a narrowret-style BOOL misjudgement in
translated WindowServer/QuartzCore. Native x86_64 raw-EAX probes on
Tahoe (upper-RAX sentinel preserved) showed AL-only BOOL returns with
nonzero upper garbage for `_CGColorSpaceEqualToColorSpace`,
`_CGRegionIsEmpty`, `_CGSRegionIsEmpty`, `_CGRegionIsRect` and
`_CGRegionEqualToRegion`; false from `_CGColorSpaceIsUncalibrated` and
`_CGColorSpaceIsHLGBased` carried a nonzero pointer-like upper value.
A translated arm64 caller testing all of w0 therefore sees false as
true. The exact single culprit has not been bisected.

`patches/hao-runtime-narrowret-rendering.patch` registers the 55-entry
private QuartzCore/SkyLight BOOL candidate set as kind `B` (57 entries
with the IconServices pair). Rebuilt libhao
(sha256 `2213df489f38579478af75c273bbde86b30b810e5b8d6c7f145baefffbd63a92`)
was deployed to the Golden Gate System volume, both System and Data
AOT caches were moved aside and left empty (stale AOT can bake the old
bridge behaviour), a new boot snapshot was blessed, and after reboot a
fresh solid-colour CAContext layer rendered full-screen.

Actual wallpaper still needs an assertion host: stock Dock bypasses
wallpaper window creation and nobody hosts the DisplayAssertion layer.
Patched Dock + patched WallpaperAgent + the entitled helper
(`inject/wphelper.swift`: discovers the main display UUID, hosts the
assertion CALayerHost, uses `outWid`, desktop wallpaper level) renders
the real wallpaper. Permanent deployment is patched Dock/WallpaperAgent
on the System volume (blessed snapshot) plus
`/Library/Application Support/LSM/wphelper.app` and
`/Library/LaunchAgents/local.wphelper.plist` on the Data volume
(`/Library` is a firmlink to Data). Reboot persistence was verified by
QMP pixels (10,50)=(177,152,135), (1800,900)=(36,49,49) with no manual
overrides.

Assembly wiring: `build-installer-kit.py` gates kit completeness on all
narrowret entries in the payload libhao, embed-manifest entries for
iconservicesagent/Dock/WallpaperAgent, and a prebuilt `--wphelper-app`;
it stages the fixup scripts and LaunchAgent plist.
`recovery-install.sh` checks those prerequisites before erasing, then
after assembly RW-mounts System/Data, patches the three binaries,
verifies libhao narrowret entries, moves stale AOT caches aside,
installs the helper LaunchAgent on Data, and blesses a snapshot.
Synthetic tests cover the wiring; a real kit regeneration/reassembly
remains unverified. Data AOT regenerated to 957 entries after reboot
and wallpaper persisted in that session; the next reboot on regenerated
Data AOT and System AOT regeneration remain unverified. Build the helper
universal with Wallpaper.framework linked (dynamic_lookup alone fails
at dyld time) and sign it ad-hoc with `wphelper.entitlements`, using
`wphelper-Info.plist` as Contents/Info.plist.
