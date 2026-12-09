# hao-runtime payload 自前生成（2026-12-09）

既存 Tahoe guest（macOS 26.7.1 25G241 x86_64、Xcode 26.5 / SDK 26.5）内
`~/gg-exp/hao-compat` の別領域のみで生成。sudo 不要。hao-runtime 本体
（d25585f）は改変せず、互換 patch は本リポジトリ
`patches/hao-runtime-sdk26-compat.patch` に置いた。

## 結論

- **Xcode 26.5 でビルドできた**（既定の macOS 27.0 deployment target のまま）。
  27 SDK 前提で欠けていたのは識別子 2 件だけで、どちらも実体は Tahoe /
  26B131 側に既に存在する。
- **payload 生成まで完走**: `tools/hao-image-payload`（embed モード、
  units / AOT なし）で 26B131 System root に対して生成し、Arch
  `~/gg-self-installer-exp/artifacts/hao_runtime/` へ回収済み
  （kit の `SELF_BUILT` が期待する `hao_runtime/payload-manifest.json` 配置）。
- hao-patcher pin（f3abab48、libhao `a37e3aa1…`）とは別物。自前 hash で
  re-pin する前提（shim 群と同じ扱い）。

## O_CLOFORK の確定

- 値: **`0x08000000`**。意味: open/openat 時に FD_CLOFORK（fork 時に閉じる）
  を暗黙に立てる。xnu `bsd/sys/fcntl.h` に KERNEL 限定で古くから定義があり
  （`O_CLOEXEC 0x01000000` の次のビット帯）、macOS 27 SDK で公開されたもの。
  SDK 26.5 の `sys/fcntl.h` には無く、近傍は `O_NOFOLLOW_ANY 0x20000000` /
  `O_EXEC 0x40000000`。
- 実測（Tahoe 26.7.1 guest、probe は `~/gg-exp/hao-compat/clofork-probe.c`）:
  `O_RDONLY|O_CLOEXEC|0x08000000` で開いた fd は fork 子で `EBADF`
  （対照の flag 無しは子でも open）。`F_GETFD` は `FD_CLOEXEC` のみ報告し
  `FD_CLOFORK`（=2）は報告しない。つまり kernel は値を既に解釈するので、
  互換 `#define` を入れれば意味はそのまま保たれる。
- 使用箇所は `src/spawn_pref.c` の `SAFE_OPEN` 1 箇所のみ。

## もう 1 件の 27 SDK 識別子

patch 適用後の初回ビルドで次に止まったのは `src/runtime.c` の
`_dyld_get_dlopen_image_header` 未宣言。シンボル自体は Tahoe 26.7.1 の
libdyld（dlsym 確認）と 26B131 Rosetta x86_64 cache の両方に存在する。
隣接する `_dyld_get_image_slide` と同じ extern 宣言を足すだけでよい。
この 2 件で `make` 全 target 成功（warning 4 件、既存の deprecation 等）。

## ビルド結果

`make -j32`（既定 `MACOS_MIN=27.0`）rc=0。生成物は全て x86_64 / minos 27.0、
`codesign --verify --strict` 通過（hao-stub は未署名が仕様）。

| 生成物 | sha256 |
|---|---|
| libhao.dylib | `dd939924f7b96b7862e37899410a13c0a5d066b793784d3ce7ea86c144520065` |
| libhao_identity.dylib | `79e220677844ff836caa23d8999e643e2b05ff45c89cad4ccbc2f2a5423d200f` |
| hao | `f0865a17c4c410c840699aea514acd49786f21ae141c79423c51e54b6b6a8260` |
| hao-stub | `6e5f3b37fe08d9930b78b3904f74044a15f69b8010bb3a0464186f3f75c38f82` |
| front/stub.o | `5a75a356d3c811fa26fe3f98a8518e03e31af09e84c16a5fdf9143cbcc96e933` |
| libhao_swift_compat.dylib | `2314a9cd8e0a4914739cd1508046d81438b999d9ffab237fb4e0b1246b7c702a` |

## payload 生成

入力: guest `~/gg-exp/artifacts/golden-gate-userspace/payload/` の
filesystem.dmg / os.dmg / app.dmg を read-only mount（作業後 detach 済み）、
x86 cache は既存 Rosetta mount の `System/Library/dyld`。

```sh
# guest ~/gg-exp/hao-compat/tree = hao-runtime d25585f + compat patch
# （payload manifest の clean 判定のため guest 内でローカル commit 48ded90）
tree/tools/hao-image-payload \
  --cryptex OS=$PWD/mnt-os --cryptex App=$PWD/mnt-app \
  --x86-cache ~/gg-exp/gg-rosetta-mnt/System/Library/dyld \
  $PWD/payload-26B131 $PWD/mnt-fs
```

約 19 分で完走（embed が大半、963 program を逐次 link）。
guest の python3 は 3.9.6 だが payload 経路の tools はそのまま動いた。

結果（build.json / payload-manifest.json）:

- release 27.2.1 / 26B131、mode embed、minos 27.0（HaoExec.kext 13.0）
- embedded 963（launchd / xpcproxy 必須分を含む）、stub identity gate
  963 program / DIFF 0
- trusted cdhashes 1183、stub identities 961
- dyld fix: fixed（`replace/usr/lib/dyld`、x86_64 slice の stage count 9→8）
- x86_cache_uuid `262FA161F25B34F2B18BC7ED4369D620`
  （hao-patcher `hao_runtime` row の A family 262FA161 と一致）
- interface units / AOT は無し（stock 相当。AOT は初回ブート後に
  Mac 側で作る row の前提と同じ）
- 2,907 files / 約 60MB。payload-manifest.json sha256
  `058f0d331e807d86f3ee14be0824a7c0ff4793c7bd35a48f4c9bc8a02c489e7d`、
  build.json `6f89fd591be3add99140b863bedffb599b7ec9dddac998f59b8f3c98af36243e`
- `hao_contract.check_payload`（os_build=26B131、layout_version=1）: 問題なし
- manifest の commit は guest ローカル commit `48ded904…`
  （= d25585f + compat patch）。clean=true だが upstream commit ではない。
  kit / row へ入れる場合はこの provenance のまま re-pin すること。

回収先: Arch `~/gg-self-installer-exp/artifacts/hao_runtime/`
（guest 原本は `~/gg-exp/hao-compat/payload-26B131`、ソース tree も同所）。

## 未検証

- payload を入れた実イメージでのブート・ARM プログラム変換実行。
- interface units / AOT 付き payload（fold 系 row 相当）の生成。
- HaoExec.kext の stamp（Boot KC 前提。親分担の KC リンク待ち）。
- hao-patcher row への re-pin と kit 組立での取り込み。
