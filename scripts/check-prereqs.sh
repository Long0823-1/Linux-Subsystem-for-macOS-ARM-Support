#!/bin/sh
# 前提確認: x86_64/KVM、reims-ctl、hao-patcher リリース有無
set -eu
. "$(dirname "$0")/common.sh"

echo "== host =="
uname -m
if [ -e /dev/kvm ]; then echo "KVM: /dev/kvm あり"; else echo "KVM: なし (x86_64 guest は KVM 前提)"; fi

echo "== reims-ctl =="
if R="$(find_reims_ctl)"; then
    echo "$R"
    "$R" --version || true
else
    echo "見つからない。https://github.com/steelbrain/reims-vgpu を参照"
fi

echo "== hao-patcher release =="
# リリースキットが公開されれば hao ブートストラップが取得できる
if command -v gh >/dev/null 2>&1; then
    gh release list -R lythka/hao-assets --limit 5 || true
    gh release list -R Long0823-1/hao-patcher --limit 5 || true
else
    echo "gh が無いため未確認。https://github.com/lythka/hao-assets/releases を参照"
fi
