# Icon cache generator (Golden Gate 26B131)

Golden Gate guestでは `iconservicesagent` がpeer XPC接続をcancelし続け、
app bundleアイコン生成が `NSXPCConnectionInterrupted` (4097) で失敗する。
描画自体は正常で、自プロセス内の `ISGenerationRequest.generateImage` は
実アイコンを返す。このgeneratorはその経路でbundleアイコンを描画し、
GG形式のicon store unit / index recordを生成してキャッシュへ注入する。

## 形式 (実測)

- `store.index`: header 20B (version 11, 1, record数, bucket数 4000,
  heap使用量)、bucket表 4000×8B、heap開始 32020B。record 172B
  (Tahoeは152B)。
- record: offset/length、key digest 16B (bucket決定)、next offset/length、
  flag、key digest再掲、valid from/to (double)、size (double)、scale (u32)、
  descriptor UUID、unit UUID、validation token (DB UUID + seq u64 + RSC UUID)、
  minimal-match候補 byte + minimal UUID。
- `addValue:` に渡すstructはrecord offset 36から136B。
  bucket配置は `ISMutableStoreIndex` 自身に任せる (hash関数は未特定)。
- `.isdata` unit: header 48B (version 9、pixel長、0、scale、size f32×2、
  valid-from f32×2、size f32×2、0x00200000、1.0f) + RGBA premultiplied
  raw pixels。BGRAではない (Calculatorの橙ボタンで実証)。
- descriptor UUID: backgroundStyle 0/1 × scale 1/2 の4種。
  minimal UUIDはscaleのみで決まる。
- サイズ列: 16/18/24/32/128/256/512pt、valid範囲は
  0-16/17-18/19-24/25-32/33-128/129-256/257-∞。
  unitは13種 (512@1は512@2 unitを共有)、recordは28件/app。
- validation tokenのseqはLaunchServices DB seq。古いseqでも
  minimal-matchで表示される (generic record seq1317で確認)。
  RSC UUIDは `assessValidationToken:` では不問だったため、
  digestからuuid3で導出する。

## 手順

1. guest内で対象app一覧を作り、描画する:
   `osascript -l JavaScript generate-icons.js <app-list.txt> <outdir>`
   Safariはsymlink先 `/System/Cryptexes/App/System/Applications/Safari.app`
   も対象に含めること (symlink pathのdigestは別物)。
2. host側でunit/recordを生成する (Pillow必要):
   `python3 build-units.py <outdir> <units-dir>`
3. guestへunitを配置し、indexへrecordを追加する:
   `sudo install -o _iconservices -g admin -m 644 <units-dir>/*.isdata /Library/Caches/com.apple.iconservices.store/`
   `ruby add-records.rb <store.index copy> <units-dir>/structs.bin`
   追加済みindexを `$(getconf DARWIN_USER_CACHE_DIR)com.apple.iconservices/store.index`
   へ戻す。事前にindexをバックアップすること。
4. PerUserSeedへ載せる場合は同じindexと `__cache_info__` を
   `/Library/Application Support/PerUserSeed/is/` へ root:wheel 644 で置く。
   共有store unitは全ユーザ共通のためseed側に複製は不要。

## 実測結果 (2026-12-10)

- Calculator単体で注入→ `NSWorkspace.iconForFile` が実アイコン
  (1024px、橙ボタン) を返すことを確認。
- 68 app (System/Applications、Utilities、Safari、Finder、Dock) で
  unit 884件・record 1904件を生成・注入。Activity Monitor /
  Calculator / Finderの実アイコン表示を確認。
- 既存ggユーザのindexへ直接適用済み。PerUserSeed/isへも配置済み。
