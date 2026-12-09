# reims-vgpu-kexts

reims-vgpu の guest kext set を、イメージ組立時の post 段で ESP の OpenCore へ入れる recipe。
pack は [gpu-reims-vgpu](../../README.md)、全体像と対応表は
[docs/gpu-reims-vgpu.md](../../../../docs/gpu-reims-vgpu.md)。

## 何を入れるか

上流 steelbrain/reims-vgpu の `guest/prebuilt` そのまま（input row
`reims_vgpu_guest_set` として hash pin される想定）。順序は set.toml の通り:

| kext | 役割 |
|---|---|
| `Graft.kext` (ai.aneesiqbal.graft 0.4.0) | 後続 kext を実行中 System KC へ bind し、MAC フックを route する |
| `ReimsGraphics.kext` (ai.aneesiqbal.ReimsGraphics 1.0.0) | PCI `1234:5247` に IOFramebuffer / IOAccelerator / RgfxDeviceControl の 3 personality。accelerator が `MetalPluginName=reims-graphics`、`MetalPluginClassName=RgfxMetalDevice` を公開する |
| `RgfxGate.kext` (ai.aneesiqbal.RgfxGate 1.0.0) | Metal bundle を `/Library/GPUBundles/reims-graphics.bundle` へ配置し、rootless storage class 付与と CDHash による library validation 免除を行う |

Metal bundle 本体はこの recipe では入れない。配置は RgfxGate の install pass が
起動時に行うのが上流設計であり、Data ボリュームへ手で置いても rootless tag が
無く Metal が読み込みを拒否する（上流 design.md「Trusted-bundle gate」）。

## 適用の仕方

hao の post recipe 契約（opencore-generic と同じ）: `$ESP` がマウント済み ESP、
`$P/inputs/reims_vgpu_guest_set` が input row の実体。

1. `set.toml`（format 1）を読み、各 kext 実行ファイルの sha256 を照合。
   1 件でも不一致なら**何も書かずに**失敗する。
2. bundle を `EFI/OC/Kexts/` へ複写（同名は置換）。
3. `EFI/OC/config.plist` の Kernel > Add から同名エントリを除き、set 順で末尾へ追加。
   opencore-generic の kext（VirtualSMC 等）の後、Graft が consumer より先に来る順序。
   MinKernel/MaxKernel/Arch/Comment は set.toml の値をそのまま使う
   （MinKernel 20.0.0、MaxKernel 空 = Darwin 27 も範囲内）。
4. config.plist が無ければ失敗（opencore-generic 未実行の検出）。

System/Data には触らない。SIP 緩和も boot-args も追加しない
（上流は SIP 有効のまま動く設計。hao イメージ側の緩和と干渉するかは未検証）。

## 検証

- `tests/test_apply.py`: 合成 ESP/set で順序・冪等・sha 不一致拒否・config 無し拒否。
- Arch 実機の実 prebuilt set へ /tmp 合成 ESP で実行し配置確認済み（2026-12-09）。
- 未検証: Darwin 27 実イメージでの起動、Graft bind、Metal デバイス出現。
