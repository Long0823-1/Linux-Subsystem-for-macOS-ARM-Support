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
