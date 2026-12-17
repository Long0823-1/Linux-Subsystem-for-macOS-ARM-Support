# arm64-onlyアプリ identity bridge / guest toolchain（Phase 1、ARM-Support側）

設計正本は LSM 側 `arm64-entitlement-identity-design-20261217.md`、
実測は Phase 0 レポート。本書は本リポジトリ担当分（Security.framework
requirement bridge の一般化、guest toolchain kit 同梱、fresh install
配線、TCC/Gatekeeper の kit 側前提）の実装契約。

## 実測前提（Phase 0 + 実機検証）

- stub だけで成立: sandbox、App Group、Keychain、entitlement 全般
  （AMFI 緩和下）。identity bridge 必須: TCC（csreq/DR）、
  Gatekeeper/quarantine、code requirement 評価（anchor/team OU）、
  system extension activation 見込み。
- **CodeResources 更新は後付け再署名不可**。arm slice の cdhash が
  変わると hao が拒否する。embed 順序は
  **nested embed → CodeResources 更新 → main embed**
  （main stub の slot -3 に最終 CodeResources hash が束縛される）。
  preparer 側の責務だが、toolchain/registry はこの順序を前提にする。
- fat の designated requirement は stub cdhash **OR** arm cdhash。
  OBS embedded は DR 抽出失敗・`spctl` 拒否・bundle verify
  （arch 未指定）失敗。arch 指定 verify は通過。つまり
  Gatekeeper は通らず、quarantine 付きは translocation で止まる。
- guest: `python3`/`clang`/`ld` は CLT shim（実体なし）。
  `codesign`/`csreq`/`sqlite3` は実在。x86_64 shared cache は
  `/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld/`。
  `/usr/lib/hao` に libhao 系はあるが `hao-stub`/`front/stub.o` は無い。
  → toolchain 同梱が必須（下記）。

## 1. Security.framework requirement bridge 一般化

`patches/hao-runtime-app-identities.patch`（hao-runtime upstream へ
直接改変せず patch 形式で保持）:

- `src/idlist.c` に第3の identity list
  `/Library/Application Support/LSM/hao-app-identities` を追加。
  既存 `hao_codeid_decide` は不変: `errSecCSReqFailed` のときだけ、
  running code は kernel cdhash = file cdhash を確認し、stub cdhash
  で registry を引き、reference arm slice の cdhash を再確認して
  caller の requirement を元署名に対して評価する。これで
  `anchor trusted` / Team OU / identifier を含む designated
  requirement が成立し、TCC の csreq 照合が既存 grant に当たる。
- registry 行は tab 区切り11列（preparer と共通形式）:
  `stub_cdhash, arm_cdhash, arch, executable_path, bundle_id,
  signing_identifier, team_id|-, entitlements_sha256|-,
  profile_sha256|-, hao_runtime_commit|-, generation`。
  reader は path（`/Applications` または
  `/Users/<user>/Applications` 配下の `.app` 内）、各 field の
  charset、chain・重複を検証し、不正行は読まない。
- 優先順位は image > installed > app。app 行が Apple 行を
  shadow することはない。registry と親 directory は root 所有・
  group/other 書込不可・symlink 不可・ACL 無し（既存規則と同一）。
- `src/trust.c` も同じ list を読むため、登録済み stub は guarded
  tier（`HAO_*` switch 無効）で走る。
- payload 再生成時は libhao と Security.framework codeid carrier
  （`libhao_codeid.a`）の両方を patch 適用後ソースで作り直す。
  kit gate は hao-kit 内全 `libhao.dylib` と toolchain の
  `libhao.dylib`/`libhao_codeid.a` に registry reader の marker
  （`/Library/Application Support/LSM` + `hao-app-identities`）が
  あることを要求し、無い kit は complete にならない。

## 2. guest toolchain kit 同梱

`scripts/arm64-app-identity/build-guest-toolchain.py` が組み立てる:

- `hao-embed` + module 5点（hao_codesig/hao_fat/hao_macho/hao_root/
  stub_identity_gate）
- `build/hao-stub`, `build/front/stub.o`, `build/libhao.dylib`,
  `build/libhao_identity.dylib`, `build/libhao_codeid.a`
- `bin/ld64.lld` + `bin/lld`（同一 multi-call binary の両名）、
  `bin/clang`（driver shim、未 patch hao-embed 経路用）
- `build/libSystem.tbd` / `sdk/libSystem.tbd`
  （stub.o の undefined symbol から生成。SDK 不要）
- `python.tar.gz`（kit の pinned `python_x86_64` input。
  guest の python3 は CLT shim のため同梱必須）
- `registry.py`、`toolchain.json`
  （hao-runtime commit + 全 file sha256）

linker 経路は2つとも用意する: patch 済み hao-embed の
`--ld64-lld`（`HAO_LD64_LLD`）直接起動が本命、未 patch 向けに
`bin/clang` shim が clang argv を ld64.lld argv へ翻訳する。
ld64.lld 取得は `fetch-ld64-lld.py`（LLVM macOS X64 release
tarball を operator が URL+sha256 で pin して `bin/lld` のみ抽出。
hash 不一致は拒否）または LLVM ローカルビルド。

鮮度 gate: toolchain の `hao_runtime_commit` は checkout HEAD と
一致必須、kit の `hao_runtime_commit` とも一致必須
（`build-installer-kit.py --arm64-toolchain` が検証）。
既存の upstream HEAD 比較（goldengate-kit-check /
check-hao-runtime.sh）は不変で、古い toolchain は kit を
complete にしない。

## 3. fresh install 配線

- `build-installer-kit.py --arm64-toolchain DIR`: toolchain を
  `arm64-toolchain/` へ stage し、manifest hash・必須 file・
  narrowret・registry reader・commit 一致を gate する。
  未指定 kit は incomplete（黙って ready にしない）。
  `scripts/install-guest-toolchain.sh` も kit へ同梱。
- `recovery-install.sh`: erase 前に toolchain 実在を確認し、
  post-assembly fixup で Data volume へ
  `install-guest-toolchain.sh` を実行する。
  `/usr/libexec/hao` が無い System（Tahoe）では完全 no-op。
  既存 registry は上書きしない。
- offline setup / repair / guest-agent install 側は同じ
  `install-guest-toolchain.sh --toolchain … --data-volume …
  --system-volume …` を呼ぶ契約（LSM 側配線）。
  preparer 本体・watcher・LaunchDaemon/Agent 定義は LSM 側担当で、
  toolchain 配置先は preparer の既定
  `/usr/local/lib/lsm/hao-embed`（Data volume の
  `usr/local/lib/lsm/hao-embed`、LSM/arm64-toolchain から symlink）と registry
  `/Library/Application Support/LSM/hao-app-identities` に合わせる。

## 4. TCC / Gatekeeper の kit 側前提

- TCC: 本命は requirement bridge で既存 grant の csreq を当てる。
  効かない service は既存 `lsm-tcc-grant.sh` 経路
  （csreq 付き行の作成/更新、sqlite3 実在）を流用して
  **既存 grant の移行のみ**行う。新規 grant の自動付与はしない。
  policy は `arm64-identity-policy.json` として Data へ設置。
- Gatekeeper: embedded stub は ad-hoc で `spctl` 拒否が実測済み。
  quarantine は黙って消さない。preparer は user 承認 record
  （実行 file bytes + quarantine 値に束縛）がある場合のみ
  処理し、承認なしは hold する。
- registry 配置・権限は installer が root 所有 0644 /
  directory 0755 で作る（reader の前提）。

## 実機検証（2026-12-18、fresh GoldenGate-Bridge 単一 run）

- carrier artifact（carrier.o + libhao_codeid.a B）を Tahoe guest で
  再生成し、installer kit へ in-place 反映（libhao x4 + carrier +
  hash 連鎖 + kit.json）。kit gate は carrier 欠落/stale も検出する。
- guest 直接証拠: `/usr/lib/hao/libhao.dylib` sha256
  `3c855f7c…`、Preboot cryptex dyld cache に
  `hao-codeid-carrier` / `hao-app-identities` marker。
- OBS auto-embed 後、`SecStaticCodeCheckValidity` で
  `anchor trusted`、identifier + anchor apple generic +
  `certificate leaf[subject.OU]`、元の designated requirement
  全文が status 0。誤 identifier / 誤 OU は -67050 で拒否。
- TCC 既存 grant（orig DR csreq seed）は embed 時に fat DR へ
  移行された。orig csreq へ戻した状態での tccd preflight 当否は
  未測定（probe 不在）。
- `spctl` は embedded を依然拒否（invalid or unsupported format
  for signature）。Gatekeeper/syspolicyd は requirement bridge の
  対象外で、quarantine は承認 record 経路のまま
  （hold → approve → embed → quarantine 消去を実機確認）。
- 既存 VM への in-place 適用は不可（carrier は OS cryptex cache、
  libhao は System snapshot に封入）。適用には kit 反映後の
  再インストール/Recovery 再組立が必要。

## 未検証 / ブロッカー

- TCC orig csreq 状態での preflight/prompt、system extension
  activation、appex/login item 実起動は未検証。
- ld64.lld 実 binary の pin（LLVM release 版 + sha256）と
  guest 内実 link は未実施。合成 Mach-O での ld64.lld 直接 link
  と clang shim 翻訳は検証済み。
- preparer/watcher 本体は LSM 側（本リポジトリ外）。
