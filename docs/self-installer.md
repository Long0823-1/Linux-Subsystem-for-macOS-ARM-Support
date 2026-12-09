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
- 本リポジトリ側で実装したのは、入力取得・検証、kit 組立（不足検出付き）、
  Recovery 側の入口（dry-run 既定）、GPU は reims-vgpu pack の注入。
  Recovery 内の実組立（materialize 本体）は hao pipeline 側の配線が残る。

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
| darwin27_kernel | IPSW から `src/kernel/foundation` | 未生成 |
| golden_gate_userspace | IPSW から `src/host-tools/userspace-payload` | 未生成 |
| darwin27_boot_kc（prelinked Boot+System KC） | bootstrap ビルドで kmutil リンク。既存 Tahoe guest でも kc-hook Intel 分岐でリンクできる設計。Linux 不可。Recovery の kmutil は kernel-only のため **prelinked 方式が本命**（`pipeline/prelinked_kc.py` が sha256 検証付きで配置） | 未生成 |
| intel_commpage_abi / IntelCommpage.kext | KDK 25G342 + Rosetta cryptex（26B131 IPSW）から Tahoe guest の Xcode でビルド可。complete-profile → commpage-kext 低レベル経路で自前 KC 対応 | 未生成 |
| kernel_repair_efi / binding | 純 Python。kc-binder は任意 Boot KC から repairs + commpage テーブル計算可（binder-only ブート未証明） | 合成テスト合格（下記） |
| tahoe donors / tahoe_kmutil / tahoe_kc_builder | installer + KDK から `tahoe-donors`、OS cryptex cache から kc-builder 切り出し | 未生成 |
| hao_runtime payload | Tahoe guest でビルドし `hao-image-payload` | 未生成 |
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
`--execute` は対象ボリューム明示 + 破壊確認フラグ必須で、現時点では
materialize 本体の配線前であることを明示して**書き込み前に停止**する
（rc=3）。対象ボリュームを推測しない。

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

## 残ブロッカー

1. 自前生成物一式が未生成。特に prelinked KC は Tahoe guest 内の
   kmutil リンクが要り、guest の sudo が必要な段はユーザ入力が要る
   （推測禁止）。guest はコピー／別領域で作業し、既存 VM は壊さない。
2. Recovery 内 materialize 本体の配線（hao pipeline の組立入口を
   Recovery-only 実行に接続する部分）。recovery-install.sh は
   その手前で明示停止する。
3. kc-binder 単独（binder-only）で bind した KC のブート未証明。
   記録済み kernel_repair_efi との一致確認が先。
4. generic プロファイル自体が上流未証明（QEMU インストール→初回ブート）。
   reims-vgpu pack も Darwin 27 実イメージ未検証。
5. インストーラ像への詰め込み（Recovery BaseSystem + ESP + kit を
   1 像にする工程）は未実装。kit ディレクトリまでは本スクリプトで作れる。
