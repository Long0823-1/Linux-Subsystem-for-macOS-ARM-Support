# Wallpaper fixups (Golden Gate black wallpaper)

- `fixup-dock.py` — Dock: `spaceBecameFirst:onDisplay:` gate bypass +
  `spacesSpansDisplays` objc stub returns NO.
- `fixup-wallpaperagent.py` — WallpaperAgent: export-controller
  "missing main display" / "missing resolved first space" bail-outs
  become unconditional fall-through to the success path.

Both reuse the icon-cache fixup machinery (per-slice patch, ad-hoc
re-sign preserving identifier/entitlements/bound slots, hao stub
cdhash rebind). Verified 2026-12-11 as launchd overrides on the live
Golden Gate VM: both patched processes run, and the export
"missing …" errors stop. Desktop wallpaper still renders black;
see docs/status.md. Not yet wired into assembly fixup or deployed
to the System volume.
