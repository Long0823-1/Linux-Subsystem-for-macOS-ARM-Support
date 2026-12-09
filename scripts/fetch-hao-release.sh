#!/bin/sh
# hao-patcher リリースのブートストラップ (hao) を取得する。
# 2026-12-09 時点では lythka/hao-assets にリリースが無く、取得できない。
# 公開されたら RELEASE を指定して実行する。インストーラ作成自体は macOS 上で行う。
set -eu

RELEASE="${1:-}"
if [ -z "$RELEASE" ]; then
    echo "使い方: $0 <RELEASE>   例: $0 27.2.1-26B131.1" >&2
    echo "リリース一覧: https://github.com/lythka/hao-assets/releases" >&2
    exit 2
fi

OUT="${LSM_ARM_WORK:-$HOME/golden-gate-x86-exp}/hao-$RELEASE"
mkdir -p "$OUT"
cd "$OUT"
curl -fsSL "https://github.com/lythka/hao-assets/releases/download/$RELEASE/hao" -o hao
echo "取得: $OUT/hao"
echo "次: macOS 13+ の Mac 上で 'sh hao' を実行し、generic プロファイルで USB インストーラを作る。"
