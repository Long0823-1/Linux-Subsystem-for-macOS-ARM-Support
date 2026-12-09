# gpu-reims-vgpu pack

hao-patcher の方式（[docs/patch-plan.md](../../docs/patch-plan.md)）に沿った、
reims-vgpu 向け kind `gpu` の platform pack。設計の根拠と HD 4000 版との対応表は
[docs/gpu-reims-vgpu.md](../../docs/gpu-reims-vgpu.md)。

## 結論

reims-vgpu は AMD ドライバでも OCLP Metal スタックでもない。guest が見るのは
準仮想デバイス PCI `1234:5247` と、reims-vgpu 自前の guest ドライバ一式
（OpenCore 注入 kext 3 点 + `/Library/GPUBundles/reims-graphics.bundle` の
Metal プラグイン）であり、シェーダコンパイルはホスト側（Vulkan）で行われる。
したがって HD 4000 向け Metal patch 7 件は**どれも流用せず、置換も不要**で、
この pack がやることは kext set の ESP への注入だけである。

## 中身

| ファイル | hao 大元での置き場所 | 内容 |
|---|---|---|
| `pack.json` | `packs/gpu-reims-vgpu.json` | layer platform / kind gpu / platform generic-intel / opt_in（検出されず名前で選ぶ。generic・metal27 と同じ）/ oclp_patchsets [] / phase installer / proven_on [] |
| `patches/reims-vgpu-kexts/patch.json` | `patches/reims-vgpu-kexts/patch.json` | stage post、status experiment、requires（os 26B131 / donor 25G342 / gpu `reims-vgpu` / firmware none）、input `reims_vgpu_guest_set` |
| `patches/reims-vgpu-kexts/apply.sh` + `src/apply.py` | 同上 | `$ESP`/`$P/inputs/<row>` 契約（opencore-generic と同じ）。set.toml の sha256 を全実行ファイルで照合してから `EFI/OC/Kexts` へ複写し、config.plist の Kernel > Add へ set 順で登録。冪等、不一致時は無書き込みで拒否 |
| `order-fragment.txt` | `pipeline/order.txt` へ挿入 | opencore-generic の後、hao-opencore の前 |
| `profile-generic-reims.json` | `pipeline/profiles/generic-reims.json` | target generic、packs [generic, gpu-reims-vgpu]、release false |
| `target-fragment.json` | `pipeline/targets/generic.json` の差分 | facts.gpu を [] → ["reims-vgpu"] |
| `tools/check_pack.py` | 静的検証 | hao の check 規則を鏡写し。`--hao <repo>` で GPUS 語彙の未登録も警告 |

## 大元へ入れる際に必要な変更（このリポジトリでは未実施）

1. `pipeline/patches.py` の `GPUS` へ `"reims-vgpu"` を追加
   （docs/requires.md: 新 GPU family は最初の recipe と一緒に追加）。
   `amd-polaris` を流用しないこと。ホスト GPU が RX 570 でも guest は
   AMD PCI・AMD ドライバを一切見ない。
2. input row `reims_vgpu_guest_set` の新設: 上流 reims-vgpu の
   `guest/prebuilt`（set.toml + Graft/ReimsGraphics/RgfxGate の各 kext）を
   hash pin して取り込む。Linux ホストではビルドできないため prebuilt が正本
   （上流 docs/graphics-kext/design.md「Shipping」）。
3. `pipeline/order.txt` へ order-fragment の行を挿入し、hao-opencore の
   ESP 要素 reason チェックに Kernel > Add 3 件分の理由を登録。
4. `generic-skip-hello` の扱い決定: generic は Metal デバイスが無いため
   hello を skip するが、この pack ではデバイスがある。variant は同一 pack 内
   置換のみなので、set から外すか recipe 側で stand down させるか上流判断が要る。
   未決定の間は hello が skip されるだけで起動は妨げられない見込み（未検証）。

## 検証

```sh
python3 packs/gpu-reims-vgpu/tools/check_pack.py --hao ~/workspace/repos/hao-patcher
python3 -m unittest discover -s packs/gpu-reims-vgpu/patches/reims-vgpu-kexts/tests
```

- 静的チェック合格。`--hao` は GPUS 未登録を警告する（上記 1 が未実施のため想定通り）。
- apply の単体テスト 4 件合格（合成 ESP/set: 順序・冪等・sha 不一致拒否・config 無し拒否）。
- Arch 実機の実 prebuilt set（`~/reims-vgpu/guest/prebuilt`、読み取りのみ）に対し
  /tmp の合成 ESP で apply を実行し、sha256 照合込みで 3 kext の配置と
  Kernel > Add 登録（MinKernel 20.0.0 / MaxKernel 空）を確認。
- **未検証**: Darwin 27 実イメージでの適用・起動（イメージ自体が未組立）、
  Graft の Darwin 27 System KC への bind、RgfxGate の bundle 配置、
  WindowServer の Metal 合成。詳細は docs/gpu-reims-vgpu.md。
