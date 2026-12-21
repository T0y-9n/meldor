# Meldor

## 設計から組み立てて保存

3D ビューで N キーを押し、Meldor を開きます。オブジェクトモードで設計を選んで組み立て、どれか一つの部品を選ぶと、その組み立て全体を編集できます。シーンの単位スケールは 1 にします。

Python コンソールでは次の例で船体を 45 m に伸ばせます。保存したものを別の組み立てとして読み込み、元の船体だけを最初の形に戻します。

```python
from pathlib import Path
import meldor as m

g = m.create("@hull")
p = m.preview(g, length=45)
m.apply(g, p)
print(m.inspect(g))
path = Path.home() / "hull-45.pmz"
m.save(g, path)
copy = m.open_project(path)
m.extract(path, path.with_suffix(".blend"))
m.extract(path, path.with_suffix(".glb"))
m.extract(path, path.with_suffix(".pma"))
m.restore(g, 0)
```

`m.examples()` で同梱の設計を一覧できます。`m.history(g)` で変更履歴、`m.objects(g)` で部品名を確認できます。手で直した部品が変更対象に含まれるときは、変更前に作業を止めます。

`.pma` は寸法と作り方を記録した設計です。上限は 4 MiB です。`.pmz` には設計と履歴、検査結果、編集用の .blend と GLB を収めます。別の物体や外部データを含めず、保存と取り出しには新しいファイル名を使ってください。破損の検査は作成者の本人確認には使えません。信頼できるファイルだけを開いてください。

### Windows でのビルド

Blender 5.3.1 用の Windows x64 ライブラリ、Visual Studio 2022 の C++ ツール、CMake、Python と Rust の MSVC ツールチェーンを用意します。`rustc` にパスを通し、GMP と `WITH_POLARIS_BOOLEAN=ON` を有効にして、CMake で Release の install ターゲットをビルドします。Windows 版では Rattle の Rust 方言で書いた .rt を rustc でコンパイルし、本体に静的リンクします。

インストール先の `meldor-launcher.exe` から起動します。設定先を指定する場合は `MELDOR_USER_CONFIG` などの専用環境変数を使います。ほかの OS は未検証です。
