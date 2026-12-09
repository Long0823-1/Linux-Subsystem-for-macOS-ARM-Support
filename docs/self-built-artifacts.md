# 自前生成物（Tahoe guest 実測、2026-12-09 分担2）

既存 Tahoe guest（macOS 26.7.1 25G241 x86_64、Xcode 26.5、SIP on）内
`~/gg-exp` の別領域のみで生成。システム領域無変更、VM は終了後停止状態へ復元。
生成物は Arch `~/gg-self-installer-exp/artifacts/` へ回収済み。
hao-patcher eb2beab7、hao-runtime d25585f。

## 結論

- **pin と完全一致で生成できた**: darwin27_kernel、golden_gate_userspace、
  tahoe donors 5 役、tahoe_kmutil、tahoe_kc_builder、tahoe_os_cache_x86_64h、
  KDK donors 4 件。sudo 不要だった。
- **sudo が要る段が確定**: darwin27_boot_kc（prelinked KC）の kmutil リンク。
  kext ツリーが root 所有でないと kmutil は無言で kext を除外し kernel-only KC
  になる。`kmutil print-diagnostics` が
  `Invalid ownership (501:20) should be (0:0)` を出す。ツリーの
  `chown -R 0:0`（または組立全体を root 実行）に guest 管理者パスワードが要る。
  IntelCommpage は Boot KC 前提（complete-profile）のため連動して未生成。
- **hao-runtime は Xcode 26.5 ではビルド不可**: `src/spawn_pref.c` の
  `O_CLOFORK` が macOS 27 SDK の識別子で、26.5 SDK に無い（pin commit
  f3abab48 でも同じ）。payload 生成も System root 前提で未実施。
  （その後 O_CLOFORK 値を確定し互換 patch でビルド・payload 生成まで
  完走。docs/hao-runtime-payload.md）
- **shim 群は作れるが pin bytes とは変わる**（re-pin 前提）。

## 生成物と hash（hao-patcher pin との照合）

| 生成物 | sha256 / 内容 hash | pin |
|---|---|---|
| darwin27-kernel/payload/kernel | `3c931751…` | 一致 |
| golden-gate-userspace/payload（userspace.json 除く） | `060bd378…` | 一致（Arch 側は分担1の `golden_gate_userspace` と重複のため回収コピーは削除） |
| tahoe-boot-donors（build.json 除く） | `cc52dedc…` | 一致 |
| tahoe-driverkit-donors | `2d8f0993…` | 一致 |
| tahoe-extensions-donors | `e0b2c6cf…` | 一致 |
| tahoe-native-donors | `b29646a7…` | 一致（下記 target-first 必須） |
| tahoe-recovery-donors | `7e0517e9…` | 一致 |
| tahoe-kmutil/kmutil | `8117f099…` | 一致 |
| tahoe-kc-builder/libKernelCollectionBuilder.dylib | `a8653d9b…` | 一致 |
| tahoe-os-cache/os-cache/dyld_shared_cache_x86_64h | `70f759a5…` | 一致 |
| kdk-donors-25G342（AMFI/Sandbox/EndpointSecurity/IOSurface） | `75cf092e…`/`1ba0231c…`/`30265121…`/`7abec149…` | 記録値と一致 |
| tahoe-basesystem/BaseSystem-x86_64.dmg | donor-inputs 出力（chunklist 検証 OK） | — |
| shims / shims-pinned | 下記 | 不一致（re-pin） |

手順の要点:

- KDK は dmg 内 pkg を `pkgutil --expand-full` で sudo なし展開し
  `kernel-fixes kdk-donors --build 25G342`。
- donors は `pipeline/unpack/donor-inputs`（installer + KDK）→
  `src/host-tools/tahoe-donors/make <role>` 直接実行で足りた（full unpack 不要）。
  ただし native は **target-first 必須**: `--target-system <GG filesystem mount>
  --target-cache-images <cache-images list>` なしだと 8 root 余分に入り
  hash が変わる（実測 `bd4be029…`）。target-first では「8 roots from the
  target, 43 from the donor」で pin 一致。
- kc-builder は `pipeline/unpack/kc-builder` に os-cache の row を
  ローカル inputs で渡して生成、pin 一致。
- userspace は `userspace-payload --board j293ap --ipsw-tool <3.1.737 tar>`
  （ipsw tool は GitHub release から取得し pin `a871dfbd…` と一致確認）。
  kernel は filesystem.dmg 内 `System/Library/Kernels/kernel`。

## KC リンク実測（sudo 停止点）

kc-hook Intel 分岐そのまま（tahoe kmutil + `kmutil_builder.py` で
kcbuilder.dylib 差し替え + ad-hoc 署名）で、GG kernel + Tahoe Extensions
（donors 資源ツリーへ KDK Extensions を overlay）ツリーに対し
`kmutil create -n boot -a x86_64 --allow-missing-kdk -R SYS -k kernel
-V release -B /.darwin27-kc-build/BootKernelExtensions.kc` を実行:

- rc=0 だが members は `com.apple.kernel` のみ（kernel-only、18,055,168 bytes、
  sha256 `b3cb72d1…`）。`-r` repository 指定・`-b`/`-p` 明示でも同じ。
  guest 自身の kmutil でも同じ。
- 原因は所有権: `print-diagnostics` が全ファイルに
  `Invalid ownership (501:20) should be (0:0)`。
  APFS イメージの `diskutil enableOwnership` も root 必須で不可。
- したがって次段はユーザの sudo 入力でツリーを root 所有化して再リンク。
  その Boot KC で complete-profile → IntelCommpage → build-repairs が続く。
  third_party（Lilu/MacKernelSDK/xnu の pin commit sparse）は guest
  `~/gg-exp/third-party/` に配置済みで、`--lilu/--sdk/--donor-source`
  明示で使える。

## shim 群（Xcode 26.5、clang 2100.1.1.101 / SDK 26.5）

`src/build <target> --check` で needs 無し 16 target
（corespotlight, corewifi, display-state, hd4000-planes, helloblur,
io80211, metalold-selectors, slice-guard, wifip2p, windowserver-filter,
bootguard, brightkeys, btpower, install-assistant, language-list,
wifijoin, ssdinstall の出力 18 ファイル）は全てビルド成功、全て pin と不一致。

- 差の主因は macOS 26 codesign の約 18KB 署名予約
  （`adhoc_signature.pin_bytes` で除去するとサイズはほぼ pin と一致、
  署名検証も通る）。残差は clang/SDK 版差で hash は一致しない。
- `artifacts/shims/`（素）と `artifacts/shims-pinned/`（予約除去後）を回収。
  kit へ入れる場合は自前 hash で re-pin する前提。

## 事故記録

- 作業中 17:42 頃 QEMU が異常終了（`QEMU ended without shutting it down`）。
  再起動して継続、guest ディスク・生成物に破損なし（donor-inputs と
  IPSW 転送はやり直し）。原因未特定。
- Arch 空き容量が逼迫（回収後 96G）。userspace の重複コピーは削除済み。

## 未検証

- sudo 後の KC リンク（members、System KC、prelinked 配置）と
  IntelCommpage / kernel repairs 生成。
- hao-runtime payload はその後生成済み（O_CLOFORK=0x08000000 確定 +
  SDK 26.5 互換 patch。docs/hao-runtime-payload.md）。実イメージでの
  ブート・変換実行は未検証。
- 生成物一式での kit 組立・Recovery 組立・ブート。

## sudo 後の生成（2026-12-09 続き）

guest 管理者 sudo（stdin 経由のみ、値は記録しない）で kc-sys ツリーを
root 所有化し、kc-hook Intel 分岐そのままに kmutil リンクした。

- BootKernelExtensions.kc: 67,043,328 bytes、members 203
  （kernel-only 18MB から解消）、sha256 `f2056434…`
- BootKernelExtensions.kc.elides: 7,245 bytes、sha256 `0269cc4c…`
- SystemKernelExtensions.kc: 369,180,672 bytes、sha256 `78cbe2ee…`
- prelinked.json 生成済み（kernel sha256 `3c931751…` と対応）。
  Arch `artifacts/prelinked/` へ回収。
- complete-profile（26B131、Boot KC + Rosetta dyld cache + KDK donors）
  rc=0。IntelCommpage.kext ビルド・署名済み（commpage_abi.hpp 含む）。
  third-party sparse コピーに source.json（pin commit）が必要だった。
- build-repairs rc=0: Kernel Patch 4 件 + IntelCommpage.kext の
  EFI/OC ツリー。repair-binding profile も生成済み。
- hao-runtime payload は別分担で生成済み（f1241d8）。
- kit 再組立: 不足は hao-kit（golden-run --stage-kit）のみ見込み。
- BaseSystem 入りインストーラ像（2.68GB）を pack し QEMU 起動:
  OpenCore picker に GGRECOVERY (dmg) エントリ表示を確認。
  Recovery 本体到達・実インストール・初回ブートは未検証
  （picker 選択の自動化が未完、ShowPicker=False でも picker 表示）。
