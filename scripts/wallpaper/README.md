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
layer does not appear, at wallpaper level or level 1000. Next: verify
tagSize, transaction commit method, shape region construction, and
CATransaction/context colorSpace against WallpaperAgent's own sequence.
