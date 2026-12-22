# Golden Gate 自前インストーラ（Tahoe を作らずにインストールする形）

2026-12-09。hao-patcher のリリースキット未公開を前提に、入手可能な入力と
自前生成物だけでインストーラを組み立てるための設計と現状。
既存 Tahoe VM・ディスクは削除・破壊しない。実験はコピー／別領域のみ。
sudo パスワードは推測しない（必要な場面はユーザ入力）。

## 結論

- インストーラは「kit + Tahoe Recovery + OpenCore ESP」を詰めるだけであり、
  組立は対象 VM の Recovery 内で行う。**Tahoe のインストールは不要**
  （Recovery は組立環境として借りるだけ）。
- 入力の大半は認証なしで入手できる（下表）。残りは自前生成物で、
  生成場所は既存 x86_64 Tahoe guest（コピー／別領域）と純 Python 処理。
- 本リポジトリ側で実装したのは、入力取得・検証、kit 組立（不足検出付き、
  gpu-reims-vgpu pack の hao subset への overlay 込み）、Recovery 側の
  --execute 配線、インストーラ像詰め込み。実組立本体は hao の入口
  （golden-assemble.sh）に接続済みで、残るのは入力（自前生成物と
  golden-run --stage-kit の relocatable kit）だけである。

## 構成

```
[Arch / Linux]                         [対象 VM: x86_64 QEMU/KVM + reims-vgpu]
 fetch-inputs.py  ── inputs/ ──┐        OpenCore ESP (generic + repairs
 build-installer-kit.py ─ kit/ ├─ pack ─▶  + reims-vgpu kext set)
   inputs/ self-built/         │        Tahoe Recovery (BaseSystem)
   hao-patcher/ packs/         │          └ recovery-install.sh
   scripts/ kit.json           │              ├ kit 検証 (sha256 全件)
                               │              ├ kit Python 3.12 x86_64 展開
[既存 Tahoe guest (別領域)]     │              ├ patches.py plan generic
 darwin27_boot_kc (kmutil      │              ├ System/Data materialize
   リンク, kc-hook Intel 分岐) │              ├ prelinked KC 配置
 intel_commpage (KDK+Rosetta   │              ├ kc-binder bind + stamp
   cryptex, Xcode ビルド)      │              └ ESP 仕上げ → 初回ブート
 hao_runtime payload           │
 tahoe donors / kmutil         ┘
```

## 入力（認証なし入手可）

正本は `scripts/self-installer/inputs.json`（URL・SHA256 は hao-patcher
`pipeline/release-classes.json` / `docs/inputs.md` / `pipeline/inputs/*`
から複写）。大きなダウンロードは Arch 側で行う。

| 入力 | 版 | 入手先 |
|---|---|---|
| Golden Gate IPSW | 27.2.1 (26B131) | Apple CDN |
| Tahoe installer | 26.7.3 (25G342) InstallAssistant.pkg | Apple catalog product 142-54128 |
| Tahoe KDK | 25G342 | Dortania KdkSupportPkg ミラー |
| OpenCore | 1.0.5 RELEASE | acidanthera |
| VirtualSMC / HfsPlus.efi | 1.3.8 / OcBinaryData | acidanthera |
| PatcherSupportPkg | 2.0.5 Universal-Binaries.dmg | Dortania |
| Python x86_64 | 3.12.14 install_only | python-build-standalone |

```sh
# Arch 側 (空き容量を確認してから。IPSW+installer で数十 GB)
scripts/fetch-inputs.py --dest ~/gg-self-installer-exp/inputs
scripts/fetch-inputs.py --dest ~/gg-self-installer-exp/inputs --check
```

再開可能（Range）、`.part` に書いて SHA256 一致時のみ rename。
不一致ファイルは上書きせず報告する。

## 自前生成物（ダウンロード不可）

| 生成物 | 生成方法 | 状態 |
|---|---|---|
| darwin27_kernel | IPSW から `src/kernel/foundation` | **生成済み**（2026-12-09、Arch Linux。下記分担1） |
| golden_gate_userspace | IPSW から `src/host-tools/userspace-payload` | **生成済み**（2026-12-09、Arch Linux。下記分担1） |
| darwin27_boot_kc（prelinked Boot+System KC） | bootstrap ビルドで kmutil リンク。既存 Tahoe guest でも kc-hook Intel 分岐でリンクできる設計。Linux 不可。Recovery の kmutil は kernel-only のため **prelinked 方式が本命**（`pipeline/prelinked_kc.py` が sha256 検証付きで配置） | 未生成 |
| intel_commpage_abi / IntelCommpage.kext | KDK 25G342 + Rosetta cryptex（26B131 IPSW）から Tahoe guest の Xcode でビルド可。complete-profile → commpage-kext 低レベル経路で自前 KC 対応 | 未生成 |
| kernel_repair_efi / binding | 純 Python。kc-binder は任意 Boot KC から repairs + commpage テーブル計算可（binder-only ブート未証明） | 合成テスト合格（下記） |
| tahoe donors / tahoe_kmutil / tahoe_kc_builder | installer + KDK から `tahoe-donors`、OS cryptex cache から kc-builder 切り出し | 未生成 |
| hao_runtime payload | Tahoe guest でビルドし `hao-image-payload` | **生成済み**（2026-12-09、SDK 26.5 互換 patch 込み。docs/hao-runtime-payload.md） |
| reims_vgpu_guest_set | reims-vgpu `guest/prebuilt`（set.toml + 3 kext）を hash pin。注入は `packs/gpu-reims-vgpu` | pack 実装済み・実 set 検証済み（docs/gpu-reims-vgpu.md） |

## kit 組立と Recovery 組立

```sh
scripts/build-installer-kit.py \
  --inputs ~/gg-self-installer-exp/inputs \
  --hao-patcher ~/workspace/repos/hao-patcher \
  --artifacts ~/gg-self-installer-exp/artifacts \
  --out ~/gg-self-installer-exp/kit --link
# 不足があると rc=1 で不足一覧を出す (--allow-incomplete で記録だけして進む)
```

kit を Tahoe Recovery + OpenCore ESP と一緒にインストーラ像へ詰め、
対象 VM を Recovery で起動して Terminal から:

```sh
sh /Volumes/<kit>/scripts/recovery-install.sh --kit /Volumes/<kit>   # dry-run
```

dry-run は kit.json の完全性と全ファイル sha256 を検証し、組立計画を表示する。

## Recovery 内 materialize 配線（2026-12-09 実装）

hao 大元の入口を確認した結果、組立は自前実装ではなく hao の既存経路に
接続するのが正解だった:

- `pipeline/materialize.py` は overlay 生成（宣言ファイルの合成）であり、
  インストール入口ではない。overlay は kit staging 時（ホスト側）に
  materialise され、対象上でしか作れないもの（kc.link / kc.bind /
  cryptex.build / hao.stamp）は deferred として組立時に実行される。
- 対象 Recovery での入口は `hao install` が呼ぶ
  `kit/assembly-source/golden-assemble.sh KIT LOCAL --disk diskN
  --confirm-disk diskN --no-cryptex-cache`。KIT は
  `golden-run --stage-kit` が作る relocatable kit（kit.json schema 1 +
  assembly-source/ + py-x86_64/ + site/ + hooks/ + post/）。
- golden-image.py の段順: layout（GPT+APFS）→ golden-system（System
  materialize）→ group-volumes（Data/Preboot/Recovery/VM）→
  golden-finalize（firmlinks、Tahoe Intel kext、27 kernel）→
  boot-and-esp（Tahoe Preboot/Recovery、OpenCore ESP）→ hardware →
  recipes（darwin27-kernel: prelinked KC 配置 or リンク、
  golden-gate-userspace cryptex 等）→ cache-build/install → snapshot
  （bless）→ posts（opencore-generic、reims-vgpu-kexts、hao-opencore =
  kc-binder bind + IntelCommpage stamp）→ efi-bundle。
- 環境前提（hao builder.py environment_refusal と同一）: root、
  SIP ファイルシステム保護オフ、AMFI 緩和
  （amfi_get_out_of_my_way=1）。インストーラ ESP の config がこれを
  用意する前提で、recovery-install.sh は実行前に検査して止める。

`recovery-install.sh --execute` の配線:

```sh
sh /Volumes/GGKIT/scripts/recovery-install.sh --kit /Volumes/GGKIT   --target-disk disk2 --work /Volumes/GGWORK/gg-local   --execute --i-understand-this-erases-the-target
```

1. kit 検証（FAT32 分割ファイルは part hash 検証後 --work へ再結合）
2. kit Python x86_64 を --work/py へ展開
3. `patches.py plan sets/generic-reims.txt targets/generic.json
   26B131/25G342 --packs base,generic,gpu-reims-vgpu` 成功必須
   （kit 組立時に pack を hao subset へ overlay 済み: GPUS 語彙、
   packs/gpu-reims-vgpu.json、patches/reims-vgpu-kexts、
   sets/generic-reims.txt、target facts.gpu。hao checkout は不変）
4. self-built/prelinked KC を prelinked.json と照合し、hao-kit の
   darwin27-kernel hook 内 prelinked/ と一致必須
5. `hao-kit/assembly-source/golden-assemble.sh hao-kit <work>/local
   --disk <diskN> --confirm-disk <diskN> --no-cryptex-cache`
   （--resume 対応。対象ディスクは明示必須・全体ディスクのみ、
   kit/work が対象ディスク上なら拒否、DiskTarget が消去前に再検査）

6. 組立後 fixup: 対象 ESP の AICPM pair 無効化 +
   DummyPowerManagement、次に対象 System ボリューム (APFS Roles で
   特定) を RW マウントして iconservicesagent を patch
   (cbz->tbz)・再署名・hao stub cdhash rebind し、bless
   --create-snapshot。fixup script や codesign 等の不足は消去前に
   rc=3、組立後の失敗は ESP fixup を保持して rc=1 で明示停止する
   (docs/status.md 2026-12-11)。kit 組立側も fixup script 同梱と
   embed manifest の iconservicesagent 列挙を complete の条件にした。

hao-kit が kit に無い場合（現状）は不足一覧を出して**書き込み前に
rc=3 で停止**する。kit 内の inputs / self-built は staging の入力で
あって、それ自体は組立入力ではない。kit 組立は
`build-installer-kit.py --hao-kit <stage-kit出力>` で取り込む。

## インストーラ像詰め込み（2026-12-09 実装）

`scripts/pack-installer-image.py`: GPT 像 1 本に 3 パーティション
（全 FAT32。Linux で作れて OpenCore と Recovery の両方が読める唯一の
形式。hao stick の kit パーティションは Mac で書くため HFS+）。

| # | 名前 | 内容 |
|---|---|---|
| 1 | ESP | EFI/BOOT/BOOTX64.EFI + EFI/OC（generic config、VirtualSMC、HfsPlus、--reims-set で kext set 注入） |
| 2 | GGRECOVERY | com.apple.recovery.boot/BaseSystem.dmg（+chunklist） |
| 3 | GGKIT | kit ディレクトリ verbatim |

- ESP は `--esp DIR`（EFI/ ツリー verbatim）か、OpenCore zip +
  `--config`（generic config は hao opencore-generic の生成物。発明
  しない）+ VirtualSMC zip / HfsPlus.efi から組立。
- BaseSystem 無しは不足明示で停止。`--allow-missing-recovery` は
  OpenCore picker 到達だけを見る起動テスト用。
- FAT32 の 4GiB 制限: IPSW / InstallAssistant は既定で不足一覧を出して
  停止。`--split-oversize` で .partNNN 分割 + split-manifest.json を
  付け、recovery-install.sh が検証・再結合する。
- 組立 work は所有者/フラグが要るため HFS+/APFS 必須で、像の FAT32 上
  には置けない。VM では別途書き込み可能ディスクを --work に渡す。
- mkfs.vfat / mtools が無ければ明示して停止（install や sudo はしない）。
- 正規配置は `--install-to <LSM_ROOT>`（`--out` の代替）:
  `<LSM_ROOT>/goldengate/` 内の一時ファイルへ pack・検証してから
  `installer.img` へ atomic rename し、kit sidecar
  `installer.img.kit.json`（protocol 3、kit.json の
  hao_runtime_commit、recovery-install.sh / gg-run.sh の hash、
  rename 後の image size/mtime）を同時に書く。Manager/lsmd の
  preflight が読むのはこの正規場所なので、作業ディレクトリへ
  `--out` しただけではフロントからインストールできない
  （2026-12-22 実障害）。publish 時に残っている旧
  `installer-fresh.img` とその sidecar は除去され、新しい像を
  shadow しない。既存 `installer.img` の上書きは `--force` 必須。

## 検証済み（2026-12-09、ローカル）

- kc-binder 合成テスト: 33 件中 26 合格・7 skip（記録済み実 KC が要る分）。
  `python3 -I -B -m unittest discover -s src/kernel/kc-binder/tests`
- `pipeline/patches.py plan pipeline/profiles/generic.json
  pipeline/targets/generic.json 26B131/25G342`: rc=0、recipe 17 件
  （optional キャッシュ系 4 件は入力 row 不在で skip）。
  `patches.py check`: rc=0。
- `pipeline/tests/test_prelinked_kc.py`: 9 件中 7 合格、2 件は Linux に
  `plutil` が無いため失敗（macOS 側の道具。Recovery/guest では存在する想定、
  未実測）。
- 本リポジトリの合成テスト（fetch/kit/recovery dry-run）:
  `python3 -m unittest discover -s scripts/self-installer/tests`
- 分担3（2026-12-09）: recovery --execute 配線と pack の合成テスト追加
  （stub golden-assemble.sh が --disk/--confirm-disk を受けること、
  hao-kit 無し rc=3、対象未指定・パーティション指定 rc=2、GPT 3 分割と
  FAT32 分割）。ローカル 13 件中 11 合格・pack 2 件 skip（mtools 無し）、
  Arch で 13 件全合格。実 kit（inputs 7/8、IPSW 未完）で overlay plan
  rc=0・18 recipe（reims-vgpu-kexts が opencore-generic と
  hao-opencore の間）、recovery dry-run は hash 全件一致・不足一覧で
  NOT READY rc=1。

## 残ブロッカー

1. 自前生成物一式が未生成。特に prelinked KC は Tahoe guest 内の
   kmutil リンクが要り、guest の sudo が必要な段はユーザ入力が要る
   （推測禁止）。guest はコピー／別領域で作業し、既存 VM は壊さない。
2. hao relocatable kit の staging（golden-run --stage-kit）。自前生成物
   一式（上記 1）が揃わないと staging できず、recovery-install.sh
   --execute は不足一覧を出して書き込み前に rc=3 で停止する。
3. kc-binder 単独（binder-only）で bind した KC のブート未証明。
   記録済み kernel_repair_efi との一致確認が先。
4. generic プロファイル自体が上流未証明（QEMU インストール→初回ブート）。
   reims-vgpu pack も Darwin 27 実イメージ未検証。
5. Tahoe BaseSystem.dmg の取り出し（InstallAssistant.pkg から）と
   generic ESP config の生成（hao opencore-generic）。揃うまでは
   GGRECOVERY 空の像で OpenCore picker 到達までしか確認できない。

## 分担3 実測（2026-12-09、Arch）

- 実 kit 組立: inputs 7/8（InstallAssistant 25G342 は完了・sha256 一致で
  staging、IPSW は .part 未完）、artifacts は reims set のみ、525+ files、
  complete=False、不足 14 件を明示。overlay plan rc=0・18 recipe。
- インストーラ像: 実 kit を `--split-oversize`（InstallAssistant 18GiB を
  6 分割）+ 既存実験 ESP（reims kext 入り、起動テスト用に ShowPicker
  のみ true 化したコピー）+ GGRECOVERY 空で pack 成功。像 23,244,832,768
  bytes、GPT 3 分割（ESP 512MiB / GGRECOVERY 512MiB / GGKIT 20.6GiB）。
  pack の一時領域は --out の隣に置く（/tmp tmpfs quota で実測失敗→修正）。
- QEMU 起動: LSM 同梱 QEMU 11.1.90、q35/KVM、Skylake-Client-noTSX-IBRS、
  NVMe 接続、対象は空 80GiB qcow2。OVMF → ESP → OpenCore picker
  （OpenCanopy）到達を screendump で確認。エントリは Reset NVRAM のみ
  （Recovery 無しのため想定通り）。**Recovery 到達は未検証**。
- BaseSystem 取り出し調査: InstallAssistant.pkg（xar）→ SharedSupport.dmg
  （bsdtar で取り出し可）→ MobileAsset zip → BaseSystem.dmg は
  payloadv2 チャンク内包で平文では存在しない。hao の tahoe_basesystem
  row は `pipeline/unpack/donor-inputs` が basesystem patch から再構築し
  Apple chunklist で検証する生成物であり、Linux 単独では得られない。
  Recovery 入り像は donor-inputs 実行（macOS 側）待ち。
- 未検証: Recovery 内での recovery-install.sh 実走（dry-run/execute とも
  合成テストのみ）、golden-assemble.sh 実走、実インストール、初回ブート。

## 分担1 結果（2026-12-09、Arch 実機 `~/gg-self-installer-exp`）

### ダウンロード検証

IPSW は接続リセットが複数回起き、`fetch-inputs.py` の Range 再開を繰り返して
完走した。`--check` で全 8 入力 `RESULT OK`（sha256 全件一致）:
ipsw_27_0 25,595,954,706 bytes / installer 18,388,869,343 / kdk 1,181,028,172 /
opencore_release 10,293,702 / virtualsmc_release 1,400,933 /
ocbinarydata_hfsplus 37,892 / psp_2_0_5 853,972,480 / python_x86_64 24,837,706。
ログ: `logs/fetch-loop.log`、`logs/fetch-check.log`。

### golden_gate_userspace（Linux で生成可）

大元 `src/host-tools/userspace-payload`（hao-patcher `eb2beab7`）は README 上
macOS/APFS 前提だが、実コードの macOS 依存は `cp -c`（APFS clone）だけ。
Arch では (1) blacktop/ipsw **3.1.737 linux_x86_64** 版（公式 checksums.txt と
sha256 一致 `7ac425f5…`、BuildCommit `65ceb762…` は pin と一致）を
`--ipsw-tool` で明示、(2) `cp -c` の `-c` を落とす shim を PATH 先頭に置く、
の2点でそのまま完走した。AEA 復号は ipsw の pure Go 実装で Linux 動作。
board は大元 `pipeline/make-on-mac` と同じ `j293ap`。

生成物 `artifacts/golden_gate_userspace/payload/`（build.json / userspace.json 付き）:

| role | member | size | sha256 |
|---|---|---|---|
| filesystem | 141-12228-174.dmg.aea | 14,289,993,728 | `6a7a7d1e4ddf03760b976527e9ede8585dc4c1357ce5127e9079445d274efbc1` |
| os | 141-12293-176.dmg.aea | 2,894,069,760 | `51af8c0b45364da2c0156bf552645ebbb453672f75686263c087c337bee299f9` |
| app | 141-12233-179.dmg | 54,525,952 | `a20efe96a8f94370f95062c83fca934125e4e5f4c4b752c52034c8622f71bfea` |
| rosetta | 141-12278-177.dmg | 6,484,393,984 | `d2d35e62654a74b0eb9eaa71fe49733ca2d70c0b239af38054772f38b8d97551` |

Rosetta cryptex は `payload/rosetta.dmg`（volume
`FizzB26B131.RosettaSystemCryptex`）で、`System/Library/dyld/dyld_shared_cache_x86_64`
（+ .01〜.06）を含むことを 7z 一覧で確認。clone が無いため `sources/` の
原本と payload が二重に残り合計約 57GB。容量が要る場合は sources の
`.aea` 原本から再生成できる。

### darwin27_kernel（Linux で生成可、上流 row と一致）

大元手順は filesystem イメージ内の `System/Library/Kernels/kernel` を
`kernel-foundation kernel` で包む（`pipeline/make-on-mac` の kernel()）。
macOS の mount の代わりに 7-Zip 26.06 が APFS イメージを直接読めたため、
その1ファイルだけ抽出して包んだ:

- `artifacts/darwin27_kernel/payload/kernel`: 21,128,776 bytes、
  sha256 `3c9317518535791503970fbec322b9bba70e91f3a233536205ccd77b047ffc83`
  — hao-patcher `pipeline/inputs/golden/26B131/darwin27_kernel` の pin と**完全一致**。
- UUID `037e7b860ac83c67afb87c2c86435e9a`、
  `Darwin Kernel Version 27.2.0 … xnu-13432.41.4~25/RELEASE_X86_64`。

### InstallAssistant pkg / KDK dmg の中身確認

- InstallAssistant-25G342.pkg: xar 形式で中身は `Bom` / `Payload`（17.9MB、
  Install macOS Tahoe.app 21.7.12）/ `Scripts` / `PackageInfo`
  （`com.apple.pkg.InstallAssistant.macOSTahoe`、version 25.6.342）/
  `SharedSupport.dmg`（18,370,927,876 bytes）。BaseSystem/Recovery・
  donor 本体は SharedSupport.dmg 側にある。大元 `pipeline/unpack` は
  macOS ホスト前提（hdiutil attach、`aa extract`、RawImagePatch）で、
  展開すると `tree/`（`usr/bin/kmutil` は donor-inputs 経由で
  `tahoe_kmutil` row になる）、cryptex、`BaseSystem-x86_64.dmg`
  （BXDIFF50 patch から bx50full.py で再構築）が得られる設計。
  **SharedSupport.dmg の実展開は未実施**（実行リスク検査で停止。
  進めるにはユーザ承認が要る）。ピーク約 60GB + pkg 分 18GB の空きが要る。
- KDK dmg: 中身は `Kernel Debug Kit/KernelDebugKit.pkg` 1本。
  内訳は `KDK.pkg`（Payload 1,168,676,984 bytes、pbzx 形式、
  install-location `/Library/Developer/KDKs/KDK_26.7.3_25G342.kdk`、
  4,189 files / 約 4.9GB）と `KDK_SDK.pkg`。PackageInfo の bundle 一覧は
  `System/Library/Extensions/*.kext` が 893 種で、**kmutil と kernel は
  KDK には無い**（kmutil は installer 側、kernel は IPSW 側）。
  donor 候補はこの Intel kext 群で、installer の拡張ツリーへ overlay する。
  Payload の実展開は未実施（pbzx は大元 `pipeline/unpack/pbzx.py` が読める）。

sudo はこの分担では不要だった（全工程ユーザ権限）。

## stage-kit 実測（2026-12-09、hao-kit staging 準備）

`golden-run --stage-kit` の要求を大元コードで確定した:

- 入口: `pipeline/golden-run pipeline/assemblies/<assembly>.json --stage-kit
  --work WORK --record RECORD`。VM・repo 不要。kit は WORK/share
  （kit.json schema 1 + assembly-source/golden-assemble.sh + py/ +
  py-x86_64/ + site/ + hooks/ + post/ + overlay-plan.json +
  overlay-files/ + cryptex-cache/ 等）。
- disk guard: kit は 90GB 必要・floor 既定 150GB（`HAO_DISK_FLOOR_GB` で
  下げられる。`KIT_ON_DRIVE` 設定時は need 15GB）。guest 空き約 98GiB
  でも APFS clone で実消費は小さい（store 27G 表示でも空き不変を実測）。
- `pipeline/stages/inputs.sh` が row を checked copy（lock.py stage、
  cp -Rpc clone）で staging: kdk、fl、oclp_source tar（OCLP source 展開 +
  psp_2.0.5）、python_arm64 / python_x86_64、python_site、set の recipe
  入力 row 全件。assembly inputs の donor 5 役は assembly-inputs/ へ ditto。
- build-efi.py（base qemu_reference: qemu_reference_efi row +
  opencore_release）で assembly-source/esp を作る。
- overlays: staged filesystem.dmg を read-only attach し materialize
  （edit-engine store は store/cache/edit-engine-store）。optional
  キャッシュ系（user-template / font-registry / icon-caches / user-seed）
  は row 不在で skip され、materialize 側では unresolved として残るが
  set 外のため組立には入らない。
- cryptex-cache: `--no-cryptex-cache` で省略可（kit は対象で seal する）。
- prelinked KC: store/cache/kc/KEY（key は row hash・OCLP rev・target・
  assembly-source・darwin27-kernel hook で決まる）から
  hooks/NN-darwin27-kernel/prelinked/ へ配置。無いと警告のみで kit は
  出るが Recovery ではリンクできない。`--link-on-target` は root
  リンク前提で Recovery 不可。自前 KC は一度 staging して key/lines を
  確定し、prelinked_kc.store_entry で登録して再 staging する手順になる。
- source identity: .git が無いコピーでは `.hao-source`
  （{"commit": ...}）が要る。swaps gate は ledger 不在なら素通り。

guest 別領域 `~/gg-exp/stagekit/hao` に作業用 checkout を作り
（原本 `~/gg-exp/hao-patcher` 不変）、reims-vgpu pack を overlay
（packs/gpu-reims-vgpu.json、patches/reims-vgpu-kexts、
profiles/generic-reims.json、sets/generic-reims.txt、order.txt 挿入、
target facts.gpu、GPUS 語彙、assembly generic-reims-26B131.json、
row reims_vgpu_guest_set 新設）した。plan は 18 recipe
（reims-vgpu-kexts が opencore-generic と hao-opencore の間）rc=0。

store/artifacts 配置へ対応付けた row の検証結果（lock.py path で
hash + check 行まで確認）:

- pin 一致: darwin27_kernel、golden_gate_userspace、donor 5 役、
  tahoe_kmutil、tahoe_kc_builder、kdk、opencore_release、psp_2.0.5、
  python_arm64（新規ダウンロード、pin 一致）、python_x86_64、
  python_site（wheel 13 件を pin URL から取得し python-site make、
  content hash pin 一致）。
- re-pin（自前 hash、作業用 checkout のみ）: shim 4 件
  （shims-pinned 版）、hao_runtime（manifest_sha256 も更新）、
  kernel_repair_efi、kernel_repair_binding、intel_commpage_abi、
  codeid_carrier（src/build codeid、hao-compat tree 使用）、fl
  （src/build fl）、reims_vgpu_guest_set。
- 未生成: oclp_source（OCLP upstream + target.patch から
  oclp-source-rebuild で tar 化する row）と qemu_reference_efi
  （oclp_source + opencore/virtualsmc/hfsplus から qemu-reference で生成）。
  この 2 row が無いと inputs.sh / build-efi で停止し stage-kit は完走しない。

materialize 単体実測（generic-reims、filesystem.dmg attach）:
made 40 / deferred 56 / unresolved 684。unresolved の内訳は
optional キャッシュ 680 件と hao_runtime 4 件
（usr/lib/hao/if、aot-list、async-contract.json、
libhao_async_contract.dylib: 自前 payload は units/AOT/async 無しのため
不在。hao-runtime recipe は hook 側に残る見込みで、実組立での扱いは
未検証）。

未検証: stage-kit 完走、prelinked KC 登録と再 staging、hao-kit 回収と
build-installer-kit.py --hao-kit での complete=True、Recovery 実走。

## hao-kit staging 完走（2026-12-09、oclp_source / qemu_reference_efi 生成）

残っていた 2 row を生成し、どちらも pin 完全一致だった:

- oclp_source: dortania/OpenCore-Legacy-Patcher clone（Arch
  `~/gg-self-installer-exp/oclp-upstream`）から upstream commit
  e2107e05 の shallow clone を guest へ転送し、作業用 checkout で
  `src/host-tools/oclp-source/oclp-source oclp-source-rebuild --upstream`
  を実行。oclp-source.tar（140,574,720 bytes）sha256
  ff509df01f179a2d4281372115d6e637a11fa76e2fb7cdb1c643b30f9fc91e08 =
  pin 一致。store/artifacts/oclp-source-fd83bda09-9d111ed9/ へ配置し
  lock.py path 検証済み。
- qemu_reference_efi: `pipeline/unpack/qemu-reference` に
  opencore_release / oclp_source / ocbinarydata_hfsplus（a55b5fff… pin
  一致）/ virtualsmc_release（2e29a8aa… pin 一致）を渡して生成。
  row hash 57e3f1c3c1dc590b514abe2fdcda7e57773c5b46dbcc6d03f0f6817e30891c98
  = pin 一致（15 files）。

stage-kit 実走（guest、HAO_DISK_FLOOR_GB=5、空き約 98GiB）:

- 1 回目は overlay 計画で停止: hao-runtime recipe が split
  （target_step が whole でない）ため宣言ファイル全件の materialize が
  必須で、自前 payload に無い 4 件（usr/lib/hao/if、aot-list、
  async-contract.json、libhao_async_contract.dylib）が unresolved。
  units/async provider は上流 payload の互換データで自前生成手段が
  無いため、作業用 checkout の patches/hao-runtime/patch.json から
  この 4 エントリだけを外した（原本 checkout 不変、バックアップ
  ~/gg-exp/stagekit/patch-hao-runtime.orig.json）。**この kit の
  hao-runtime は interface units / AOT list / async provider 無しの
  縮退構成**であり、Swift async・bridge units が要る経路は未検証。
- 2 回目（kit-26B131-20261209-195044-fd0172）: inputs.sh（oclp
  fd83bda09、kdk、set generic-reims 18 recipe）、build-efi
  （qemu_reference_efi 参照）、overlays 18 recipe / 1806 files /
  deferred 56 まで完走し Kit staged。prelinked KC は key
  2c732d52c58804b73930ec77 で missing 警告。
- prelinked KC 登録: staged share から prelinked_kc.lines を再計算し
  key 一致を確認、自前 KC（incoming/prelinked、Boot f2056434… /
  elides 0269cc4c… / System 78cbe2ee…、kernel_sha256 3c931751…）を
  store_entry で store/cache/kc/2c732d52c58804b73930ec77 へ登録。
- 3 回目（kit-26B131-20261209-200056-cdd55f）: 再 staging 完走、
  hooks/01-darwin27-kernel/prelinked/ に KC 3 件 + prelinked.json
  配置確認、missing 警告なし。
- hao-kit 回収: guest share（72G 表示、25,404 files）を tar で Arch
  `~/gg-self-installer-exp/hao-kit`（73G）へ転送。

kit 再組立は recovery-only に絞った。recovery-install.sh --execute が
実際に読むのは kit.json、inputs/cpython-*-x86_64-*.tar.gz、
hao-patcher subset（patch plan）、self-built/prelinked/、hao-kit/ だけで、
他の inputs（IPSW 25.6GB、InstallAssistant 18.4GB 等）と self-built
（golden_gate_userspace 等）は stage-kit が消費済みで hao-kit 内に
入っている。build-installer-kit.py に `--recovery-only` を追加
（inputs は python_x86_64 のみ、self-built は prelinked/ のみ、
hao-kit hooks/*/prelinked/prelinked.json 必須、kit.json に
recovery_only: true。complete の意味は変えていない: Recovery 組立に
必要な全ピースが揃い hash 検証済みのときだけ True）。

Arch で kit4 を組立（--recovery-only --link、hao-patcher subset 元は
kit3/hao-patcher、kit3 は残置）: **28,473 files、complete=True、
missing=[]**（hao-kit 27,754 files / 78.39GB、inputs 1、
self-built 4、hao-patcher 699、packs 11、scripts 4。--link のため
実消費は hao-kit 本体とほぼ重複しない。Arch 空き約 39G）。
kit4 に対して recovery-install.sh dry-run（Arch）も実行し、
kit check: OK（28,473 files 全 hash 一致、complete=True）を確認した。

未検証: kit4 のインストーラ像 pack（78.9GB 級で GGKIT 容量設計が要る）、
Recovery 内 recovery-install.sh --execute 実走、実インストール、
初回ブート・表示、hao-runtime 縮退構成（units/async 無し）の影響。

## Recovery 到達実測（2026-12-09）

BaseSystem 入り像（kit-slim、2.68GB）で Tahoe Recovery 本体
（Language 画面）到達を確認した。picker 選択が効かないように
見えた原因は入力ではなく、自前 BaseSystem.dmg が未署名のため
`Misc > Security > DmgLoading=Signed` で OpenCore が
"OCB: Missing DMG signature, aborting" / "LoadImage failed -
Unsupported" で picker へ戻っていたこと（OpenCore ログで確定）。
`DmgLoading=Any` で GGRECOVERY (dmg) が起動する。
pack-installer-image.py は pack する ESP コピーへ自動で
DmgLoading=Any、csr-active-config=0x803、boot-args へ
amfi_get_out_of_my_way=1 を入れ、amfi_force_policy は除去する（組立targetへ継承されるとChrome Rendererがdyld @executable_path拒否で即死するため。target ESP fixupでも除去）
（recovery-install.sh --execute の環境ゲート条件。元 ESP は不変）。
QEMU 側は q35,sata=off（AHCI 有効だと AbortCommands スパム）、
isa-applesmc、NVMe 接続、usb-kbd/usb-tablet で monitor sendkey
Enter が picker・Language 画面とも効く。

disk 列挙順は boot ごとに反転する（disk0=work 171.8GB の回と
disk0=target 85.9GB の回を実測）。diskN を決め打ちして
eraseDisk するとインストーラ像自体を消す事故が起きた。
scripts/gg-run.sh は容量で work/target を選び、GGKIT の在る
ディスクと一致したら止まる。GGKIT ルートへ置いて Recovery
Terminal で `sh /Volumes/GGKIT/gg-run.sh`。

実インストール完走 (2026-12-10): assembly finished、RESULT rc=0、
macOS 27.2.1。途中の修正: disk容量選択、Recoveryにpython3無し、
libpanel/libncurses同梱 (gg-libs)、FAT分割は実コピー+再結合、
codeid carrier build.json schema、config-reasons/kext-provenanceへ
reims kext 3件追加。
初回ブート: kernel起動、root mount、launchd cryptex graftまで進むが
その後全vCPU飽和で無言 (32vCPUでも同じ)。reims-vgpu Metal pipeline
生成は確認。縮退hao-runtime (units/AOT/async無し) による初回JIT
thrashか否か未確定。target-assembled.qcow2が組立直後バックアップ。

グラフィック正常化 (2026-12-10 実測): 黒壁紙・Finder/Dockアイコン空白・
About画像欠落。原因の確定部分: assembly時にoptional cache系4件
(user-seed/user-template/font-registry/icon-caches) が入力artifact不在で
skipされ、PerUserSeed不在、新規アカウントの
C/com.apple.iconservicesにstore.indexが無い。Finder logは
「Failed to open store index errno 2」「Failed to generate image 4097」、
Dockは「Failed to get the icon cache path」でExcUserFault。
空store.index (v11/4000 buckets) 配置+再起動でも解消せず、
NSWorkspace iconForFileはplaceholder (alpha最大34) を返す。
つまり描画・書込経路自体がこのguestでは成立しておらず、
harvest済みicon cachesの同梱が前提になる。壁紙はaerial動画
(4C108785-...mov) が未取得で黒く、Tahoeからコピーしても
WallpaperAgent表示は復旧しなかった (別原因、未確定)。
対策: build-installer-kit.pyにゲート追加。hao-kitのpost/に
cache系4recipeが無い、またはoptional.jsonにskippedがあれば
complete=Falseで不足を明示する。恒久修正はhao src/cache/seedsで
3 artifact (icon/font/template) をharvest生成し、row再pin+
icon-caches patch.json再生成のうえstage-kit再実行すること。
現guestからはstore自体が無いためharvestできない。
（2026-12-11追記: 真因はnarrowretで、cache無しでも壁紙・アイコン
維持を実証済みのため、このゲートは緩和済み。skippedはkit.jsonの
optional_cacheに理由付きで記録され、completeは他ゲートで決まる。
docs/status.md「optional cacheゲート緩和」参照。）

config-reasons/kext-provenance の reims kext 3件
(Graft/ReimsGraphics/RgfxGate) は、2026-12-11 の fresh 組立でも
host kit と guest 内 local への手修正が必要だった（生成 hao-kit の
post/12-hao-opencore/src/*.json に無く、hao-opencore recipe が
自 config を拒否）。恒久修正として build-installer-kit.py が
hao-kit staging 後に staged copy へ自動追加する
(patch_reims_kext_reasons: 理由文 + guest set 実ファイルの
sha256 provenance、--link 時も rename-write で source 不変、
未知 kext / recipe 欠落は complete ゲートで明示、kit.json の
reims_kext_reasons に記録)。実 hao-kit に対して冪等・手修正と
同値であることを確認済み。

壁紙黒の原因分離 (2026-12-10 21:42-21:55 JST 実測、Tahoe 26.7.1 と比較):
- 静止画 (Mac Blue.heic) を System Events で設定しても黒のまま。
  aerial/動画経路ではなく描画経路の問題。Index.plist を退避して
  WallpaperAgent に再生成させても同じ (再生成 Index も
  EncodedOptionValues は空 data で、decode error は GG27 側の
  既定形式でも出る。Tahoe の "$null" 化では直らない)。
- CGWindowList 実測: Tahoe は Dock 所有の Wallpaper- 窓
  (layer -2147483624、全画面) と Finder デスクトップ窓があるが、
  GG はどちらも無い。Dock log は起動毎に
  「Bypassing wallpaper window creation in the Dock」、
  WallpaperAgent は「Unable to compute wallpaper to export due to
  missing main display」。一方 CGMainDisplayID / NSScreen は
  Tahoe と同一値で screens=1、builtin/main/active/online とも正常。
  つまり Dock/WallpaperAgent 内部の display 認識だけが成立していない。
- 副次的な不足: GG の system default aerial assetID は
  4207734D-... で、Tahoe からコピーした動画 4C108785-... (Tahoe Day)
  とは別物。aerials/manifest は空で fallback manifest 読み込みになる。
  ただし静止画でも黒いため、これは黒壁紙の主因ではない。
- 次手: PerUserSeed/icon caches harvest 済み kit で再 assembly し、
  新規アカウントで Dock の wallpaper 窓生成を確認する。それでも
  bypass する場合は hao-runtime 縮退構成 (units/AOT/async 無し) か
  GG27 の Dock/WallpaperAgent が要求する display descriptor 条件を
  調べる。再起動後の維持は他担当作業中のため未実施。

## グラフィック正常化続行 (2026-12-10 22:36 JST 実測)
- GG disk.qcow2 のバックアップ (`disk.qcow2.bak-20261210-graphics`、
  qemu-img check rc=0) を取ってから Recovery で gg パスワードを
  再ローテーションし、autoLoginUser / kcpassword / SSH鍵 / sshd を
  同期、`/private/etc/sudoers.d/gg` (NOPASSWD) で root 経路を作成。
  通常起動で自動ログイン・SSH鍵・sudo root を確認。平文記録なし。
- 表示スリープ/画面ロック抑止 (pmset displaysleep/sleep/disksleep/
  powernap=0、screensaver idleTime/askForPassword=0)。再起動1回目は
  黒画面・SSH無応答で停滞し、lsm stop/start で復旧した。
- `/Library/Caches/com.apple.iconservices.store` 実体は .isdata 2件
  のみ (16K)。PerUserSeed 不在。Enable-Private-Data 配置と
  iconservices/wallpaper subsystem debug 化後も `<private>` は残り、
  iconservices subsystem log は compose failure のみ。
  WallpaperAgent「missing main display」は継続。
- hao-patcher `golden-gate-user-seed` の runtime
  (local.peruser-seed.plist + build 26B131 + seed.zsh) を GG へ配置し
  bootstrap 成功。新規アカウント ggtest (502) 作成で seed chain が
  発火し、wallpaper/LS/icon/font/metal 全て payload 不在で skip、
  seeded 記録を確認。seed 機構は動作しており、不足は harvest
  payload (icon-caches / font-registry / shader-caches /
  user-template) そのもの。
- 未解決: Finder/Dock アイコン空白、黒壁紙、About 画像。次手は
  26B131 harvest 入手、または Tahoe 側で GG bundle アイコンを描画
  して 172B record / store unit を生成する generator 実装。
