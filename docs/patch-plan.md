# hao-patcher patch 適用計画（大元コード読解に基づく）

2026-12-09、hao-patcher 大元（Long0823-1/hao-patcher、HEAD eb2beab7、
上流 lythka/hao-patcher）を読み、patch の当て方を確定した記録。
推測ではなく、以下は全て大元コード・文書の記載に基づく。

## 結論

- patch は「既存システムへ後から当てる」ものではない。hao の方式は
  **イメージ組立時に recipe（`patches/NAME/patch.json`）として宣言適用**する。
  1 ファイル 1 origin、overlay materialize、target step（KC リンク、
  cryptex seal、stub 埋込）という機構（`pipeline/materialize.py`、
  `pipeline/ledger.py`、`docs/builder-path.md`）。
- generic プロファイル（VM 向け、iMac20,1、ソフトウェア描画）の set は
  21 recipe（`pipeline/sets/generic.txt`）:
  darwin27-kernel → golden-gate-userspace → hao-runtime →
  dyld/launchd/WindowServer filter/CoreSpotlight/ControlCenter guards/
  native-identities → opencore-generic → hao-opencore → キャッシュ系
  （optional）→ update-policy/deep-sleep-off/unsupported-daemons/
  fat-kext-mount/generic-skip-hello/hao-command。
- 組立には **Mac が必須**。APFS 整形・firmlink・codesign・Tahoe kmutil
  による KC リンク・cryptex seal は macOS 側の道具で、通常 macOS でも
  不可（installer Recovery / hao 起動 Mac / builder VM 内のみ）。
  Linux で可能なのは読解・静的検証（`pipeline/patches.py plan/check` は
  純 Python で Linux 実行確認済み）と、出来上がったイメージの QEMU 起動。
- generic は上流でも未証明（README「not yet shown working」、
  builder-path「QEMU インストール→初回ブート未実証」）。

## GPU patch

- 大元の GPU patch 7 件（golden-gate-metal27、metalold-selectors、
  golden-gate-metal-framebuffer、golden-gate-metal-argbuf、
  golden-gate-metal-libraries、metal-compiler-compat、
  golden-gate-hd4000-planes）は**全て Intel HD 4000 専用**
  （各 `patch.json` の `requires.gpu: ["intel-ivb"]`）。
  HD4000 MTL ドライバへ weak load を刻む方式のため、generic/VM にも
  reims-vgpu（RX570）にもそのままでは当たらない。
- generic は GPU pack を含まずソフトウェア描画固定
  （`packs/generic.json`、`oclp_patchsets: []`）。
- VM 仮想 GPU 向け pack は大元に無い。GPU 対応は
  `docs/layout.md`「What a new Mac or GPU adds」の手順で
  kind `gpu` の platform pack + recipe 群を新規作成する作業になる。
- GPU 非依存でソフトウェア描画に関係するのは base pack の
  display-state shim と windowserver-filter shim（`gpu: any`、
  SkyLight/CoreDisplay UUID 一致が条件）のみ。generic set に含まれる。

## 実行経路（patch を実際に当てるには）

1. **release 経路（本命）**: macOS 13+ の Mac で
   `hao create-installer --profile generic --image FILE`。
   release が generic profile を含む場合のみ。2026-12-09 時点で
   lythka/hao-assets / lythka/hao-patcher ともリリース無し（gh で確認）。
   手元の Tahoe guest（x86_64 macOS VM）が「Mac」として使えるかは
   release 公開後に検証する（doctor の Xcode + Metal toolchain 要求が
   generic にも及ぶかはコード上未分離）。
2. **ソース構築**: Apple silicon Mac + builder VM + 入力一式
   （Golden Gate IPSW 26B131、Tahoe installer/KDK 25G342、OCLP、
   OpenCore 1.0.5、hao-runtime payload pin 等、全て hash pin）。
   自前アセットは Xcode 27（Apple silicon 専用）でビルドされ
   release に凍結されるため、release 無しでは入力が揃わない。
3. イメージが出来たら Arch の x86_64 QEMU/KVM 実験 VM
   （`~/golden-gate-x86-exp/vm`、iMac20,1、OVMF+OpenCore）へ
   USB イメージを差し込み、Recovery で組立、初回ブートを確認する。
   QEMU 構成は大元 `src/vm/qemu-vm/qemu-vm` が正本
   （q35、IvyBridge CPU、-vga std、xhci+usb-kbd/tablet、vmxnet3）。
   LSM 実験では KVM + reims-vgpu への置換を検証する。

## ブロッカー

1. hao release 未公開（入力・自前アセットが揃わない）。
2. 組立に Mac 必須（Tahoe guest 代用は未検証）。
3. generic 自体が上流未証明。
4. GPU は新規 pack 開発（既存 GPU patch は HD4000 専用で流用不可）。
5. 容量: ビルド約 175 GB、イメージ 80 GiB、対象ディスク 110 GB 以上。
