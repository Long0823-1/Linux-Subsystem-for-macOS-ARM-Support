# hao-runtime 読解と組立ブロッカー (2026-12-09)

`lythka/hao-runtime` の大元コード・文書を読んだ記録。実行・ビルドはしていない
(取得した内容が実行リスク検査に引っかかったため、テキスト読解のみ)。

## hao-runtime が提供するもの

- ARM64/ARM64e macOS プログラムを Intel Mac 上で実行する変換 runtime。
  `libhao.dylib` (loader / JIT・interpreter・AOT 翻訳 / native call・callback bridge)、
  `hao` launcher、`hao-stub` (ARM 専用実行ファイルへ追加する x86_64 slice)。
- `HaoExec` kext: ARM 専用 Mach-O の exec を `/usr/libexec/hao` へ routing する
  image activator。対象カーネルごとに `kext/stamp_identity.py` で stamp する
  (カーネル関数アドレスの slide 検証付き)。stamp は「同じ commit の stamper で
  全 boot kernel collection に対して行う」ことが前提。
- payload 生成: `tools/hao-image-payload` が System root から runtime payload を作り、
  `payload-manifest.json` を出す。`tools/hao-install.py` が System volume へ入れる。
  `tools/hao_release.py` は release bundle の check / generate / preflight / materialize。
  preflight は `--kernel-input BOOT_KC` を要求する。
- dyld fix (`tools/dyld-ignition-fix.py`)、stub 埋込 (`tools/hao-embed`)、
  trusted cdhash list、interface units、AOT cache 生成は generate-locally で、
  Apple バイナリ自体は配布物に含まれない。
- 前提: 対象は AVX 以上の Intel Mac、ビルドは macOS + CLT + 対象 SDK
  (既定 macOS 27)。システムイメージ側で SIP/AMFI 緩和と、Intel カーネル・
  グラフィックスドライバ・ハードウェア対応が別途必要で、それは
  hao-patcher (image builder) の仕事と明記されている。

## ブロッカーとの関係

- `darwin27_boot_kc` (bootstrap BootKC) の生成手順・入手先は hao-runtime にも無い。
  hao-runtime は BootKC を入力として受け取る側 (preflight の `--kernel-input`) で、
  作る側ではない。HaoExec の stamp も既存の boot KC に対して行う。
- `kernel_repair_efi` / `kernel_repair_binding` / `intel_commpage_abi` の
  producer も hao-runtime には無い。これらは hao-patcher pipeline 側の row で、
  pinned capture と original/reference collection の入手先が未文書化のまま。
- したがって hao-runtime を読んでも組立ブロッカーは解けない。
  解けるのは「ARM ソフト変換の実体」と「payload の作り方・契約」であり、
  イメージ組立に必要なカーネル側入力は上流 (hao-assets release 公開、
  または darwin27_boot_kc 生成手順の公開) 待ちのまま。

## 自前で作れるもの (前提が揃えば)

- hao-runtime 自体のビルド (macOS + CLT + SDK。Tahoe guest は Xcode 26.5 で、
  macOS 27 SDK 前提の既定ビルドは未検証。macOS 26 向け別ビルドは文書あり)。
- System root があれば payload 生成・stub 埋込・AOT cache 生成・trusted list 作成。
  ただし Golden Gate System root と x86_64 shared cache、boot KC が揃って初めて
  preflight を通る。
- GPU: hao-runtime は描画を持たない。reims-vgpu 用 GPU pack (作成済み) は
  hao-patcher 側の recipe として組み込む第 2 段階のまま。generic 初回起動は
  ソフトウェア描画。

## 未検証

- hao-runtime のビルド・実行・テスト (実行リスク検査のため未実施。
  進める場合はユーザの明示承認が必要)。
- Tahoe guest 内での payload 生成、HaoExec stamp、ARM プログラム変換実行。
- Golden Gate イメージ組立・QEMU 起動・表示 (boot KC 入力不在のため不可)。
