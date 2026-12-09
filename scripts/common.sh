#!/bin/sh
# 共通: reims-ctl の場所を探す
find_reims_ctl() {
    if [ -n "${REIMS_CTL:-}" ]; then echo "$REIMS_CTL"; return 0; fi
    for p in \
        "$HOME/.cargo/bin/reims-ctl" \
        "$HOME/.local/share/lsm/cache/cargo/bin/reims-ctl" \
        "$(command -v reims-ctl 2>/dev/null || true)"; do
        if [ -n "$p" ] && [ -x "$p" ]; then echo "$p"; return 0; fi
    done
    return 1
}
