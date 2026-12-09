# Linux Subsystem for macOS (ARM Support)

> **⚠️ 実験的プロジェクト (Experimental)**
> macOS 27 (Golden Gate) を **Intel CPU (x86_64)** の仮想マシンで起動し、
> ARM 専用ソフトウェアは**変換して実行**する実験用リポジトリです。
> 日常利用を想定していません。
> 本体 [Linux Subsystem for macOS (LSM)](https://github.com/Long0823-1/Linux-Subsystem-for-macOS)
> とは別リポジトリで、本体・既存 Tahoe VM には一切変更を加えません。

## 方式

Golden Gate は Apple Silicon (ARM64) 専用で、Intel 対応は Tahoe (macOS 26) が最後です。
ここでは ARM64 guest をエミュレーションするのではなく、
[hao-patcher](https://github.com/Long0823-1/hao-patcher) の方式を参考に、
x86_64 で Golden Gate を動かします。

```
┌─ フロント (LSM 流用) ─────────────────────────────┐
│ Manager / CLI / Window・Desktop モード / rootless │
│ guest agent / アプリ一覧・ショートカット            │
│   └─ submodule: Long0823-1/Linux-Subsystem-for-macOS │
└──────────────────────┬───────────────────────────┘
                       │
┌─ バックエンド (hao-patcher 参考) ─────────────────┐
│ x86_64 QEMU/KVM + OpenCore (OVMF) + reims-vgpu    │
│ Golden Gate System/Data + Darwin 27 x86_64 カーネル│
│ Tahoe 由来 Intel kext / ブートファイル / OCLP      │
│ ARM 専用プログラム → hao-runtime が変換実行         │
│   (x86_64 launch stub + HaoExec kext)              │
└───────────────────────────────────────────────────┘
```

- **フロント**: LSM の Manager/UI、Window/Desktop モード等をそのまま流用
  (`lsm/` submodule)。Golden Gate 向け差分は `patches/` と `scripts/` に置く。
- **仮想マシン組み立て**: hao-patcher の `generic` プロファイル
  (iMac20,1、GPU なし、ソフトウェア描画、OVMF 上でテスト済みの OpenCore ESP) を
  参照し、x86_64 QEMU VM を組み立てる。hao-patcher 側でも
  「generic イメージを QEMU でインストールして初回ブート」は未証明であり、
  本リポジトリの検証対象。
- **ARM ソフト変換**: hao-runtime が ARM 専用システムプログラムへ x86_64 launch stub を
  埋め込み、HaoExec kext がその他の ARM 専用プログラムを変換実行へ振り分ける。
  LSM 本体の `src/lsm-arm64` (rebar / maclator によるアプリ変換) とも概念を共有する。

## 現在の状態

[docs/status.md](docs/status.md) 参照。要点:

- hao-patcher のリリースキット (`hao create-installer`) がまだ公開されていない
  (lythka/hao-assets にリリースなし、2026-12-09 確認)。
  ソースからのイメージ構築は Apple Silicon Mac + builder VM が前提のため、
  現時点では Golden Gate イメージ自体を組み立てられない。
- VM の器 (x86_64 QEMU + OpenCore) の組み立てと、リリース公開後に
  インストーラを差し込む手順・スクリプトを用意するのが現在の到達点。
- 並行して自前インストーラ経路 ([docs/self-installer.md](docs/self-installer.md)):
  認証なし入力 (IPSW / Tahoe installer / KDK 等) の取得・検証、kit 組立
  (不足検出付き)、Recovery 側入口 (dry-run 既定) を実装。Tahoe の
  インストールは不要で、組立は対象 VM の Recovery 内。自前生成物
  (prelinked KC、IntelCommpage、hao-runtime 等) と Recovery 内
  materialize 配線が残ブロッカー。

## 使い方 (実験)

前提: x86_64 Linux + KVM、[reims-vgpu](https://github.com/steelbrain/reims-vgpu) の
`reims-ctl`。macOS 本体は同梱しません。

```sh
scripts/check-prereqs.sh        # 前提と hao リリース有無の確認
scripts/assemble-vm.sh          # x86_64 VM の器を組み立てる (分離ディレクトリ)
# 自前インストーラ経路 (docs/self-installer.md):
scripts/fetch-inputs.py --dest ~/gg-self-installer-exp/inputs   # 入力取得+sha256検証
scripts/build-installer-kit.py --inputs ~/gg-self-installer-exp/inputs \
  --hao-patcher ~/workspace/repos/hao-patcher \
  --artifacts ~/gg-self-installer-exp/artifacts \
  --out ~/gg-self-installer-exp/kit --link                      # kit組立 (不足は明示)
scripts/recovery-install.sh --kit ~/gg-self-installer-exp/kit   # dry-run 検証
# hao リリース公開後:
scripts/fetch-hao-release.sh    # hao ブートストラップ取得
# macOS 上で hao create-installer --profile generic により USB インストーラ作成
# → scripts/assemble-vm.sh --installer <installer.img> で差し込み、起動して
#   Recovery Terminal で /Volumes/HAO/install
```

## 注意

- **ライセンス**: Apple の macOS ライセンスは仮想化を Apple 製ハードウェア上に
  限定しています。PC 上での起動はその条件に反します。研究・実験目的です。
- hao 方式はセキュリティ緩和 (SIP 部分無効、AMFI 緩和、SSV/Secure Boot 無効) を伴います。
  失って困るデータを置かないでください。

## クレジット

- [Long0823-1/hao-patcher](https://github.com/Long0823-1/hao-patcher) —
  Golden Gate を Intel で起動するパッチ方式 (上流 lythka/hao-patcher、hao-runtime)。
  本リポジトリの発端であり、バックエンドの参照元。
- [Long0823-1/Linux-Subsystem-for-macOS](https://github.com/Long0823-1/Linux-Subsystem-for-macOS) —
  フロント流用元 (フォーク元 mxhm11cr/WSM)。
- [steelbrain/reims-vgpu](https://github.com/steelbrain/reims-vgpu) — 仮想 GPU と `reims-ctl`。
- OpenCore / OpenCore Legacy Patcher (Dortania)。

## ライセンス

自作コード・文書は MIT License。submodule の LSM および第三者コード、
Apple コンポーネントは各自の条件に従います。macOS 本体は含まれません。
