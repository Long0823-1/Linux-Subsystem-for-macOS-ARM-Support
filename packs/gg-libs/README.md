# gg-libs

libpanel/libncurses builds for Tahoe Recovery, where kit CPython
(python-build-standalone) cannot load without them.

Built from ncurses-5.9 in the Tahoe guest:
`./configure --with-shared --without-debug --without-ada && make`
(C++ part may fail; the C libraries build). Renamed to the 5.4
install names CPython links, install names rewritten with
install_name_tool, ad-hoc signed. recovery-install.sh exports
DYLD_LIBRARY_PATH to this directory when present in the kit root.
