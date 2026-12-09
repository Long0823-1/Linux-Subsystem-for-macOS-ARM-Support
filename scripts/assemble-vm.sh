#!/bin/sh
# 実験用: Golden Gate (x86_64) VM の器を組み立てる。
# hao-patcher generic プロファイル (iMac20,1、OVMF + OpenCore、ソフトウェア描画) を参照。
# 既存の LSM / Tahoe VM には触れない。VM は分離ディレクトリに作る。
#
# 使い方:
#   scripts/assemble-vm.sh                      # 空ディスクの VM (OpenCore + OVMF)
#   scripts/assemble-vm.sh --installer IMG      # hao USB インストーラ像を差し込む
set -eu
. "$(dirname "$0")/common.sh"

NAME="${LSM_ARM_VM_NAME:-golden-gate-x86}"
WORK="${LSM_ARM_WORK:-$HOME/golden-gate-x86-exp}"
DIR="${LSM_ARM_VM_DIR:-$WORK/vm}"
CPUS="${LSM_ARM_CPUS:-8}"
MEMORY="${LSM_ARM_MEMORY:-16G}"
DISK="${LSM_ARM_DISK:-80G}"
INSTALLER=""

while [ $# -gt 0 ]; do
    case "$1" in
        --installer) INSTALLER="$2"; shift 2 ;;
        *) echo "不明な引数: $1" >&2; exit 2 ;;
    esac
done

R="$(find_reims_ctl)" || { echo "reims-ctl が見つからない" >&2; exit 1; }
echo "reims-ctl: $R"
echo "VM: $NAME  dir: $DIR  cpus: $CPUS  memory: $MEMORY  disk: $DISK"
mkdir -p "$WORK"

if [ -n "$INSTALLER" ]; then
    # hao create-installer で作った USB インストーラ像 (raw/DMG)
    exec "$R" create "$NAME" --dir "$DIR" --installer "$INSTALLER" \
        --cpus "$CPUS" --memory "$MEMORY" --disk-size "$DISK" --logs true
else
    # reims-ctl create は --macos/--installer/--disk のいずれか必須。
    # 空の qcow2 を渡して OpenCore + OVMF + 空ディスクの器だけ作る。
    echo "インストーラ未指定: 空ディスクの VM のみ作成する。"
    echo "hao リリース公開後、macOS 上で hao create-installer --profile generic を実行し、"
    echo "その像を --installer で差し込むこと (docs/research.md 参照)。"
    qemu-img create -f qcow2 "$WORK/blank.qcow2" "$DISK"
    exec "$R" create "$NAME" --dir "$DIR" --disk "$WORK/blank.qcow2" \
        --cpus "$CPUS" --memory "$MEMORY" --logs true
fi
