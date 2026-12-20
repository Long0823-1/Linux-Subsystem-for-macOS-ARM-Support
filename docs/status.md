# 状態 (2026-12-09)

## 結論

Golden Gate 本体の起動はまだできていない。ブロッカーは hao-patcher の
リリースキット未公開であり、こちら側の VM 組み立て・フロント流用の器は用意できた。

## 検証済み

- Golden Gate = macOS 27、Apple Silicon 専用 (最新 27.2.1 / 26B131)。
- hao-patcher 方式の把握: Golden Gate System/Data + Darwin 27 x86_64 カーネル +
  Tahoe 由来 Intel kext/ブート + OCLP + hao-runtime (ARM 専用プログラム変換)。
  `generic` プロファイルは iMac20,1 / OVMF + OpenCore / QEMU 向け。
- Arch 実機 (x86_64, KVM) で分離ディレクトリ `~/golden-gate-x86-exp/vm` に
  x86_64 VM の器を組み立て:
  - reims-ctl create (空 80G qcow2) → OpenCore 1.0.8 イメージ + OVMF_CODE/VARS 生成
  - OpenCore の提示モデルは iMac20,1 (hao generic と同モデル)
  - 8 vCPU / 16G / q35 / KVM / reims-vgpu / NVMe ディスク
  - headless 起動で QEMU 実行、reims-vgpu デバイス初期化、
    OVMF (BdsDxe) が OpenCore の NVMe ブートエントリをロードするところまで確認。
    空ディスクのため OS 起動はなし (想定通り)。停止・電源断も確認。
  - 起動には LSM ランタイムの QEMU と共有ライブラリが必要だった:
    `REIMS_CTL_QEMU=~/LSM/LSM-Runtime/runtime/reims-ctl/qemu/current/bin/qemu-system-x86_64`
    `LD_LIBRARY_PATH=~/LSM/LSM-Runtime/deps/usr/lib`
- 既存 LSM 本体・Tahoe VM は無変更。ARM64 guest 方式はユーザ訂正により中止
  (IPSW 部分ダウンロードのみ残置、VM 未作成)。

## できていないこと・理由

- **Golden Gate イメージの組み立て**: hao-patcher リリース
  (lythka/hao-assets) が未公開で `hao create-installer` が使えない。
  ソース構築は Apple Silicon Mac + arm64 builder VM が前提で、手元に無い。
- **QEMU へのインストール〜初回ブート**: hao 側でも generic プロファイルの
  QEMU インストールは未証明。リリース公開後に本リポジトリで検証する。
- **フロント統合**: LSM submodule 取り込みと差分計画 (`patches/README.md`) まで。
  provisioner への Golden Gate プロファイル追加は実イメージ検証後。
- reims-vgpu ドライバが Darwin 27 でロードできるか、guest agent が
  Golden Gate 上で動くかは未検証。

## 次の手順 (リリース公開後)

1. macOS 13+ の Mac (Tahoe guest でも可否要検証) で
   `hao create-installer --profile generic` により USB インストーラ像を作る。
2. `scripts/assemble-vm.sh --installer <像>` で VM に差し込み起動、
   Recovery Terminal で `/Volumes/HAO/install`。
3. 初回ブート、Setup Assistant、ARM 専用プログラムの変換実行を確認。
4. LSM フロント (Manager/Window・Desktop) へ接続し、guest agent 動作を確認。

## 自前インストーラ経路 (2026-12-09 追記)

hao リリース待ちと並行し、[self-installer.md](self-installer.md) の経路を実装した。
認証なし入力の取得・sha256 検証 (`scripts/fetch-inputs.py`)、kit 組立
(`scripts/build-installer-kit.py`、不足は明示して rc=1)、Recovery 側入口
(`scripts/recovery-install.sh`、dry-run 既定) が動作する。Arch 側実験領域は
`~/gg-self-installer-exp` (空き 316G 確認済み)。自前生成物 (prelinked KC、
IntelCommpage、hao-runtime payload 等) と Recovery 内 materialize 配線が残る。

## 2026-12-10 更新

- 自前インストーラで実インストール完走 (assembly rc=0, macOS 27.2.1)。
- 初回ブート: Darwin 27.2.0 kernel、root mount、launchd cryptex graft、
  reims-vgpu Metal pipeline生成まで確認。デスクトップ未到達
  (graft後全vCPU飽和・無言)。
- AOTキャッシュ958件生成済み (guest ~/gg-exp/aot-26B131)。
- 詳細は docs/self-installer.md。

## 2026-12-10 AOT注入とboot14

- AOT探索順は `/usr/lib/hao/aot` → `/private/var/db/hao`。PID 1 は
  Data未マウント時点でexecされ、sandbox下デーモンもData側を読めないため
  注入先はSystem一択 (hao-runtimeコードで確認)。
- RecoveryからSystemボリューム本体をRWマウントし `usr/lib/hao/aot` へ
  958件コピー (root:wheel 0755/0644)、`bless --create-snapshot` 成功。
  旧スナップショット残置でロールバック可能。再インストール不要だった。
- boot14 (reims-vgpu、hao_verbose/hao_aot_use/hao_diag_time有効):
  serialは dyld cache mapped [launchd] まで進行 (46,996 bytes)。
  その後10分以上 serial増分・ディスク書込みなし、全vCPU飽和。
  QEMU monitorサンプリングでは全vCPU CPL=0、複数が同一カーネルRIPで
  反復。デスクトップ未到達のまま切り分け継続中。
- Dataボリュームへの書込みは組立以降なし (diagnostics/DiagnosticReports空)。

## 2026-12-10 初回ブート突破 (Language Chooser到達)

- 停滞点はhao起動前、dyld ignition完了直後のカーネル内spinだった。
  AOT注入・1vCPU・IvyBridge+std VGA・reims kext無効化・診断boot-args除去・
  AMFI dyldポリシーパッチ無効化では解消しなかった。
- boot19で HaoExec / AppleIntelCPUPowerManagement / 同Client を無効化した
  ところ突破: `hao: PID 1 running translated`、デーモン起動、
  Language Chooser表示を確認 (std VGA)。犯人は無効化群のいずれかで、
  個別切り分けは未実施。HaoExec無効時はarm64-onlyプログラムのexec経路が
  使えないため、恒久構成にはできない。
- 組立内容自体は完全だった (OS cryptex内x86_64 dyld cache 9ファイル
  期待サイズ一致、Rosetta alias、dyld ignition fix適用済み)。
- Setup Assistant完走 (アカウント作成、Apple IDスキップ等)、最終処理で
  灰画面停滞のためVM終了。再ブート (boot20) でログイン画面到達、
  ログインしてデスクトップ表示を確認。初回ブート完了。
- 残課題: 犯人kext切り分け (HaoExec/AICPM系)、reims-vgpu表示、
  arm64-onlyソフト実行、AOT消費確認、恒久config反映。
- デスクトップでTerminal確認: macOS 27.2.1 / 26B131、Darwin 27.2.0
  x86_64、AOTキャッシュ958件がSystem内に存在。arm64単体バイナリの
  直接実行は未検証 (dittoはOperation not permitted、lipoはCLT無し)。
- 犯人切り分け完了: HaoExec再有効化では正常ブート、
  AppleIntelCPUPowerManagement+Client再有効化で停滞再現。
  恒久構成はAICPM系無効、HaoExec有効とする。
- reims系kext再有効化+reims-vgpuデバイスでログイン・デスクトップ到達。
  system_profilerで RX 570 / Metal 3 / 1920x1080 表示を確認。
  Darwin 27上でのreims-vgpu表示が成立した。
- ARM単体ソフト実行確認: arm64専用jqバイナリを実行し正常終了。
  ネットワークも正常。
- AMFI dyldポリシーパッチ再有効化でも正常ブート。
  上流generic構成からの恒久差分はAICPM系無効のみ。
- DummyPowerManagement=trueでも正常ブート。pack fixupへ追加。
- AOTキャッシュ消費確認: hao_verboseブートでlaunchd用cache
  loaded (24753 blocks)。verbose診断ブート自体は早期停滞したため
  診断argsは除去し通常構成へ復帰。
- target ESPは組立レシピ生成のためpack fixupは伝播しない。
  recovery-install.sh組立後fixup (AICPM無効+DPM) を追加。
- ArchデスクトップWindow表示 (gtk) でログイン・デスクトップ到達。
  8/12GiB+他VM同時実行ではdyld mapped地点で停滞、16GiB単独で正常。
- lsm-guest-agent 0.3.30をGG guestへ導入、TCP接続確認。
  画面収録/アクセシビリティ権限は未許可。
- guest agent権限 (画面収録/アクセシビリティ) 付与、window一覧受信確認。
- LSM VM「GoldenGate」として登録、lsm runtime startで
  Window表示・デスクトップ到達。guest agent導入済み。
- verbose boot-args除去、通常表示ブート確認。

## 2026-12-10 グラフィック正常化 (アイコンキャッシュ生成)

- icon store/index形式を実測で確定: index v11・4000 bucket・record 172B、
  `.isdata` unitは48B header + RGBA premultiplied raw。
  詳細は `scripts/icon-cache/README.md`。
- 自プロセス内 `ISGenerationRequest.generateImage` でbundleアイコンを
  描画し、GG形式unit/recordを生成するgeneratorを実装
  (`scripts/icon-cache/`)。Tahoeは参照のみで変更していない。
- 68 app (System/Applications、Utilities、Safari、Finder、Dock) で
  unit 884件・record 1904件、さらにdescriptor variant record 59024件を
  生成し、共有storeとggユーザindexへ注入。Calculator実アイコン
  (1024px) とDockアイコン実表示をWindowスクショで確認。
- PerUserSeedへ icon index / font registry (user font folder中立化済み) /
  wallpaper export を配置。新規アカウントggtest2でseed chainが
  wallpaper・icon・font全て配置成功を確認 (peruser-seed.log)。
- 未解決: Finder Utilitiesアイコンは依然placeholder、壁紙は黒
  (ロック画面壁紙は正常)、About This Mac画像未再確認、
  shader/user-template payload未配置、Safari symlink経由アイコン未確認。
  iconservicesagentのpeer拒否自体は未修正で、キャッシュ注入で回避している。

## 2026-12-10 グラフィック正常化 (iconservicesagent peer拒否の真因)

- 真因確定: native x86_64 IconServicesの `_ISProcessIsRoot` はBOOLをALに
  だけ返し、EAX上位はゴミ (uid501で実測0x5000、GG/Tahoe共通)。
  arm64側callerは `cbz w0` でゼロ拡張BOOLを前提にする。
  hao-runtimeのnarrowret表 (`src/narrowret_gen.inc`、SDK importから生成) に
  private framework関数の `_ISProcessIsRoot` が無いため、bridgeがEAX全体を
  guest w0へ渡し、user agentが自分をrootと誤認してuid>500のpeerを全拒否
  していた。Finder/Dock/System Settingsの4097・placeholder・Finder高CPUは
  全てこれが原因。seed/cache不足ではない。
- 恒久修正はhao-runtime側: narrowretへ `_ISProcessIsRoot` と
  `_ISShouldSkipCacheForIcon` をkind 'B'で追加しpayload再生成。
- 組立時workaround: `scripts/icon-cache/patch-iconservicesagent.py` で
  両ARM sliceの `cbz w0` を `tbz w0,#0` へ変更 (2byte)。再署名とhao stubの
  carried ARM cdhash更新 (hao-embed) が必須。
- 実機検証 (GG、patched copyをlaunchd overrideでuser agentとして起動):
  Peer rejected 0件、Finder CPU 195%→0%、Dockアイコン実表示
  (Safari含む) をWindowスクショ確認。再起動後はsystem agentに戻り再発
  するため、恒久化は組立時patchかhao payload再生成が必須。
  user LaunchAgents plistではsystem jobを上書きできないことも確認。
- 壁紙: Store/Index.plistのEncodedOptionValues空dataを"$null"文字列へ
  修正しWallpaperAgent再起動しても黒のまま。presentation mode locked滞留 /
  SkyLight共有レイヤ提示経路が残課題。About画像・Finder Utilities実表示は
  Window前面化できず未再確認 (agent正常化で経路自体は開通)。

## 2026-12-11 グラフィック正常化 (恒久化検証)

- narrowret patchを作成 (`patches/hao-runtime-narrowret-iconservices.patch`:
  `_ISProcessIsRoot` / `_ISShouldSkipCacheForIcon` をkind 'B'で追加)。
  Tahoe guest作業領域のtree (d25585f + SDK26互換) に適用しmake成功、
  新libhao.dylib sha256 `e034c404…` (両シンボル文字列入り、codesign検証済み)。
  hao / hao-stubのhashは従来と一致。
- RecoveryでSystemボリュームをRWマウントし新libhaoを配置、bless
  --create-snapshot。再起動後も新libhaoが読まれることを確認したが、
  Finder Utilitiesはplaceholder・Finder高CPUが再発した。つまりこの
  経路ではnarrowret表追加だけでは効かない (agent AOTキャッシュ焼き込み、
  またはarm64内呼び出しでbridge名引きを経由しない可能性)。payload再生成は
  未実施のため、kit側にゲートを追加: `build-installer-kit.py` が
  hao_runtime payloadのlibhaoに両シンボルが無いkitをcompleteにしない
  (合成kitでmissing検出/充足時0件を確認)。patch scriptもkit scriptsへ同梱。
- 恒久化の実証はagent patchのSystem配置: patched iconservicesagent
  (cbz->tbz、再署名+hao-embed済みcopy) をRecovery RWマウントで
  `/System/Library/CoreServices/iconservicesagent` へ配置しbless
  --create-snapshot。再起動後、override無しでsystem agentが起動し、
  Finder Utilities全アイコン・Dock・System Settingsサイドバー実表示、
  Finder CPU低下をWindowスクショ確認
  (gg-final-agent-patched-20261211.png)。About This MacのiMac画像も
  実表示確認 (gg-about-final2-20261211.png)。再起動1回目は黒画面で
  SSH無応答のためQMP quit+再起動で復旧 (既知の黒画面停滞)。
- 壁紙黒は未解決。静止画 (madesktop / PNG) 設定、WallpaperAgent/Dock
  再起動でも黒のまま (画素実測 (0,0,0))。設定値はSystem Eventsで
  読み戻せる。presentation locked / SkyLight共有レイヤ提示経路が残課題。
- shader/user-template: shader-cachesはreimsでは不要 (ドライバ固有
  キャッシュ、docs/gpu-reims-vgpu.md)。PerUserSeed/metalは空でseedは
  0 treesだが描画は成立。user-templateはSystem/Library/User Template
  実在。どちらも追加配置不要と判断。
- Arch空き33GB。Tahoe VM・ディスク無変更 (guest作業領域のみ使用)。

## 2026-12-11 iconservicesagent patch の組立時自動組み込み

- `scripts/recovery-install.sh` の post-assembly fixup に、ESP fixup
  (AICPM 無効 + DummyPowerManagement) の後段として iconservicesagent
  fixup を追加。対象ディスクの APFS container から Roles=System の
  ボリュームを特定し `mount -o nobrowse -t apfs` で RW マウント、
  `/System/Library/CoreServices/iconservicesagent` をコピーへ
  patch (両 ARM slice cbz->tbz)・codesign 再署名・hao stub の
  carried ARM cdhash 更新と LC_UUID 再計算・再署名して同一 inode へ
  書き戻し、bless --create-snapshot (Intel Recovery は --bootefi 必須
  のため OCLP 形 `--folder .../CoreServices --bootefi
  --create-snapshot`) まで自動化した。
- hao-embed 本体は kit に無い (stub build dir + ld が要る) ため、
  cdhash 更新は hao-patcher の golden-gate-control-center-guards
  (cc_guards.py) と同じ stub rebind 方式を
  `scripts/icon-cache/fixup-iconservicesagent.py` に実装した
  (stdlib + Recovery の /usr/bin/codesign のみ)。stub が ARM slice を
  ちょうど1つ名指しし LC_UUID が hao-embed の規則に従うこと、各 ARM
  slice の patch site がちょうど1つであることを満たさなければ
  何も書かずに拒否する。再実行時は already patched を検出して無変更。
- 失敗時は明示停止: fixup script / codesign / bless / diskutil /
  mount の不足は対象ディスク消去前に検出して rc=3。組立後の失敗は
  ESP fixup を保持したまま rc=1 で止め、新 snapshot は bless しない。
- kit ゲート追加: `build-installer-kit.py` が
  fixup-iconservicesagent.py を kit scripts へ同梱し、hao-kit の
  embed manifest が iconservicesagent を列挙しない kit を
  complete にしない。
- 検証済み (合成/静的のみ): `sh -n`、python 構文、合成 Mach-O
  (arm64+arm64e+hao stub) + mock codesign で patch/再署名/rebind/
  冪等/拒否、mock diskutil/mount/bless で recovery --execute 全経路
  (ESP fixup 保持、bless 失敗時停止、fixup 不足時消去前停止)、
  kit ゲート。`python3 -m unittest discover -s
  scripts/self-installer/tests` 18 件中 16 合格・2 skip (mtools 無し)。
  従来 ESP fixup が合成テストを落としていた点 (diskutil 不在、
  plistlib の seek 不可) もこの経路で修正した。
- 未検証: 実 VM 再組立での実走 (Tahoe Recovery の実 codesign 署名、
  実 System ボリュームの RW マウントと bless、初回ブートでの
  アイコン実表示)。手作業での Recovery 配置 + bless snapshot は
  上記の通り実証済みだが、自動経路そのものは次回組立で確認する。
  hao payload 再生成 (narrowret) は未実施のまま。

## 2026-12-11 壁紙黒の切り分け (未解決)

- Dockの `Bypassing wallpaper window creation in the Dock` は無条件経路
  (Dock初期化から無条件に呼ばれる関数がlogを出す) で、macOS 27では
  Dockが壁紙窓を作らずWallpaperAgent/WindowServer共有レイヤが提示する
  設計。bypass自体は異常ではない。
- 表示系は正常: Reims Display 1920x1080、Main/Online/Builtin、
  NSScreen/CGMainDisplayID一致、CGDisplayCreateUUIDFromDisplayIDは
  native x86_64で成功し現行display UUIDを返す。Storeに現行UUIDの
  perDisplaySpaceエントリも作られる (NSWorkspace setDesktopImageURL
  成功、読み戻しもMac Blue.heic)。
- 失敗点はWallpaperAgentのexport: 起動直後は
  `Unable to compute wallpaper to export due to missing main display`、
  coordinatorは `No rebuild needed - state is unchanged`。
  display modeを1680x944→1920x1080へ切り替えると
  `displayDescriptorsChanged` が発火しmain displayは解決するが、
  次に `missing resolved first space on main display` で止まる。
  再起動するとmissing main displayへ戻る。
- com.apple.spacesのCurrent Space uuidは空文字、ManagedSpaceID=1。
  StoreのSpacesキーも空文字で一致している。firstSpaces解決
  (DisplaySpacesInfo.firstSpaces / SpaceName) が空のままになる経路が
  残課題。hao narrowret系BOOL問題がこの経路にもあるかは未確定。
- 旧display UUIDエントリ (EncodedOptionValues空dataでdecode errorを
  出していた) はStoreから除去済み (backup:
  guest ~/Index.plist.bak-20261211-wallpaper)。decode errorは消えたが
  壁紙黒は解消しない。静止画設定、WallpaperAgent/Dock再起動、
  display mode往復でも黒のまま (Windowスクショ
  gg-wallpaper-after-store-clean-20261211.png、Dock/Finderアイコンは
  実表示)。
- SystemSafeBoot=1 (CGSession/IOConsoleUsers) は異常値だが
  kern.safeboot=0、loginwindow safeBoot=0、メニューバーにSafe Boot
  表示なし。因果は未確定。
- 次手: DisplaySpacesInfo/firstSpacesの供給元 (Dock XPC
  displaySpacesInfoUpdate) とSpaceName(rawValue:) の空文字扱いを
  翻訳実行下で実測するか、export controllerのfallback patchを
  iconservicesagent方式で組立時fixupへ入れるか判断する。

## 2026-12-11 黒画面ブート停滞の再発条件と復旧手順

- 停滞は変更後の初回再起動で2回発生し、次回ブートで正常化した
  (pmset/画面ロック抑止後、patched iconservicesagent System配置+
  bless後)。通常再起動が成功した例も複数あり、再発率・真因は未確定。
- 停滞ブートの署名: serialはHANDOFF TO XNUまで到達、qemu.logが
  約26KBで停滞、`GuestBundle { found: 3, gate: 8 }` のみで
  doorbell bind/IOSurface行が無い。正常ブートは
  `found: 1, gate: 3` → doorbell bind → IOSurface行継続、SSH応答、
  自動ログインでデスクトップ到達。
- 復旧: SSH無応答+黒画面+qemu.log停滞を確認したら、QMP quit
  (qmp.sock) して再起動、またはlsm stop/start。どちらも復旧実績あり、
  ディスク破損報告なし。quit前にqemu.log/serial.logを退避すること
  (5世代ローテーションで消える)。
- Arch空き29GB (97%使用)。GG disk backup約43GB
  (disk.qcow2.bak-20261210-graphics) の削除/移動はユーザ判断待ち。

## 2026-12-11 壁紙黒の続報 (firstSpaces供給元実測、未解決)

- Store Index.plist削除+再起動でも解消しない。再構築Storeは
  aerials既定、display mode往復+Mac Blue設定で
  `missing resolved first space on main display` 再現、壁紙画素(0,0,0)。
  この再起動で黒画面停滞が再発し、log退避→QMP quit→
  `lsm runtime start GoldenGate` (LD_LIBRARY_PATHに
  ~/LSM/LSM-Runtime/deps/usr/lib必須) で復旧、自動ログイン確認。
- Space UUID注入 (C1707C6D-…、com.apple.spaces 4箇所) は再起動後
  WindowServerに採用される (CGSCopyManagedDisplaySpaces uuid一致、
  CGSSpaceCopyNameも同UUID) がexportは依然missing first space。
  com.apple.spaces削除後の再生成ではuuid空文字に戻る。フルスクリーン
  Spaceのuuidは正常生成される (type=4) ため、初期Spaceのuuid生成/
  seed側の問題と、export解決側の問題は別。
- Dock側供給元を特定: Wallpaper.Manager.makeFirstSpace(space:display:)
  の呼び出しはDockの `spaceBecameFirst:onDisplay:` のみで、先頭Space
  変化時に呼ばれる。冒頭で `spacesSpansDisplays` が真なら無条件return。
  handleDisplayReconfigでも同gateで `Delayed updating desktop picture
  after display reconfig` logが出ており、GGではspacesSpansDisplays=真。
  com.apple.spaces spans-displays=false明示+Dock再起動でも変化なし
  (検証後key削除し既定へ復旧)。単一displayでは真が設計通りか、
  CGSConnection経由のBOOL取得が翻訳実行で壊れているかは未確定。
  gateはtbnz w0,#0でbit0のみ見るため、narrowret型の上位garbageでは
  説明できない (AL自体が1)。
- makeFirstSpace失敗時のlog `Unable to update main display for
  wallpaper agent.` は2時間logに無し。呼ばれていないか成功している。
- SystemSafeBoot=1: Dock/WallpaperAgent binary内にSafeBoot文字列なし。
  直接gateではない。kern.safeboot=0との不一致自体はnarrowret系の
  症状の可能性が残るが、壁紙経路への因果は確認できず。
- フルスクリーンSpace作成→解除後もmode往復+壁紙設定でmissing再現。
  Mission ControlはF3/ctrl+upで開かず、新規user Space作成は未検証。
- 次手: (1) Wallpaper framework (dyld cache内) の
  SpaceName.kCGSWorkspaceFirstUserSpaceIdentifier値と
  DisplaySpacesInfo.firstSpaces構築をcache抽出で読む。
  (2) spacesSpansDisplaysの真偽を正常系 (単一display) と比較する。
  (3) 駄目ならWallpaperAgent export fallback patch
  (missing first space時にSystemDefault/allDisplays choiceでexport)
  をiconservicesagent方式 (両ARM slice patch+再署名+stub cdhash再束縛+
  bless) で試し、組立時fixupへ自動化する。
- Tahoe未変更。Arch空き29GB、GG disk backup未削除。

## 2026-12-11 壁紙黒の続報2 (Dock/WallpaperAgent patch実測、未解決)

- Tahoe比較: com.apple.spaces spans-displays key無し、単一display
  Main、Current Space/Spaces[0] uuid="" が正常。GGの注入UUIDは
  正常形ではない。Tahoe Storeは AllSpacesAndDisplays/SystemDefault
  linked・default provider・EncodedOptionValues="$null"。
  GGのStoreは EncodedOptionValues が空dataで書かれ、
  `Failed to decode option values … string is empty` が出る。
  "$null"へ直しても agent が空dataで書き戻す場合がある。
- Dock patch (scripts/wallpaper/fixup-dock.py): spaceBecameFirst
  gate (tbz->b) + spacesSpansDisplays objc stubを return NO 化。
  両ARM slice patch+再署名+stub cdhash再束縛し、launchd override
  (~/gg-wallpaper-fix/Dock.patched) で実機起動確認。handleDisplay
  Reconfig logは Delayed から Updating desktop picture に変わったが、
  export missing first space は残り、壁紙黒のまま。
- WallpaperAgent patch (scripts/wallpaper/fixup-wallpaperagent.py):
  export controllerの missing main display / missing resolved
  first space 両bail-out (b.ne) を無条件分岐化。裸コピーは
  POSIXSpawnType=App のため署名エラー -67030 でcrash loop。
  .app bundle内配置でoverride起動確認。export missing logは
  消え、既存exported wallpaper (aerials choice) を読むようになった。
- それでもデスクトップ壁紙は黒 (QMP screendump画素(0,0,0)、
  Dock layer20全画面窓は存在、alpha=1)。Store削除→default再生成、
  EncodedOptionValues "$null"化、Mac Blue/~/Pictures画像設定、
  display mode往復、enableDebugOverlayForPresentationMode削除、
  Dock/WallpaperAgent再起動のいずれでも黒のまま。
  `Failed transformation of image choice. No files include in the
  descriptor.` と coordinator `No rebuild needed - state is
  unchanged` / displaySpacesInfoUpdate が残る。Dockは
  `Bypassing wallpaper window creation in the Dock` (macOS 27では
  無条件) で、壁紙surface供給はWallpaperAgent側。
- 結論: export経路のmissingはpatchで解消したが、デスクトップ
  描画経路 (coordinator state / DisplaySpacesInfo.firstSpaces構築)
  が未解明。次手は dyld cache内Wallpaper frameworkの
  firstSpaces構築と coordinator rebuild条件を読むこと。
  patchは組立時fixup未組込み、System配置未実施 (overrideのみ、
  再起動でSystem版に戻る)。synthetic test 4件pass。
- Tahoe未変更 (参照・コピーのみ)。Arch空き29GB、backup未削除。

## 2026-12-11 壁紙黒の続報3 (coordinator rebuild + Files形式、未解決)

- coordinator `No rebuild needed - state is unchanged` の条件を特定:
  WallpaperAgent内のContentSettings等価関数 (arm64e 0x10012f984 /
  arm64 0x10011f6ac) の呼び出し元は8箇所すべてrebuild判定。
  初期stateと供給stateが等価 (display/space未解決) なためrebuildが
  一度も起きない。等価関数を常時falseへstub化するpatchを
  scripts/wallpaper/fixup-wallpaperagent.pyへ追加 (両ARM slice、
  pacibsp保持+mov w0,#0;ret)。synthetic test 5件pass。
- 実機overrideで確認: 従来のWallpaperAgent.patchedはexport
  missing main display側siteが未patchだった (gate残存2/patched 0)。
  原本から全site (export両site+rebuild) をpatchし直し、
  missing/rebuild/transformation logが消えた。ただし壁紙画素は
  (0,0,0)のまま。
- `Failed transformation of image choice` の原因を特定:
  ChoiceDescriptor.files ([URL]) が空。osascript set pictureでは
  Configuration (url.relative) のみ書かれFiles=[]のままになる。
  Filesの正しい形式は文字列でなく
  `[{relative: "file:///Users/gg/Pictures/mac-blue.heic"}]`。
  この形式で全choiceへ投入+EncodedOptionValues "$null"化すると
  agentに保持され、storeは perDisplaySpace のimage choiceとして
  初期化され、transformation logも消えた。それでも壁紙黒。
- 現在の残り: Dock layer20全画面窓 (alpha=1、memory 2432) は
  空surface、WallpaperAgentは窓を持たない。store/coordinator/
  exportのlogは正常化したが、描画surface供給
  (DisplaySpacesInfo.firstSpaces / client assertion / extension
  rendering) が未解明。ctrl+rightのCGEventPostではSpace切替せず
  (Current Space ManagedSpaceID=4のまま)、spaceBecameFirst経路は
  未発火の可能性が残る。
- patchはlaunchd overrideのみ。System配置・組立時fixup自動化・
  再起動後維持は未実施 (壁紙実表示が確認できるまで保留)。
- Tahoe未変更 (codesign実行と参照のみ)。Arch空き29GB、
  GG disk backup未削除。

## 2026-12-11 壁紙黒の続報4 (client assertion入口で停止、未解決)

- surface供給の停止点はclient assertionの入口と特定。
  WallpaperAgentのtakeAssertion実装 (arm64e 0x1001ae174) は
  ログ前に早期returnが無く、`Take Assertion`ログが無い=
  ハンドラ自体に入っていない (WA側の拒否ではない)。
  firstSpacesはWA自身がCGManagedDisplayCopySpacesから構築可能で
  欠けていない。assertionが無いとWallpaperSpaceが立たず
  extension CreationRequest (呼び出し1箇所 0x1000cbe50) に
  到達しない。image extensionが起動しないのはこのため。
- Dock側: Wallpaper.framework importはManager.initと
  makeFirstSpace(space:display:)のみ。呼び出しは
  spaceBecameFirst:onDisplay:本体 (0x1000e3f94) 内の1箇所
  (0x1000e419c) のみで、起動・初期化時には呼ばれない
  (first space変更時のみ)。gateは2つ: display UUID parse失敗、
  spacesSpansDisplays==trueで無言return
  (0x1000e40e8 tbnz w0,#0)。既存patchのobjc stub
  (spacesSpansDisplays→NO) で後者は潰れている。
- 実測: patched Dock/WA両稼働でdisplay mode往復しても
  `Take Assertion`/`Added Client Assertion`は出ず、画素(0,0,0)。
  com.apple.spaces spans-displays=false明示+Dock再起動でも
  assertion無し (設定は削除して復元済み)。Dockログに
  `Unable to update main display for wallpaper agent.` /
  `Missing display uuid`は無く、makeFirstSpace自体が
  未発火か、framework内で無言returnしている。
- 過去log: assertionを取っていたのはloginwindowのみ
  (例 2026-12-10 23:07 PID184、display ED0F5812-…、desktop/
  locked)。ログイン後にReleasing All Assertionsし、Dockは
  一度もassertionを取っていない。現在のdisplay UUIDは
  1D76E89C-…で過去と異なる。直近のTake Assertionは
  2026-12-10 23:07が最後で、以後の起動ではloginwindowも
  assertionを取っていない。
- セッション: kCGSSessionSystemSafeBoot=1 (kern.safeboot=0、
  Tahoeは0)。loginwindowのsessionOwnerForNewSessionに
  約12.7秒かかっている。presentation/session状態が
  framework初期assertionを止めている可能性が残る。
- Space切替: user Spaceは1つ (ManagedSpaceID=4) のみで
  ctrl+right/ctrl+up CGEventPostでは切替・Mission Control
  表示とも起きない。CGSSpaceCreate type0は0、type1は
  managedでないorphan (sid29) で切替不可。
- 次手候補: (1) Dock初期化時にspaceBecameFirstを強制発火
  させるpatch、(2) WAのdisplaySpacesInfoUpdateで
  firstSpaces+mainDisplayからassertionを合成するpatch、
  (3) helperからWallpaper.Manager.makeFirstSpaceを呼ぶ
  (entitlement com.apple.private.wallpaperはpatched Dockにも
  保持されていることを確認済み)。
- patchはlaunchd overrideのみ。System配置・組立時fixup・
  再起動後維持は未実施。Tahoe未変更 (参照のみ)。
  Arch空き29GB、GG disk backup未削除。

## 2026-12-11 壁紙黒の続報5 (呼出元全件 + helper実験、未解決)

- spaceBecameFirst:onDisplay:の呼出元はDock全体で4箇所のみ、
  すべてSpaces内: space削除2経路 (userSpace数>=2、削除対象が
  firstだった場合のみ) とdisplay間移動 (source/targetのfirstが
  変わった場合のみ)。初期化・display追加・space作成経路からの
  呼出は無い。起動時に現在のfirstを通知する経路がDock側に無い。
- WallpaperAgent側ではtakeAssertionとsetDisplaySpacesInfoは
  別XPC・別イベント (tag 0 / tag 7)。displaySpacesInfoUpdateが
  来てもassertionは付かない。Manager.initは実行され
  displaySpacesInfoUpdateは届いているのにassertionが無いため、
  GGではinitはassertionを取っていない。
- QMP send-key ctrl+upでもMission Controlは開かず、Space構成
  不変。CGEventPostと同様、Space追加UI経路は成立しない。
- helper実験: Tahoeでarm64 Swift helperをbuildし
  (Wallpaper.Managerを@_silgen_nameで直接呼出)、GGで
  現在のspace/display UUIDでmakeFirstSpaceを実行。
  dlopen/init/makeFirstSpaceとも成功 (throw無し) したが、
  WallpaperAgentへの接続log自体が出ず、assertion無し、画素黒。
  gui/501 launchd起動、root実行でも同じ。entitlement
  com.apple.private.wallpaper付きad-hoc署名はhaoが
  「claims entitlements hao cannot grant; embed it with
  tools/hao-embed」で実行拒否。Manager初期化はentitlement
  ゲートで無言に無効化されている可能性が高い。
- 判別結果: makeFirstSpace単体呼出ではassertionは立たない
  (少なくとも無entitlementではframeworkが接続自体しない)。
  次手はentitledなDock自身にspaceBecameFirstを発火させる
  patch (activate末尾 0x1000e34c8付近からobjc thunk
  0x1000e4204呼出、NSString引数構築が課題)、または
  hao-embedでentitlement付きhelperを埋め込むこと。
- patchはlaunchd overrideのみ。System配置・組立時fixup・
  再起動後維持は未実施。Tahoe未変更 (helper buildのみ)。
  Arch空き29GB、GG disk backup未削除。

## 2026-12-11 壁紙CAContext描画層 続報 (未解決)

- redprobe2 (WA正規順序+1秒毎mutate) は全変種黒 (QMP画素
  0,0,0、level1000): x86_64 native / arm64翻訳、CALayerHost
  sublayerで別remote contextの赤layerをhost、IOSurface
  contents (BGRA赤fill)、setSecure (読戻し0で定着せず)、
  orderAbove:0、private entitlement付きad-hoc署名
  (skylight.desktop-effects/wallpaper/windowmanager/
  dock.spaces)。commitIdはmutate毎に増加しclient側
  transactionは発行されているがwindow surfaceは不透明黒。
- NSWindow生成はfresh arm64 processでもhang
  (probe2 mode=nswin、"nswin creating"で停止)。
  native x86_64・Dock注入時と同じ。
- WindowServerはprobe実行に相関して
  com.apple.coreanimation:Render のE logを出す
  (本文はhao下os_log compose failureで不可視)。
  QuartzCore x86_64 __TEXTをGG実機からdumpし、候補
  format文字列 "rendering error %s" (TEXT+0x440b20、
  xref 0x587bb/0xe673c/0x11b091) を特定。hao-runtime
  narrowret表 (SDK importのみ) にprivate SkyLight/CA
  BOOL関数は無く、翻訳WindowServer描画経路の
  narrowret型BOOL誤判定が最有力だが、関数は未特定。
- 動作するconsumer比較: Notification Center widget窓、
  loginwindowロック画面壁紙、Dockバー自体は描画される。
  新規CAContext layer-treeだけが描画されない。
- Dock注入で既存layer20窓のlayer contents直接設定は
  今回未実施 (注入経路が実行リスク検査に触れたため、
  ユーザ明示承認が必要)。
- 壁紙依然黒。System配置・組立fixup・再起動維持未実施。
  Tahoe未変更 (buildは/tmpのみ)、Arch空き29GB、
  GG disk backup未削除。probe停止済み。

## 2026-12-11 壁紙描画層 narrowret 解決・実表示・再起動維持

- 原因は翻訳WindowServer/QuartzCore描画経路のnarrowret型BOOL誤判定で確定。
  Tahoe native x86_64 raw-EAX probe（上位RAX sentinel保持）で、
  `_CGColorSpaceEqualToColorSpace`、`_CGRegionIsEmpty`、
  `_CGSRegionIsEmpty`、`_CGRegionIsRect`、`_CGRegionEqualToRegion` が
  ALのみでBOOLを返し上位にgarbageを残すこと、
  `_CGColorSpaceIsUncalibrated` / `_CGColorSpaceIsHLGBased` のfalseが
  非zeroのpointer様上位値を伴うことを実測。翻訳arm64 callerがw0全体を
  判定するとfalseがtrueに見える。単一関数のbisectは未実施。
- QuartzCore/SkyLight描画経路のprivate BOOL候補55件をkind `B`で登録する
  `patches/hao-runtime-narrowret-rendering.patch` を追加（IconServices
  2件と合わせ57件）。hao-runtime d25585f + SDK26 compat +
  IconServices narrowretへ適用しlibhao再build。新しいlibhao sha256
  `2213df489f38579478af75c273bbde86b30b810e5b8d6c7f145baefffbd63a92`。
- Golden Gate System volumeへ新libhao配置、System/Data両AOT cacheを
  backup名へ移動して空dir化（旧bridgeを焼き込んだAOT再利用回避）、
  `bless --bootefi --create-snapshot` 後再起動。単色CAContext layer
  （redprobe2-x86 level=1000）が全画面表示されることをQMP画素で確認。
- 実壁紙はstock Dock/WallpaperAgentだけでは依然黒（Dockが
  `Bypassing wallpaper window creation in the Dock` でassertion hostingを
  しない）。patched Dock + patched WallpaperAgent + entitled helper
  （DisplayAssertionのCALayerHostをdesktop levelでhost）で実壁紙表示。
  helperはdisplay UUID自動取得、assertion layer hosting、`outWid`使用へ修正。
- 恒久配置: patched Dock/WallpaperAgentをSystem volumeへ配置しsnapshot化、
  helper appをData volume `/Library/Application Support/LSM/wphelper.app`、
  LaunchAgentを `/Library/LaunchAgents/local.wphelper.plist` へ配置。
  再起動後、手動override/helper起動なしで壁紙画素
  (10,50)=(177,152,135)、(1800,900)=(36,49,49) を確認。
- 組立時fixup自動化: `build-installer-kit.py` がnarrowret全entryと
  Dock/WallpaperAgent/iconservicesagent embed entry、prebuilt
  `wphelper.app` をkit completeness gateにし、fixup script/helper/plistを
  staging。`recovery-install.sh` がerase前に前提確認し、組立後に
  System/Data RW mount、3 binary patch、libhao narrowret検証、stale AOT
  移動、helper LaunchAgent配置、bless snapshotまで実行する。
  synthetic testで配線確認。実kit再生成・実再組立は未検証。Data AOTは再起動後に957件再生成され現セッションで壁紙維持を確認したが、再生成AOTでの次回再起動とSystem AOT再生成は未検証。
- Dock注入で既存layer20窓contentsを直接設定する経路は未実施のまま。
  今回の解決に不要。Tahoeは参照/buildのみで未変更。GG disk backup未削除。

## 2026-12-11 AOT再起動維持・rootless・縮退影響・fresh容量

- 再生成Data AOT（957件）での次回再起動を確認。自動ログイン後、
  壁紙画素 (10,50)=(177,152,135)、(1800,900)=(36,49,49)、
  Finder Utilities/Dockアイコン実表示を維持。
- System AOT再生成: System volumeをRW mountし、再生成Data AOT
  957件（3.6GB、sample cmp一致）を `usr/lib/hao/aot` へ配置、
  `bless --bootefi --create-snapshot` 後再起動。起動snapshotで
  System/Dataとも957件、壁紙・アイコン維持を確認。
- rootless（隔離lsmd、Wayland、agent 0.3.30、権限3件granted）:
  apps-sync 67件・アイコン67件。Finder Utilities/Settings/
  Calculator/TextEdit窓が実フレーム提示（presented_total 210）。
  Calculatorクリック入力で85表示、TextEdit文字入力
  （GG-ROOTLESS-OK）、フォーカス切替、TextEdit resize
  603x505→700x560、Finder窓close、クリップボード双方向
  （guest→host / host→guest）を確認。
  例外: macOS 27 CalculatorはAX close button/traffic lightが無く
  close actionで閉じない。TextEdit前面時はCalculatorへの
  focus/moveも効かなかった（AX挙動、原因未特定）。
  Safari/Notes/Music/Previewはプロセス起動するが約2分待っても
  窓が出なかった（初回セットアップか縮退影響か未確定）。
- hao-runtime縮退（units/async無し）影響: `usr/lib/hao` に
  if/aot-list/async-contract.json/libhao_async_contract.dylib
  不在を確認。sharingdがSIGILL crash loop（consecutiveCrashCount 10、
  faultはlibhao heap_guest_block/prepare_arg_inのbridge引数
  marshalling）。units不在との因果は未証明。AirDrop/Handoff系は
  この状態では使えない見込み。
- fresh install通し再検証は容量不足で未実施。Arch空き21GB。
  既存installer-full.img 82GB（旧kit入り）は再利用候補だが、
  新規targetは約43〜52GB、work約8.4GBが必要で、kit再生成には
  さらに約82GBのinstaller像が要る。GG disk backup（41GB）削除でも
  target+workでほぼ上限、kit再生成は不可能。backup削除は
  ユーザ判断待ち。div3旧target群（43+43+41+41GB）も削除候補だが
  未承認のため削除していない。
- Tahoe未変更。隔離lsmdは停止し、GG表示設定はdesktopへ復元。

## 2026-12-11 sharingd SIGILL の因果確定・AirDrop/Handoff 可否

### 結論

- sharingd の SIGILL は、interface units 不在による「全引数スキャン」が
  引き金で、直接の死因は sandbox による `SYS_sigreturn` 拒否
  (EPERM) と、hao の user-space resume がこの mcontext を拒否することの
  組み合わせ。因果は実機再現で確定した。
- async provider 不在はこの crash の原因ではない。
- AirDrop/Handoff は現構成では不可能。sharingd が死んでいることに加え、
  Wi-Fi/Bluetooth ハードウェア自体が無い。どちらか一方を直しても使えない。

### 実測 (Golden Gate 27.2.1 / 26B131、2026-12-11 06:53–07:03 JST)

- launchd: `gui/501/com.apple.sharingd` は spawn scheduled、
  runs=20、successive crashes=20、last terminating signal =
  Illegal instruction: 4、minimum runtime=1200 (throttle)。
  `com.apple.sharing.airdrop.service` /
  `com.apple.sharing.handoff.advertising` /
  `com.apple.sharing.handoff.scanning` 等の endpoint は全て inactive。
- crash report (sharingd-*.ips、複数): EXC_BAD_INSTRUCTION / SIGILL、
  main thread、`_sigtramp+51` → (無名) → libhao
  `heap_guest_block+191` → `prepare_arg_in+155` →
  `hao_thunk_native_args_mask+215` → `native_step+811`。
  別 variant では `_dispatch_source_set_handler` → `_Block_copy` →
  callback 経由で同じ `heap_guest_block` に至る。
- 手動再現: `/usr/libexec/sharingd` を gg で直接起動すると同じく
  SIGILL (exit 132)。`HAO_CRASH_TRACE=1` (GUARDED でも有効な診断
  スイッチ) で hao の failed-sigreturn 報告を取得した:
  - `failed __sigreturn ... _sigtramp+0x33 (ud2 after the call of
    __sigreturn): errno=1 (EPERM) ... uctx readable, token matches
    (xnu rule)`
  - failed mcontext: rip=`hao_probe_read8_fail`、trapno=14 (SIGSEGV)、
    faultvaddr=`0x3032000000`、uc_mcsize=`0xa48`
  - last hao handler action: `a fault-tolerant read of 0x3032000000
    faulted (signal 11): resumed at its fail label`
  - step ring: 直前の native call は `dispatch_source_create`
    (lr=sharingd+0x15abac)。その前段で SIGUSR1/SIGUSR2 (0x1e/0x1f) の
    dispatch source 群を作成している。
  - `HAO_NX_STATS=1` 併用: `signal returns: 0 user space, 19 kernel
    (probe 0/19; kernel: state=19)`。probe fault の resume は全件
    user-space 拒否 (RES_STATE) で kernel 経由になっていた。
- unified log: sharingd は `Starting Up...` →
  `Device Capabilities (Auto Unlock:YES, Handoff:YES, Instant
  Hotspot:YES, AirDrop:YES, Remote Disc:NO)` →
  `Acquired user interactive assertion` まで進み、起動後約 0.2–1 秒で
  死ぬ。launchd は inefficient spawn を繰り返し throttle が伸びる。
  Device Capabilities の YES はモデル判定で、実働ではない。
- `/usr/lib/hao` に `if/`、`aot-list`、`async-contract.json`、
  `libhao_async_contract.dylib` が無いことを再確認 (縮退構成のまま)。
- 関連 daemon: user rapportd (pid 433)、nearbyd (pid 482)、
  bluetoothd、airportd は稼働し、これらの crash report は無い。
  system rapportd は not running (runs=0)。ただし下記の通り無線が
  無いため continuity transport にはならない。
- 無線: ネットワークは virtio-net の en0 (Ethernet、10.0.2.15) のみ。
  Wi-Fi interface 無し (SPAirPort に interface なし、awdl0/llw0 不在、
  IO80211 系 IOKit クラス無し)。Bluetooth は
  `Chipset: APPLE_VIRTUAL / Address: NULL / State: Off` で実
  コントローラ無し。QEMU デバイスは virtio-net + usb-kbd/tablet のみで
  無線 passthrough 無し。既知の通り現構成では無線エミュレーション
  不可で、Broadcom BCM94360 級の増設が要る。

### 因果の分解 (hao-runtime d25585f 読解 + 実測)

1. interface units (`/usr/lib/hao/if/<uuid>`、native library ごとの
   型付き bridge plan) が無い library の関数は、compiled table
   (narrowret/sigdb/stackargs 等) に無い限り UNKNOWN plan になり、
   argmask 無しの全引数スキャン (x0–x7 + stack 8 slot) を受ける
   (`include/hao/bridge.h`、`HAO_BR_SCAN_ALL`)。
   `dispatch_source_create` は compiled table に無い。
2. 全スキャンは各レジスタ値を block/byref 候補として
   `prepare_arg_in` → `heap_guest_block` で調べる。無関係なレジスタに
   残った `0x3032000000` のような値も heap 候補条件
   (>=4GB、8 byte align、shared cache 外) を満たすため、
   `hao_probe_read8` の fault-tolerant read で実際に読む。
   未マップなので SIGSEGV が出る。ここまでは設計通りで、通常は
   on_fault が fail label へ resume して「block ではない」で終わる。
3. sharingd の sandbox は `SYS_sigreturn` を EPERM で拒否する
   (hao-runtime `src/signals.c` の WindowManager 実測と同じ型)。
   on_fault の resume が kernel 経由 (`_sigtramp` の `__sigreturn`)
   になると、frame/token が正しくても EPERM で失敗し、`_sigtramp`
   の ud2 で SIGILL になる。これが crash report の正体で、
   heap_guest_block 自体が不正命令を実行したのではない。
4. hao には sandbox 対策の user-space resume があるが、この
   プロセスでは全件 RES_STATE で拒否された。uc_mcsize=`0xa48` は
   AVX512 mcontext 相当で、guest CPUID は AVX512BW=0
   (QEMU `-cpu Skylake-Client-noTSX-IBRS,...,x-avx512-xstate=on`。
   host の Xeon Gold 6138 自体は AVX512BW を持つが guest モデルで
   隠され、xstate だけ有効)。`resume_refused` は AVX512 mcontext を
   AVX512BW がある場合のみ user-space resume するため、毎回
   kernel 経由になる。sandbox 適用前は kernel resume が成功する
   (19 件成功) が、適用後の最初の probe fault で死ぬ。
5. async provider (`libhao_async_contract.dylib` +
   `async-contract.json`) は Swift async 結果の公開ポリシーで、
   不在時は「execution continues without adaptation」
   (hao-runtime `docs/async-contract.md`)。今回の経路
   (dispatch_source_create の引数スキャン) に async contract は
   関与しておらず、不在が SIGILL を起こすことはない。ただし
   Swift async 結果変換が要る経路の正しさは別途未検証のまま。

つまり units 不在は「必要条件側の引き金」であり、単独の真因ではない。
units があれば `dispatch_source_create` 等は masked plan になり
無関係レジスタを probe しないため、この crash は起きない見込みだが、
sandbox 適用後に probe fault が起きる他の経路 (UNKNOWN な private
関数、block heal、Swift value probe 等) が残れば同じ死に方をする。
逆に resume 側 (下記) を直せば units 無しでも probe fault を生き延びる。

### 直せるか

今回は直していない。理由と候補:

- (A) hao-runtime 修正: AVX512 mcontext でも CPUID に AVX512BW が
  無ければ fx+ymm のみで user-space resume する (zmm/k は実行不能な
  CPU では使われていない)、または XSAVE/XRSTOR 方式にする。
  正攻法だが libhao 再ビルド+System 配置+bless が要り、ビルド環境は
  Tahoe guest 側にあるため今回の制約 (Tahoe 変更禁止) では実施不可。
- (B) upstream payload の interface units (26B131 で 1895 件) と
  async provider を入れる。自前 payload には無く、生成器/provider は
  hao-runtime repo に含まれない (hao_ifunit.py は format writer のみ)。
  入手経路が無いため実施不可。
- (C) QEMU CPU 設定: `x-avx512-xstate=on` を外す、または
  `+avx512bw` 等で guest CPUID と xstate を一致させる。mcontext が
  AVX サイズになるか resume 条件を満たせば probe fault を生き延びる
  見込み。ただし LSM の QEMU 引数生成への変更と GG 再起動が要り、
  他作業への影響と macOS 側 CPU 判定への副作用が未検証のため、
  今回は実施せず候補として記録する。
- 環境スイッチでの回避は不可: sharingd は GUARDED tier で
  `HAO_NO_PROBE` / `HAO_BRIDGE_CHECK` / `HAO_IF_DIR` は無視される。
  boot-arg `hao_no_probe=1` も BOOT_DEV で release build では無効。

### AirDrop/Handoff 確定事項

- 現構成では不可能 (検証済み): (1) sharingd crash loop で
  AirDrop/Handoff endpoint が inactive。(2) Wi-Fi interface と
  AWDL が無く、Bluetooth 実コントローラも無い。AirDrop は
  Wi-Fi+Bluetooth、Handoff は Bluetooth LE+Wi-Fi が前提のため、
  sharingd だけ直しても、無線だけ足しても、単独では成立しない。
- 成立条件 (未検証): BCM94360 級 Wi-Fi/Bluetooth の passthrough
  (または同等エミュレーション) + 上記 (A)/(B)/(C) のいずれかで
  sharingd を常駐させること + Apple ID/iCloud 等のアカウント条件。
  rapportd/nearbyd/bluetoothd/airportd 自体は起動しているため、
  daemon 不在が追加のブロッカーになるかは無線投入後に再確認する。
- Tahoe 未変更。Arch 空き 21GB、削除なし。GG への変更は手動
  sharingd 起動 3 回 (いずれも SIGILL で終了、/tmp にログ) のみで、
  launchd の sharingd は従来通り spawn scheduled のまま。

## 2026-12-11 optional cacheゲート緩和・narrowret検査強化

- `build-installer-kit.py` の optional cache ゲート（hao-kit `post/` に
  user-seed/user-template/font-registry/icon-caches 必須 +
  `optional.json` skipped 不可）を緩和した。現行 hao-kit は4件とも
  skipped で必ず落ちるが、上記「壁紙描画層 narrowret 解決」の通り
  cache 無しでも narrowret libhao + patched Dock/WallpaperAgent +
  entitled wphelper で壁紙・Finder/Dock アイコンが再起動を跨いで
  維持されることを実証済みのため、ゲートは陳腐化していた。
- 無言では通さない: skipped した cache recipe は kit.json の
  `optional_cache`（skipped / post_recipes_present・absent /
  optional_json_skipped / gate / reason）に明示記録し、標準出力にも
  `CACHE SKIPPED (advisory, ...)` と理由を出す。`complete` は
  narrowret / embed / wphelper / prelinked 等の他ゲートで決まる。
- cache 以外の unknown な skipped recipe と、読めない
  `optional.json` は従来通り `complete=False` にする（内容不明の
  skip を無害とみなさない）。
- narrowret ゲート強化: 従来は artifacts 側
  `hao_runtime/root/usr/lib/hao/libhao.dylib` が在る場合のみ検査し、
  `--recovery-only` では素通りした。hao-kit 内の全 `libhao.dylib`
  コピー（hooks/post/overlay）を検査し、1件も無ければ
  narrowret 未検証として `complete=False` にする。検査したコピーは
  kit.json `libhao_narrowret_checked` に記録する。
- synthetic test 追加（cache skipped 記録・非ゲート、unknown skip /
  unreadable optional.json のゲート維持、hao-kit libhao の
  narrowret / 不在 / 複数コピー検査）。
  `python3 -m unittest discover -s scripts/self-installer/tests`
  27件 OK（skipped 2件は既存）。
- 未検証: 実 hao-kit での kit 再生成と `complete=True`、cache 無し
  fresh install 通しでの壁紙・アイコン再現（fresh install 再検証で
  確認する）。

## 2026-12-12 guest内reboot停滞・sharingd修正 (隔離clone実証)

### 実験方法
- 稼働中GoldenGateは止めず、QMP `drive-backup` (sync=full) で
  disk/opencoreを `~/gg-reboot-exp-20261212/` へpoint-in-time複製し、
  OVMF CODE/VARSコピーと合わせ隔離cloneとして起動した
  (4CPU/8GiB、SSH 2224、別MAC、serial file、QMP screendump監視)。
  GoldenGate/GoldenGate-2/Tahoe本体は無変更 (後述vm.tomlのみ)。
- clone cold boot: SSH到達まで約90秒、デスクトップ描画
  (screendump 1920x1080、sample unique 93) 確認。

### guest内reboot
- cloneで `osascript -e 'tell application "System Events" to restart'`
  を4回実行し4回とも成功。黒画面 (screendump unique 3、画素黒) は
  約80〜120秒続き、serialに BdsDxe→OpenCore→HANDOFF TO XNU が
  毎回出て、SSH復帰はtriggerから約2分。x-avx512-xstate=off構成でも
  1回成功 (上記4回のうち1回)。
- つまりguest内restart自体は現構成で恒常的に壊れてはいない。
  黒画面+SSH無応答が約2分続くのは正常範囲で、停滞判定は
  少なくとも5分以上待ってからにすべき。
- 2026-12-11 23:06の実機停滞 (`shutdown -r`、23:16 cold startで復旧)
  のshutdown_stall spindumpをclone側で解析: sampling開始時点で
  残プロセスは8件のみ、launchdは `system_override` kernel call内。
  shutdown工程はほぼ完了しており、停滞はshutdown側ではなく
  その後のreset/boot側。shutdown_stall報告自体は成功したclone
  restartでも毎回生成される (2秒でsampling開始) ため、単独では
  異常の証拠にならない。
- 残る仮説: warm reset時のデバイス状態 (reims-vgpu/NVMe/xHCI) の
  間欠的hang。過去の黒画面停滞 (変更後初回再起動で2回、次回正常)
  とも整合するが、clone 4/4成功では再現せず真因未確定。
  復旧は従来通り QMP quit + cold start (lsm stop/start) が確実。
  LSMのrestart actionはstop/start方式のため影響なし。

### sharingd
- clone baseline (x-avx512-xstate=on): sharingd runs=3、
  successive crashes=2 (実機と同じSIGILL loop)。
- cloneを `,x-avx512-xstate=off` 追加で起動 (reims-ctlの
  x-avx512-xstate=onより後ろのcpu_flags位置で上書き):
  sharingd runs=1・crash 0・pid維持、endpoint
  `com.apple.sharing.airdrop.service` /
  `com.apple.sharing.handoff.advertising` / `.scanning` とも
  active=1。guest restart後も runs=1・crash 0、デスクトップ描画
  正常 (screendump unique 243)。候補(C)を実証。
- x-avx512-xstateはreims-ctlがZen 4 op-cache利得 (RgfxGateが
  thread毎にXCR0へAVX-512 componentを立てる) のため付けるもので、
  Intel hostでの利得は未測定 (reims-vgpu qemu.rs)。Intelでは
  外すのが正解。AMDでは利得とsharingdのトレードオフが残る。
- 反映: GoldenGate/GoldenGate-2のvm.toml cpu_flagsへ
  `x-avx512-xstate=off` を追加 (backup
  `vm.toml.bak-20261212-xstate`)。次回cold startから有効で、
  稼働中VMには影響なし。Tahoeは対象外 (native sharingd)。
  LSM `goldengate-install.sh` はIntel hostの新規VMへ自動で
  同flagを入れるよう修正。
- 根治候補(A) hao-runtime修正を
  `patches/hao-runtime-avx512-resume.patch` として追加:
  AVX512BW無しでもk/zmm state全zeroならAVX mcontextとして
  user-space resumeする。pristine hao-runtime d25585fへ
  `git apply --check` 通過、logic抽出テスト合格。
  libhao再build・System配置・blessは未実施 (GG guestにCLT無し、
  Tahoe級build hostが必要)。これが入ればAMDでもxstateを
  外さずにsharingdが常駐できる見込み (未検証)。
- AirDrop/Handoff自体は依然不可: Wi-Fi/AWDL/Bluetooth実機が無い。
  sharingd常駐は必要条件の1つが満たされただけ。

### 未検証
- 実GoldenGate/GoldenGate-2での次回cold start後のsharingd常駐
  (cloneでは検証済み、実機は再起動待ち)。
- hao patch入りlibhaoのbuild・配置・実機sharingd常駐。
- reboot停滞の真因 (間欠的、cloneで再現せず)。
- clone `~/gg-reboot-exp-20261212/` (約45GB) は実験用に保持中。
  root空き圧迫のため削除判断待ち。

## 2026-12-15 kit protocol 2（account作成をData unmount前へ）

- `recovery-install.sh`（3c69493）は組立fixup中、Data/System
  ボリュームがまだマウントされている間に
  `/Volumes/LSMPAYLOAD/lsm-offline-setup.sh` を実行し
  `ACCOUNT_RC:0/1` を出す。unmountはその後。`gg-run.sh` は
  LSMPAYLOAD検出時に `--account-payload` を渡す。これが
  kit protocol 2。
- 2026-12-12 packのinstaller像はprotocol 2以前のスクリプト
  （ACCOUNT処理なし）を内蔵していたため、2026-12-14の新規
  GoldenGateは組立後にaccount作成がDataボリューム未発見で
  失敗した（ACCOUNT_RC:2）。
- 2026-12-15、像のGGKITパーティション内
  `scripts/recovery-install.sh` / `gg-run.sh`（root+scripts）を
  現行版へ差し替え、`kit.json` の該当sha256/sizeと
  `kit_protocol: 2` / `account_before_unmount: true` を更新。
  LSM側 `goldengate-kit-check.py --write-manifest` でsidecar
  manifestを記録し、freshness gate通過を確認。
- 全面再pack（fetch-inputs→hao-kit staging→
  build-installer-kit.py --recovery-only→
  pack-installer-image.py --split-oversize）でも同じprotocol 2
  スクリプトが入る。差し替え時はkit.jsonのhash整合が必須
  （recovery-install.shが全ファイルsha256検証する）。

## 2026-12-20 export trie empty edge修正（VLC unresolved解消）

- 真因: strict prefix名（例 `_config_ChainParse` 対
  `_config_ChainParseOptions`）のterminalはnode上ではなく空edge
  (`""`) の子nodeにあり、その子は更に長い名前のedgeも持つ
  （libvlccore `_vlc_stream_Read` の空edge子から
  ReadBlock/ReadDir/ReadPartial、ReadLineは親側）。
  hao-runtimeの全trie walkerが空edgeをmalformed扱い/skipしていた。
  実物emulation: libvlccore 760 export中32件、libvlc 312件中5件が
  旧walkで到達不能。
- `patches/hao-runtime-export-trie-empty-edge.patch` 追加:
  macho.c `hao_image_export_info` と bridge.c `trie_has` は
  一致edge優先＋空edge fallbackのbacktracking検索、
  `trie_walk_node` は空edge子を同range/同prefix長でwalk、
  `trie_visit` は空edgeを同名長で再帰。空edge連鎖16・深さ512・
  訪問node数に上限（循環trie対策）。dsc.c rev_walkは対応済み。
  libhaoに `hao-export-trie-empty-edge` markerを入れ、
  build-installer-kit.pyがmarker無しlibhaoのkitをcompleteにしない。
- Tahoe guest build（d25585f + sdk26/narrowret/app-identities +
  本patch）: 新libhao sha256
  `0c1e7f5e02afa94071449659e54dc28f6f773a4b94d4ae1c8c0da1c565beeabf`、
  他build生成物は従来hashと一致。test_macho 172 passed
  （合成prefix trie両edge順・空edge越しの長い名前・backtracking・
  空edge循環を追加）、test_bridge passed。
- installer overlay（gpu-vlc-overlay-20261220、源像は不変）:
  libhao全5copy、payload-manifest/build.jsonのlibhao hash、
  arm64-toolchain/toolchain.json、kit.json hash chainを更新し
  NBD readback検証済み。hao_runtime_commitはd25585fのまま
  （upstream HEAD一致、鮮度gate維持）。
- 隔離run32（run31 diskのqcow2 backing clone、run31不変）で
  新libhaoをhao front経由で検証: VLC unresolved 596→359
  （残りは `__objc_empty_vtable` 358 + `_OBJC_CLASS_$_SUUpdater` 1、
  Sparkle未load。export trie対象は全解決）、合成WAV transcode
  成功（mono 44.1kHz 41895 frame、非無音）。再生はaudio device
  無しで終了せず未検証。Zed CLI/git、VS Code jitless CLIは
  unresolved 0、Metal compute probe passed、OBSは自動準備＋
  起動process確認（新libhao経由はentitlement refusalで未検証）。
- 未検証: 新kitでのfresh SSD install（root空き94G、145GiB guardに
  不足。容量確保はユーザ指示待ち）。既存VMへの反映はRecovery
  再組立が必要で、libhao単体差し替えは未実施。
