# GPU patch を reims-vgpu 用に合わせる（kind gpu pack 新規作成）

2026-12-09。ユーザ指示「GPUもreims-vgpu用に合わせて」への対応。
hao-patcher 大元（HEAD eb2beab7）の recipe/pack 形式と GPU patch 群、
reims-vgpu 上流（Arch 実機 `~/reims-vgpu` HEAD 43208fdfd、読み取りのみ）と
LSM 実機資産（prebuilt kext set）を読んで設計した。推測は未検証として分けた。
作成物は [packs/gpu-reims-vgpu/](../packs/gpu-reims-vgpu/README.md)。

## 結論

- HD 4000 向け GPU patch 7 件は、**reims-vgpu では全て不要**。置換版も作らない。
  理由は単一: 7 件は全て「OCLP の旧 Metal スタック（MetalOld 306 + HD 4000
  MTL ドライバ + 3802/31001 コンパイラ）」の欠落・不具合を補うもので、
  reims-vgpu の guest にはそのスタック自体が存在しない。
- reims-vgpu 向けに新規に要るのは、**guest kext set の OpenCore 注入**だけ。
  それを kind `gpu` pack `gpu-reims-vgpu`（recipe 1 件 `reims-vgpu-kexts`）として
  hao 形式で作成し、静的検証と実 prebuilt set への適用テストまで実施した。
- Darwin 27 実イメージが無いため、起動・Metal 動作は未検証。ブロッカーは
  [docs/patch-plan.md](patch-plan.md) の通り hao release 未公開が先にある。

## reims-vgpu の guest 側構成（実測・上流文書）

ホストは RX 570 を Vulkan 経由で提示するが、**guest は AMD を一切見ない**。
Tahoe guest で「AMD Radeon RX 570 Series」と表示されるのはデバイス名の提示であり、
ドライバは AMD 製ではない。

| 部品 | 実体 | 出所 |
|---|---|---|
| PCI デバイス | `1234:5247`（準仮想。IOPCIPrimaryMatch `0x52471234`） | ReimsGraphics.kext Info.plist 実測 |
| framebuffer/accelerator kext | `ReimsGraphics.kext`（IOFramebuffer + IOAccelerator + RgfxDeviceControl の 3 personality、IOProbeScore 30000、graft-bound property match で gate） | 同上 |
| bind/route kext | `Graft.kext` 0.4.0。System KC の親クラス・import を実行時に検査して bind。欠落時は名前付きで拒否し guest は起動継続 | 上流 guest/graft/README |
| install/gate kext | `RgfxGate.kext`。Metal bundle を Data の `/Library/GPUBundles/reims-graphics.bundle` へ配置し rootless storage class と CDHash 免除を与える | 上流 design.md |
| Metal プラグイン | `reims-graphics.bundle`（NSPrincipalClass `RgfxMetalDevice`、LSMinimumSystemVersion 26.0）。accelerator の `MetalPluginName`/`MetalPluginClassName` 経由で Golden Gate 自前の Metal.framework がロード | guest/bundle/Info.plist |
| シェーダコンパイル | guest bundle が Metal 呼び出しを直列化し、ホスト側 metal2vulkan-runtime が Vulkan で実行。guest 内に旧コンパイラは無い | 上流 architecture.md |
| 注入経路 | OpenCore Kernel > Add（Graft → ReimsGraphics → RgfxGate の順、MinKernel 20.0.0 / MaxKernel 空）。reims-ctl が VM の OpenCore 像へ入れるのが通常経路 | guest/prebuilt/set.toml 実測 |
| option ROM | `ReimsGraphics.rom`（QEMU デバイス側。hao イメージ組立とは無関係） | LSM runtime prebuilt |

上流の対応範囲: x86_64 guest は macOS 26.4 以降でドライバがロード（README）。
arm64 guest では macOS 27.0.1 デスクトップ到達が上流で確認されているが、
**x86_64 + Darwin 27 の組み合わせは上流でも未確認**。ここが本実験の検証対象。

## HD 4000 版との対応表

hao 大元の GPU 関連 recipe は pack `intel-hd4000` / `metal-3802` / `metal27` に
分かれ、全て `requires.gpu: ["intel-ivb"]`。指定 7 件と、関連する追加分を判定した。

| hao recipe | 何をしているか | reims-vgpu 判定 | 理由 |
|---|---|---|---|
| golden-gate-metal27 | OCLP wrapper の代わりに 27.2.1 自前 Metal + shim + MTLCompiler 32023/32024 stand-in を置き、コンパイルを 31001/3802 へ route | **不要** | 置き換える対象（OCLP wrapper）が無い。reims は最初から 27 自前 Metal.framework + 自前 MTLDevice bundle で動く設計。stand-in の route 先（3802/31001）も存在しない |
| metalold-selectors | MetalOld 306 が答えない新 selector 686 件中実働 35 件を、HD 4000 ドライバへの weak dylib で追加 | **不要** | 答える主体は自前 `RgfxMetalDevice`。Darwin 27 framework が新 selector を送る可能性は残るが、それは bundle 側の更新事項であり hao patch では直せない（未検証項目に記載） |
| golden-gate-metal-framebuffer | 旧 backend が実装しない fragment framebuffer read を weak dylib で attachment texture read へ lowering | **不要** | ホストが実 Metal セマンティクスを Vulkan で実行する。framebuffer fetch の可否は bundle/ホストの能力表明の問題 |
| golden-gate-metal-argbuf | HD 4000 に無い argument buffer / ASTC を iCBE wrapper + weak dylib で実装 | **不要** | ホスト GPU（RX 570）の能力をそのまま提示する側。guest 側エミュレーションは不要 |
| golden-gate-metal-libraries | 27 の metallib（RenderBox/Tungsten/MPS 等）を旧 AIR コンパイラ向けに修復して差し替え | **不要** | metallib はホストコンパイラへ渡る。arm64 macOS 27 で上流が動いている事実は新 AIR 受理の傍証だが、x86_64 26B131 の metallib 実物は未検証 |
| metal-compiler-compat | OCLP の 3802 MTLCompilerService へ AIR 修復 dylib を初期 closure で読ませる | **不要** | 3802 サービス自体が無い。実行時生成シェーダ（MPSGraph 等）も bundle→ホスト経路 |
| golden-gate-hd4000-planes | HD 4000 ドライバが plane N>0 を plane 0 の pitch で読む不具合を shadow texture で回避 | **不要** | ドライバ固有バグ。reims は IOSurface plane を bundle/kext が自前処理する（上流 design.md に pitch 処理の記述あり） |
| golden-gate-hello（metal-3802） | hello シェーダ修復 + wrapper の un-skip | **置換検討** | 修復は不要。ただし generic 側の `generic-skip-hello` が Metal デバイス有りでも hello を skip する問題が残る。pack README の上流判断事項 |
| golden-gate-shader-caches | HD 4000 MetalOld のシェーダキャッシュ seed | **不要** | キャッシュ形式がドライバ固有。reims は自前キャッシュ |
| golden-gate-av1-encoder-x86 / live-text 系 | 旧スタック向け encoder / MPSNDArray 修復 | **不要** | 同上。動画は bundle の GVA 経路（ホストデコード） |
| base の display-state / windowserver-filter shim（gpu: any） | SkyLight/CoreDisplay UUID 一致条件の表示系 shim | **そのまま有効のはず** | GPU 非依存で generic set に既に入っている。Metal デバイス有りで挙動が変わるかは未検証 |

## 作成した pack

[packs/gpu-reims-vgpu/](../packs/gpu-reims-vgpu/README.md) に hao 形式で作成:

- `pack.json`: layer platform / kind gpu / platform generic-intel / opt_in /
  oclp_patchsets [] / phase installer / proven_on []。
  検出（OCLP patchset・board id）が無いため generic・metal27 と同じく名前で選ぶ。
- recipe `reims-vgpu-kexts`（stage post / status experiment）:
  input `reims_vgpu_guest_set`（上流 guest/prebuilt を hash pin する想定の新規 row）を
  set.toml の sha256 照合付きで ESP の `EFI/OC/Kexts` へ配置し、
  Kernel > Add へ set 順で登録する。opencore-generic の後、hao-opencore の前
  （order-fragment.txt）。System/Data には触らない。
  Metal bundle は RgfxGate が起動時に配置する上流設計のため recipe では入れない。
- `profile-generic-reims.json`: generic + gpu-reims-vgpu、release false。
- `target-fragment.json`: generic target の facts.gpu を ["reims-vgpu"] へ。
  GPU family `reims-vgpu` は新規語彙であり、`amd-polaris` の流用はしない
  （guest は AMD ドライバを見ないため、polaris 前提の recipe が誤って当たる）。
- `tools/check_pack.py`: hao の check 規則（pack/recipe/requires/order/profile/target）
  を鏡写しした静的検証。`--hao` 指定で大元 GPUS 未登録を警告する。

大元へ入れる際の残作業（pack README に詳述）: GPUS へ `"reims-vgpu"` 追加、
input row 新設、order.txt 挿入と hao-opencore の reason 登録、
generic-skip-hello の扱い決定。

## 検証済み / 未検証

検証済み（2026-12-09、Linux + Arch 実機読み取りのみ）:

- 静的チェック合格（GPUS 未登録の警告は想定通り）。
- apply 単体テスト 4 件合格（合成 ESP/set: 配置順序・冪等・sha 不一致時の
  無書き込み拒否・config.plist 無し拒否）。
- Arch 実機の実 prebuilt set（`~/reims-vgpu/guest/prebuilt`）に対し /tmp 合成 ESP で
  apply 実行成功。実 sha256 照合、3 kext 配置、Kernel > Add 登録
  （MinKernel 20.0.0 / MaxKernel 空）を確認。既存 VM・ディスクは無変更。

未検証（Darwin 27 実イメージが無いため実施不可）:

- イメージ組立への組み込み（input row・order・hao-opencore reason は大元変更が前提）。
- Graft が Darwin 27 カーネル + Tahoe donor 由来 System KC へ bind できるか
  （親クラス size/vtable・import 解決。失敗時は名前付き拒否でソフトウェア描画に
  落ちる設計のため、起動不能にはならない見込みだが未実証）。
- RgfxGate の MAC フック 6 件の prototype が Darwin 27 カーネルと一致するか
  （上流 design.md の per-OS checklist 事項）。
- hao イメージの SIP/AMFI 緩和下で RgfxGate の gate が想定通り働くか
  （上流は SIP 有効前提で設計・実証されている）。
- 27 自前 Metal.framework（x86_64）が IOAccelerator プラグインを列挙し、
  WindowServer が Metal 合成へ移るか。26B131 metallib をホストが受理するか。
- generic-skip-hello との競合、display-state/windowserver-filter shim の挙動変化。
- QEMU 側は実験 VM が既に `graphics = "reims-vgpu"`（scripts 側の作業範囲）。
  hao 大元の qemu-vm 参照構成（-vga std）からの置換は別途。

## RgfxGate Data 待ち修正（2026-12-19 実測）

GoldenGate 27.2.1 x86_64 では Data マウント完了が boot 後 69 秒で、
RgfxGate `installEntry()` の旧待ち 600×100ms（約60秒）が先に期限切れし、
`RGFX_GATE_NO_DATA_VOLUME` で bundle 未配置・Metal no-device になっていた。
署名は原因ではない。修正は `patches/reims-vgpu-rgfxgate-data-wait.patch`
（base: steelbrain/reims-vgpu `43208fdfd`）として保持する:

- x86_64 の待ち上限を約300秒へ延長。arm64e は約60秒のまま
  （BaseSystem pass + watch は不変）。
- 待ちの診断を IOResources `RgfxGateDataWait` と log へ記録
  （stage: IOBSD/context 待ち・`/Library/Preferences` 待ち・ready、
  最後の lookup errno、経過秒）。LSM の Metal probe が decode する。
- host log 文言の「about 60 s」固定を除去。

再ビルド手順（Mac 必須、Linux では不可）: patch 適用後
`make -C guest/rgfxgate test`、`make -C guest/bundle package`、
`make -C guest/rgfxgate BUNDLE_DIR=<署名済み reims-graphics.bundle>`。
set 化は `guest/tools/prebuilt.py stage/record/check` で、
`guest/prebuilt/set.toml` と `sources.toml` の hash pin を更新する。
2026-12-19 の実測ビルドは Tahoe guest（Xcode 26.5 / SDK 26.5）で
RgfxGate のみ再生成し、bundle payload は配置済み bundle と同一、
Graft/ReimsGraphics は上流 prebuilt のまま。新 RgfxGate sha256 は
`65bffbb9d7ade33ee6f6c89f76e6d859f064fd1cd4fc911877b3d449074d3e59`、
set.toml sha256 は
`786346f75d5b4dd546e28169c53d8d1f7c2a6ef0aed3d80df2d301ba34ef90d0`。
`prebuilt.py check` 合格。bundle の ad-hoc 署名は上流 Makefile の正規手順で、
署名検証・Gatekeeper・承認記録の迂回はしていない。

検証（隔離 GG-Validation-29、run 28 fresh-install guest の clone、
ESP の RgfxGate のみ差し替え）: data_wait ready 69秒、
`RgfxGateInstallResult=installed`、`/Library/GPUBundles` へ配置、
Metal compute probe 全 stage 合格（device/shader/pipeline/dispatch/
readback）。再起動後も present 72秒で probe 合格。Zed は first frame
描画（従来は Metal device 不在で window を開けなかった）。
未検証: 画面合成の目視（QMP screendump は VGA 側で黒）、
動画加速と Metal API 全体。

### 新規 SSD 導入（2026-12-20 実測）

隔離 run 31 で修正版セットを含む新規導入が完了し、GoldenGate 27.2.1
が起動した。RgfxGate は installed、Data ready は 79 秒。Metal の
device、shader、pipeline、dispatch、GPU readback と Zed の署名・CLI・
ローカル Git 回帰試験が合格した。画面合成試験は permission-required。

先行 run 30 は手動で差分を構成した際に旧 RgfxGate の出所ハッシュが
残り、hao-opencore の検証で停止した。既存の
`patch_reims_kext_reasons` をステージ済み hao-kit に適用し、
kit manifest を更新して再試験した。出所検証の無効化は行っていない。
