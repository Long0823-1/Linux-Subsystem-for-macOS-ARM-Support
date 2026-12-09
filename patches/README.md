# LSM フロントへの Golden Gate 差分 (計画)

フロントは `lsm/` submodule (Long0823-1/Linux-Subsystem-for-macOS) を流用し、
本体は変更しない。Golden Gate 対応で必要になる差分はここに patch として置く。

## 想定差分

1. **provisioner プロファイル追加**
   - Tahoe (x86_64, `--macos tahoe`) に加え、hao インストーラ像
     (`--installer <hao-usb.img>`) から作る Golden Gate プロファイル。
   - インストールは Recovery Terminal の `/Volumes/HAO/install` 実行が前提のため、
     LSM の headless 自動セットアップとは別経路 (手動/半自動) になる。
2. **SIP / セキュリティ前提**
   - hao 方式は SIP 部分無効・AMFI 緩和が前提。LSM の SIP 調整 UI の既定値を
     Golden Gate VM では緩和側にし、戻し操作で起動不能にならないよう警告する。
3. **guest agent**
   - agent は x86_64 バイナリのため Golden Gate 上でもネイティブ実行できる見込み。
     ARM 専用フレームワーク依存が無いか要確認 (hao-runtime 変換対象になる可能性)。
4. **表示**
   - generic プロファイルはソフトウェア描画。reims-vgpu のドライバが
     Golden Gate (Darwin 27) でロードできるかは未検証。まず Desktop モード、
     rootless はその後。

## 未着手理由

hao-patcher リリースキット未公開のため、実イメージでの検証ができない。
リリース公開後に実測しながら patch を起こす。
