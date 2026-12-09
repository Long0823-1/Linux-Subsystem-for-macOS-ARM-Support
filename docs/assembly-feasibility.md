# Tahoe guest での hao-patcher 組立可否（先行検証、実測）

2026-12-09、ユーザ承認（hao コード実行可）のもと、Arch 実機上の Tahoe guest
（x86_64 macOS VM、VM 名 Tahoe）内で hao-patcher 大元
（HEAD eb2beab7）を実際に実行し、どこまで進み何が不足するか実測した記録。
guest 内の作業は実験用別領域 `~/hao-exp` のみ。システム領域は変更していない。
VM は検証後に元の停止状態へ戻した。ディスク・VM は削除していない。

## 結論

- **現時点では組立不可。** 決定的な不足は従来どおり **hao release 未公開**
  （`release.json` と入力アセットが無い）。2026-12-09 時点で
  lythka/hao-patcher / lythka/hao-assets とも GitHub releases は空（API で再確認）。
- ただし **Tahoe guest 自体は「build Mac」として使える見込み**が実測できた。
  doctor は（Python 3.14 を実験領域に入れれば）合格し、generic profile の
  build-image dry-run は完走した。release 公開後は、この guest で
  `hao build-image --target generic` / `create-installer --profile generic`
  を試す価値がある。
- 実組立の手前で止まった箇所は2つ: (1) release.json 不在、
  (2) 組立ステップの sudo パスワード（推測禁止のため未実施。ユーザ入力が要る）。

## guest 環境（実測）

| 項目 | 実測値 |
|---|---|
| macOS | 26.7.1 (25G241)、x86_64、iMac20,1 提示、SIP enabled |
| CPU / RAM | Intel Xeon Gold 6138 / 32 GiB（guest 提示） |
| 空き容量 | Data volume 空き 142 GiB（281 GiB 中）。APFS container 空き 152.2 GB |
| Xcode | 26.5 (17F42)、`/Applications/Xcode.app` |
| CommandLineTools | 26.6.0.0.1781586589（pkgutil） |
| Metal toolchain | **未導入**（`xcrun metal` → "missing Metal Toolchain"） |
| KDK | `KDK_26.7.1_25G241.kdk` あり（hao pin の Tahoe KDK 25G342 とは不一致） |
| Python | システム 3.9.6 のみ。python.org 3.14 なし |
| codesign | あり。実験領域で ad-hoc 署名・検証成功 |
| kmutil | あり（KernelManagement 487.100.11.700.1）。inspect 利用可 |
| diskutil / APFS | あり。実験領域で APFS イメージ作成・マウント・書込・detach 成功 |
| cryptexctl | **なし**（通常 macOS には無い。cryptex seal は Recovery/builder 側の仕事） |
| sudo | パスワード必須（`sudo -n true` 失敗）。未実施 |
| GPU 提示 | AMD Radeon RX 570 Series (RADV POLARIS10)、PCI 1234:5247（reims-vgpu） |

SSH 経路: Arch（`~/workspace/.ctl/ssh_config_arch`、host `arch`）→
guest-ssh 設定（`~/LSM/LSM-Runtime/runtime/config/guest-ssh.conf`、
user hirata、鍵あり）+ QEMU hostfwd 127.0.0.1:2222→22。
VM 起動/停止は lsmd API（127.0.0.1:17421 `/api/vm/start|stop|status`）。

## 実行結果（証拠）

hao-patcher（.git 除外 6.9 MB tar）を guest `~/hao-exp/hao-patcher` へコピーして実行。

1. `hao --help` / `hao status`: 動作。status は iMac20,1・macOS 26.7.1・SIP on を正しく認識。
2. `hao doctor --offline`（素の guest）: **rc=5 で不合格**。
   理由は Python のみ:「hao runs on Python 3.9; this place needs 3.14」+
   「python3.14 is not on PATH」。macOS 26.7.1 は合格、Xcode 26.5 は警告
   （Metal rows の byte 比較は 27.2、release proof 用）。
3. 実験領域に Python 3.14.11（python-build-standalone、x86_64-apple-darwin、
   `~/hao-exp/py314`、システム無変更）を入れて PATH を通すと
   `hao doctor`: **rc=0、「this Mac is ready for create-installer」**。
   残る警告は Xcode 26.5（27.2 でない）と release.json 不在の3件のみ。
   つまり doctor の Xcode + Metal toolchain 要求は generic/create-installer
   経路には及ばず、release proof（`doctor --for release`、rc=5 で Xcode 27.2 必須）
   だけの条件と実測で分離できた。
4. `hao detect`: rc=0。iMac20,1、packs は base のみ。
   「no rule for gpu 1234:5247 (RX 570): its hardware gets no pack」。
   reims-vgpu 向け GPU pack が無いことは detect でも裏付けられた。
5. `hao create-installer --profile generic --dry-run`:
   Python 不在時は doctor ゲートで rc=5。Python 3.14 後は doctor を通過し、
   「No USB drive found. Plug in a USB drive of at least 64 GB」で停止
   （dry-run でも USB 選択を聞く。何も書いていない）。
6. `hao create-installer --profile generic --plan`: **rc=4**。
   「There is no release.json beside hao」— release 未公開がここで決定的に効く。
7. `hao build-image --target generic --to ~/hao-exp/images --dry-run`: **rc=0 完走**。
   「macOS 27 26B131 for virtual machines and non-Apple PCs (a test baseline)」、
   4ステップ（Prepare the kit → Assemble the image on this Mac →
   Keep the reusable parts → Make the image bundle）の計画を表示。
8. `hao build-image --target generic --to ~/hao-exp/images`（実実行）:
   **rc=5**。「Administrator access is needed to assemble the image.
   Enter your password once」で sudo パスワード要求。推測禁止のためここで停止。
   ダウンロード・書込は一切発生していない（`~/Library/Caches/hao` 未作成）。
   なお docs 上、通常 macOS の build Mac では firmlink と起動スナップショットの
   2点だけ作れず、イメージに記録して対象 Mac 側で作る設計
   （docs/commands.md）。guest が通常 macOS であること自体は設計上許容される。
9. `pipeline/patches.py plan pipeline/profiles/generic.json
   pipeline/targets/generic.json 26B131/25G342`: rc=0。
   recipe 17件（darwin27-kernel → … → hao-command）が並び、
   optional なキャッシュ系4件は入力 row 不在で skip
   （user_template / font_registry / icon_caches / user_seed）。
   入力名（darwin27_kernel、tahoe_kmutil、hao_runtime、python_x86_64 等）は
   全て release pin アセットで、手元に無い。`patches.py check` も rc=0。
10. `hao verify-release --offline`: rc=4（release.json / SHA256SUMS 不在）。

## 不足項目（実測ベース、優先順）

1. **hao release（release.json + 入力アセット）** — 未公開。これが無いと
   create-installer --plan / verify-release / fetch は全て停止。
   generic set の入力（Golden Gate IPSW 26B131 由来 userspace、hao-runtime、
   Tahoe kmutil/KC builder、python_x86_64 等）と optional キャッシュ入力もここに含まれる。
2. **sudo パスワード（ユーザ入力）** — build-image 実組立と create-installer の
   USB 消去で1回必要。guest の管理者パスワード入力はユーザが行う必要がある。
3. **USB ドライブ 64 GB 以上**（create-installer 経路のみ）。build-image 経路
   （イメージ bundle を guest ディスクへ）なら不要。guest 空き 142 GiB は
   install.md の build Mac 要求（約 26 GB + ツール）を満たす。
4. Python 3.14 — 実験領域への user-local 配置で解消済み（`~/hao-exp/py314`）。
   release 経路では hao が自前 Python を持ち込むため本来は不要になるはず。
5. Xcode 27.2 / Metal toolchain — release proof と自前アセットのソース構築にのみ必要。
   generic 組立（release 経路）には doctor 上要求されないことを実測。
   ソース構築は Apple silicon + Xcode 27 前提のため、この guest では不可のまま。
6. KDK 不一致（guest 25G241 vs pin 25G342）— KC リンクを Tahoe kmutil で行う段で
   効くかは未検証。release 経路では kmutil 自体が pin 入力として来る
   （plan の tahoe_kmutil）ため、guest 側 KDK は使わない可能性がある。
7. cryptexctl 不在 — 通常 macOS の限界。設計上 seal は Recovery/builder 側で
   行うため、build Mac としての guest 利用は妨げないはず（未検証）。

## 検証済み / 未検証

検証済み:
- guest 環境一式（上表）、APFS イメージ操作、codesign ad-hoc、kmutil 存在。
- doctor の合否条件と、Python 3.14 配置による合格。
- detect / generic plan / build-image dry-run の完走。
- 停止点の特定: release.json 不在（rc=4）、sudo パスワード（rc=5）、USB 不在。

未検証:
- release 公開後の実組立（kit 準備→組立→bundle）が guest で完走するか。
- sudo 入力後にどこまで進むか（その先の不足は release が無いと測れない）。
- 組み上がったイメージの QEMU 起動（generic 自体が上流未証明）。
- KDK 25G241/25G342 不一致の影響、cryptex seal の分担が設計どおり働くか。

## 次の一手（release 公開後）

1. guest `~/hao-exp` で release の `hao` を取得し `hao doctor` → 
   `hao build-image --target generic --to ~/hao-exp/images`（sudo はユーザ入力）。
2. bundle が出来たら Arch の実験 VM（`~/golden-gate-x86-exp/vm`）へ差し込み、
   Recovery 組立→初回ブートを確認する。
