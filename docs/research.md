# 調査メモ: Golden Gate を Intel CPU で動かす

2026-12-09 調査。ユーザ訂正により ARM64 guest 方式は採用せず、
x86_64 + ARM ソフト変換方式とする。

## Golden Gate とは

- macOS 27 Golden Gate。2026-09-14 正式版、2026-12 時点の最新は 27.2.1 (26B131)。
- **Apple Silicon (AArch64) 専用**。Intel 対応は Tahoe (macOS 26) が最後。

## hao-patcher 方式 (参照元)

[hao-patcher](https://github.com/Long0823-1/hao-patcher) (上流 lythka/hao-patcher) は
Golden Gate を Intel Mac (第一対象 MacBookPro9,2 / HD 4000) で起動する:

| 部品 | 出所 |
| --- | --- |
| カーネル、System/Data、アプリ | Golden Gate IPSW (Darwin 27 x86_64 カーネルを含む) |
| Intel フレームワーク | Golden Gate の Intel (Rosetta) shared cache + 修正 |
| kext | Tahoe インストーラ + KDK の Intel バイナリ、OCLP 置換 |
| DriverKit、HID 等 | Tahoe インストーラ |
| 旧 GPU/Wi-Fi/音声 | OCLP PatcherSupportPkg |
| ブート/Recovery | Tahoe ブートファイル + OpenCore |
| ARM 専用プログラム | **hao-runtime**: x86_64 launch stub 埋め込み + HaoExec kext で変換実行へ振り分け |

- `generic` プロファイル: iMac20,1、GPU なし、ソフトウェア描画。
  ESP は OVMF 上でテスト済みの OpenCore (`qemu_reference_efi`)。
  初回証明は x86_64 QEMU (`-cpu IvyBridge`) 実行。
  ただし「generic イメージを QEMU でインストールして初回ブート」は未証明
  (docs/builder-path.md, 2026-11-19 時点)。
- 構築経路は2つ:
  1. **リリース経路**: macOS 13+ の Mac (Intel/Apple Silicon) で
     `hao create-installer` → USB インストーラ → 対象機 Recovery で
     `/Volumes/HAO/install`。Apple Silicon 不要。
  2. **開発経路**: Apple Silicon Mac + arm64 builder VM でイメージ構築
     (80GiB イメージ、ビルド約175GB)。
- **2026-12-09 時点、lythka/hao-assets にリリースが無い**
  (README の `hao` 取得 URL も現状取得不可)。
  よってリリース経路は未開始、開発経路は Apple Silicon Mac が無く実施不可。
  これが現時点の最大のブロッカー。

## フロント流用 (LSM)

[Linux Subsystem for macOS](https://github.com/Long0823-1/Linux-Subsystem-for-macOS) の
Manager/CLI、Window/Desktop モード、rootless 表示、guest agent、アプリ一覧等を流用する。
本リポジトリでは `lsm/` submodule として取り込み、Golden Gate 向け差分
(provisioner のプロファイル追加、インストーラ差し込み、SIP 緩和前提の設定) は
`patches/` に分離する。本体リポジトリは変更しない。

LSM 本体にも `src/lsm-arm64` として ARM64 アプリ変換 (rebar / maclator) の
概念整理があり、hao-runtime のシステムレベル変換と補完関係にある。

## 採用しない方式

- ARM64 QEMU guest (vmapple + Ambrosia + TCG): reims-vgpu が macOS 14/15/26 を
  x86_64 Linux TCG で確認済みだが、ユーザ指示により採用しない。
  (検証開始後に中止。IPSW 部分ダウンロードのみ残置、VM は未作成。)

## 参考

- https://github.com/Long0823-1/hao-patcher (docs/building.md, architecture.md, inputs.md, builder-path.md, install.md)
- https://github.com/Long0823-1/Linux-Subsystem-for-macOS
- https://github.com/steelbrain/reims-vgpu
- https://ja.wikipedia.org/wiki/MacOS_Golden_Gate
