# Meldor

## 設計から組み立てて保存

3Dビューのオブジェクトモードで「追加」から「組み立て」を選びます。部品を一つ選ぶと「オブジェクト」の「組み立て」で全体を編集できます。Nキーで開く「アイテム」でも選択中の組み立てを確認できます。シーンの単位スケールは 1 にします。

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

## 辺と頂点の面取り

メッシュを選び、「オブジェクト」の「モディファイアー」か、編集モードの「辺」から「複製を面取り」を選びます。オブジェクトモードでは全辺、編集モードでは選択した頂点、辺、面の周囲が対象です。幅は元のメッシュのローカル座標で測ります。割合を選んだ場合は百分率です。角のつなぎ方、断面、分割数、材質枠も指定できます。

```python
import bpy, meldor as m
obj = bpy.context.active_object
rounded = m.bevel_object(obj, width=0.02, segments=3, beside=True)
print(m.mesh_report(rounded))
```

番号は 0 から始まります。対象の指定には `edges=[(0, 1)]`、`points=[0]`、`face_selection=[0]` を使えます。配列から形を計算する場合は `m.bevel(vertices, faces, edges=[(0, 1)])` を使います。`report` の `clamp` は適用した幅の倍率です。`strict=False` で部分的な加工を許した場合は `skipped` も確認します。

メッシュ操作は元の形状に手を加えず、基本メッシュから新しい物体を作ります。画面では比較用に隣へ置き、Python では既定で元の位置を使います。UV は一層に対応します。モディファイアーや任意の独自属性はコピーしません。頂点グループ、シェイプキー、カラー属性、カスタム法線、折り目を持つ場合は面取りを中止します。

## 取り付け位置を保った減面

「オブジェクト」の「モディファイアー」から「減面と距離別モデル」を開きます。三角形を減らすときは「辺を縮約」を選び、残したい割合を設定します。編集モードでは「選択箇所を保護」を有効にすると、選んだ頂点や辺を優先して残せます。規則的な格子には「細分割を戻す」、平らな面には「平面内の辺を溶解」が向いています。平面の整理では材質、シーム、シャープ、UV の境界を個別に保護できます。

```python
import bpy, meldor as m
out = m.reduce_object(bpy.context.active_object, ratio=0.5, pins=[0], beside=True)
print(m.mesh_report(out)["report"])
```

頂点グループは一つまで引き継げます。配列を渡す場合は `m.reduce(vertices, faces, mode="collapse", ratio=0.5)` を使います。面数の上限を目標にする場合は `max_faces` を追加します。保護を優先した結果、目標を超えることがあります。`status` が `partial` のときは `stop`、`skipped`、`face_goal_met` を確認してください。

## 形を保つ細分割と曲面の細分割

「モディファイアー」か編集モードの「辺」にある「複製を細分割」で段数と出力面数の上限を決めます。板の形を変えたくない場合は「元の形を保つ」を有効にします。丸める場合は、境界や UV の扱いを選び、必要に応じて極限曲面に合わせます。

```python
import bpy, meldor as m
out = m.subdivide_object(bpy.context.active_object, levels=2, max_faces=20000, beside=True)
print(m.mesh_report(out))
```

`simple=True` で形を保ちます。配列から計算する場合は `m.refine(vertices, faces, levels=2)` を使います。辺の折り目は `creases=[(0, 1, 0.8)]`、頂点の折り目は `corners=[(0, 1.0)]` のように指定します。元の面は `face_source` でたどれます。上限を超える場合は、結果を作成する前に停止します。

## 高精細モデルから法線を焼き付ける

二つの物体を同じ場所に重ねます。高精細な物体を先に、UV のある軽い物体を最後に選択し、「オブジェクト」の「ベイク」から「法線マップを焼く」を選びます。投影先の面から転写元までの距離に上限を設けると、離れた面の陰影を拾いにくくなります。上限を超えた画素がある場合は画像を作らずに止まります。

```python
from pathlib import Path
import bpy, meldor as m
low = bpy.context.active_object
high, = [o for o in bpy.context.selected_objects if o != low]
image = m.bake_object(high, low, width=512, height=512, margin=4)
m.save_normal(image, Path.home() / "detail.png")
```

画像エディターで結果を選ぶと、元の材質を変えずに確認できます。転写先の三角形ごとの法線と UV から求めた接空間の +Y 形式です。平滑化した頂点法線を基準にする描画では陰影に差が出ることがあります。UV は 0 から 1 の範囲で重ならないようにします。上限は一辺 2,048 画素、全体で 1,048,576 画素です。配列を使う場合は `m.bake_normal_map`、`m.smooth_normals`、`m.tangent_frame`、`m.to_tangent` が使えます。

## 形状をまとめて検査する

オブジェクトモードでメッシュを選び、「オブジェクト」の「クリーンアップ」から「形状検査」を実行します。結果はNキーで開く「アイテム」から再表示できます。モディファイアーを反映した状態で測ります。寸法はメートル、体積は立方メートルです。開いた縁の輪とは、面が片側にしかない辺がつながったものです。肉厚のある部品を貫く穴とは区別します。

```python
import bpy, meldor as m
report = m.audit_mesh(bpy.context.active_object)
print(report["status"], report["topology"], report["volume_m3"])
print(report["self_intersections"], report["issue_codes"])
```

自己交差の検査では頂点を共有する三角形を除きます。同一平面上での重なりは保証の対象外です。候補が多すぎる場合は未検査と表示します。体積は向きのそろった単一の閉じた形で判定できる場合だけ返します。`m.measures` では、左右対称の位置や円周上の間隔、輪郭、開口部、UV の向きも比較できます。

### Rattle への置き換えで修正した点

Blender 5.3.1 の正確ブーリアンで、頂点だけが触れた立方体の和から一方が消え、差では両方が消える問題を、Rattleへの置き換えで修正しました。辺だけが触れた場合の和も、非多様体の辺を作らず、二つの閉じた形を保ちます。

## 宇宙ステーションを距離別に軽くする

近距離用の宇宙ステーションの部品を一つ選び、「オブジェクト」の「組み立て」から「宇宙ステーションのLODを計測」を開き、距離を選びます。中距離は元の三角形数の 60% 以内、遠距離は 30% 以内を目安に、リンクで共有した部品も配置した回数だけ数えます。輪郭のずれの上限は投影高 360 画素で 1 画素、120 画素で 2 画素です。

```python
from pathlib import Path
import meldor as m
g = m.create("@station")
r = m.lod.inspect_level(g, 2)
print(r["triangles"], r["views"]["maximum_px"])
if r["passed"]:
    m.lod.export_level(g, 2, Path.home() / "station-far.pmz", revision=r["revision"])

```

近距離は 0、中距離は 1、遠距離は 2 です。結果は設計だけの .pma か編集用の形状を含む .pmz で保存できます。計測後に元の設計や部品が変わった場合は書き出しを止めます。

## 六方向から撮影して細部を確かめる

オブジェクトモードでメッシュを選び、「ビュー」の「確認用の画像を撮影」を開きます。組み立て全体、部位、座標のいずれかを選び、保存先の親フォルダーと新しいフォルダー名を指定します。部位を選んだときは、その部品だけを写すこともできます。

```python
from pathlib import Path
import meldor as m

g = m.create("@cargo_pod")
plan = m.shots.standard_plan((768, 768))
part = next(iter(m.objects(g)))
plan["shots"].append(dict(name="detail", view=(1, -2, 1), part=part, isolate=True))
images = m.shots.render(g, Path.home() / "pod-views", plan)
for image in images:
    print(image["path"], image["exposure"], image["warnings"])
```

撮影には表示中のコレクションのメッシュを使います。隠した物体は写りません。座標で狙う場合は部品名の代わりに `center_m=(0, 0, 0), width_m=2.0` のように中心と横幅をメートルで指定します。白飛びや黒つぶれが残ったときは画像ごとに警告を返します。保存済みのフォルダーには上書きしません。

## 減面で距離別モデルを作る

オブジェクトモードでメッシュを一つ選び、「モディファイアー」の「減面と距離別モデル」で方法を「距離別モデル（LOD）」にします。中景と遠景で残す三角形の割合を指定します。近景には元の形を使い、中景と遠景は同じ元の形から別々に作ります。新しい二つは元と同じ位置に非表示で追加されます。アウトライナーで一つずつ表示して見比べてください。レンダーへの表示も初めはオフです。

```python
import bpy
import meldor as m

levels = m.reduce_object(bpy.context.active_object, mode="lod",
                         medium=0.60, far=0.30)
for key in ("medium", "far"):
    level = levels[key]
    print(key, level["triangles"], level["views"]["maximum_px"], level["passed"])
```

六方向それぞれで元の形の長辺を中景で360画素、遠景で120画素に合わせます。輪郭のずれが中景で1画素、遠景で2画素以内に収まり、見える穴と独立した領域の数が変わらず、三角形の上限を守れた候補を合格とします。未達の候補も確認用に残ります。`passed` と `views` で判定と各方向の実測値を確認できます。

対象は三角形換算で65,536枚までの静的なメッシュです。UVマップは一つまでです。リグやシェイプキーのあるメッシュには使えません。モディファイアーはコピーに適用してから使います。距離に応じて表示を切り替える処理はゲーム側で設定してください。

## UV展開と配置を確認する

オブジェクトモードでメッシュを選び、「オブジェクト」の「UV」から「UV展開・配置」を開きます。元の切れ目を使うか、足りない切れ目を補うか、自動で決めるかを選べます。画像の幅と高さを指定すると、島の間隔を画素単位で調整できます。元のメッシュはそのまま残ります。

```python
from pathlib import Path
import bpy
import meldor as m

copy, result = m.uv_object(bpy.context.active_object, seam_mode="auto",
                           texture=(1024, 1024), margin_px=8)
print(result["status"], result["report"], result["warnings"])
if result["status"] == "done":
    images = m.uv_review(copy, Path.home() / "uv-review")
    print(images["uv_layout"], images["uv_grid"])
```

配置だけを変える場合は `mode="pack"` を指定します。頂点と面の配列から直接計算するには `m.pack_uv(vertices, faces)` を使います。`status` が `partial` のときは、未配置の島や伸び、重なりなどを `islands`、`warnings`、`report` で確認してから使ってください。

「UV検品」で新しい保存先を指定すると、UVの配置図と、格子を貼ったモデルの画像ができます。焼き付けた接空間法線を指定すると、同じ角度からの比較画像も加わります。スクリプトでは `uv_review` に `normal_image` を渡します。Y成分が上向きのRGBまたはRGBAのPNGか、非カラーに設定した読み込み済み画像を使います。法線の確認には、UVを0から1の範囲に収めてください。保存済みのフォルダーは上書きしません。

## メッシュを編集する

オブジェクトモードまたは編集モードで F3 を押し、「Meldor 基本編集」を開きます。移動、回転、拡縮、押し出し、削除、溶解、結合、分離、インセット、ループカット、ナイフ、ブリッジを選べます。結果は元と同じ位置の独立したメッシュです。アウトライナーで片方を隠すと見比べられます。

オブジェクトモードで一辺1の立方体を選び、上面を1だけ押し出す例です。座標と方向は物体に対する値で、角度はラジアンです。

```python
import bpy
import meldor as m

source = bpy.context.active_object
top = max(source.data.polygons, key=lambda f: f.center.z)
result, other, report = m.edit_object(source, "extrude_region",
                                      selected_faces=(top.index,),
                                      offset=(0, 0, 1))
print(report["status"], report["after"], report["uv_repair_faces"])
```

`vertices`、`edges`、`selected_faces` をすべて省略すると、今の選択を使います。一つでも指定すると、明示した選択だけを使います。辺は両端の頂点番号で指定します。配列を直接渡すときは `m.edit_mesh(positions, faces, operation="move", vertices=(0,), offset=(1, 0, 0))` を使います。

`other` には別の物体に分離した部分が入ります。その他の操作では `None` です。`vertex_source` と `face_source` で元の要素を、`selection` で新しい選択をたどれます。固定頂点などを除外した場合には `partial` と理由が返ります。ナイフの可視判定は切り口の中点を使います。

基本編集が扱うUVマップは1枚です。シームやシャープ辺、シェイプキー、頂点グループなどを引き継げない場合は止まります。押し出した側面やブリッジで新しい面のUVがつぶれた場合は、`uv_repair_faces` に面番号が入ります。テクスチャを使う前に「Meldor UV展開・配置」で展開し、格子で確認してください。

### インセットの折り返し

Blender 5.3.1 で一辺1の立方体の上面を均等に0.6だけ内側へ寄せると、周囲の4面で辺が交差しました。0.5では内側の頂点が重なります。Meldor の Rattle 版ではどちらも既定で止めて元の形を残し、0.49では編集できることを確認しました。この値は一辺1の正方形での結果です。

## 見える大きさで面数を決める

オブジェクトモードで「減面と距離別モデル」を開き、「自動（画面の誤差）」を選びます。ゲーム画面で物体の長い辺が占める画素数を入力してください。たとえば近景720、中景360、遠景120です。許容誤差1なら、六方向の輪郭と表面の測定点で1画素以内に収まり、穴と領域の数が変わらない候補を探します。

UVは指定解像度でのずれ、法線は角度で比べます。各方向で測定点の9割以上が対応し、誤差の小さい順に95％までが指定値に収まることを確かめます。比較画像は必要なものだけ選びます。ベースカラーはRGBの差の二乗平均平方根、粗さ、金属度、環境遮蔽は赤成分の差を使い、各測定点で上限を確認します。UVは1枚、画像はその0から1の範囲が対象です。法線の焼き付けを選ぶと、画像を使って復元した法線も調べます。画像はファイルに同梱し、材質への接続は変更しません。

元のメッシュはそのままで、合格したコピーは同じ位置で非表示になります。合格候補がなければ元だけを残します。静的なメッシュで上限は65,536三角形です。限られた試行と測定点を使うため、あらゆる角度での一致や理論上最小の面数を保証するものではありません。

```python
import bpy
import meldor as m

print(m.arc_segments(360, error_px=1))
result = m.auto_reduce(bpy.context.active_object, pixels=360, error_px=1)
print(result["passed"], result["triangles"], result["trials"])
```

真円や円弧の等分割数は直接求められます。直径360画素なら30辺で最大約0.986画素、29辺では約1.055画素ずれます。円弧は `arc_deg`、分割数の倍数は `multiple` で指定できます。

### 減面率を手で探す手間を減らす

Blender 5.3.1 の減面で残す割合を少しずつ下げるときは、その都度、輪郭や穴が崩れていないかを見比べます。Meldor では画面で許せるずれを決めておけば、この比較と候補の選び直しを一度に任せられます。

貨物容器の例では、元の380三角形から毎回作り直し、各距離で7候補を試しました。表面の測定点は片方向につき最大768点です。

| 見える大きさ | 許容するずれ | 採用した三角形数 |
| --- | --- | --- |
| 近景 720画素 | 1画素 | 350 |
| 中景 360画素 | 1画素 | 332 |
| 遠景 120画素 | 2画素 | 178 |

中景で326枚にした候補は輪郭のずれが大きいため外しました。別のリングでは、360画素で1画素までのずれを許し、色、粗さ、金属度、環境遮蔽の4項目に同じ試験用のグラデーションを使い、672枚から534枚になりました。結果は形と条件によって変わります。候補ごとに形を計算して測るため、処理時間は試行回数にも左右されます。

## 閉じた形を四角面で組み直す

オブジェクトモードで閉じたメッシュを選び、「オブジェクト」の「複製をリメッシュ」を開きます。ボクセル幅は格子の一辺の長さです。細い部分や穴が消えるときは小さくします。近くの部品をつなげたくないときは「部品ごとに処理」を使います。面数を減らすだけなら「減面と距離別モデル」を選んでください。

元と同じ位置に編集できるコピーができます。元を一時的に隠すと形を確認できます。面ごとの整数属性 `source_face` には元の面番号が残ります。材質の境目を確認し、コピーのUVは展開し直してください。基礎メッシュを使うので、モディファイア、シェイプキー、頂点グループ、カラー属性、カスタム法線はコピーに移りません。

```python
import bpy
import meldor as m

source = bpy.context.active_object
copy, report = m.remesh_object(source, voxel=0.1, separate_parts=True)
print(report["status"], report["volume_change"], report["lost_parts"])
print(report["genus_before"], report["genus_after"])
```

ボクセル幅と計測距離の単位はメートルです。配列を渡す場合は `m.remesh(vertices, faces, voxel=0.1)` を使います。形状保持を有効にすると、必要に応じて格子を細かくして再計算します。上限に収まらなければ処理を止めます。形状保持を切ったときの `partial` は、穴や部品が消えたり、面が一つも残らなかったりした場合にも返ります。部分結果や融合した部品を確認する間は、元のメッシュが選ばれたままです。

頂点と面は各25万、1面は128頂点、面を構成する頂点の延べ数は100万までです。格子点数は最大6,400万、推定作業量は最大20億バイトです。計算量や通信量によってはそれより前に止まります。表面間の距離は標本から求めた値です。部品同士の交差は別途確認してください。

## 操作の説明とエラーを日英で読む

プリファレンスの「インターフェイス」で言語を日本語または英語に設定します。日本語で使うときはインターフェイスとツールチップの翻訳を有効にしてください。保存済みの設計、部品名、スクリプトの操作名は言語を切り替えても変わりません。

## 面積と角度で陰影を整える

「オブジェクト」か編集モードの「メッシュ」の「ノーマル」から「複製に重み付き法線を設定」を開きます。平らな板の反射を優先するときは面積、頂点に集まる角の開きで決めたいときは内角を選びます。両方を使うときは「面積 × 内角」です。重みの目盛りは50が中立です。

編集モードでは、選んだ面だけを変更できます。周囲の面も計算に使い、選択外の法線を残します。平面シェーディングの面とシャープに指定した境界は設定に従います。法線が既に同じ向きなら見た目は変わりません。

```python
import bpy
import meldor as m

copy, result = m.weighted_object(
    bpy.context.active_object, mode="area_angle",
    blender_weight=50, keep_sharp=True, beside=True)
print(result["status"], result["report"]["seams"], result["undefined_corners"])
```

`partial` のとき、法線を求められない角には元の値を残します。シェイプキーのあるメッシュは編集モードを抜けてから実行してください。座標はメッシュのローカル座標です。配列には `m.weighted_normals(vertices, faces, mode="angle")` を使います。頂点25万、面12万5千、全体で40万角、1面4,096角までで、入力の通信量にも上限があります。

## 複数の編集を一度に実行する

スクリプトで一連の操作を渡すと、最後の形だけが編集可能なコピーになります。最初に選択範囲を指定しなければ現在の選択を使います。2手目からは `selection="previous"` で直前の選択を引き継げます。途中で失敗した場合、手順の番号は1から始まり、入力全体の不備は0になります。

```python
import bpy
import json
import meldor as m

steps = [
    dict(operation="move", selected_faces=[1], offset=[0, 0, 0.25]),
    dict(operation="move", selection="previous", offset=[0.1, 0, 0]),
]
copy, result = m.edit_object_batch(bpy.context.active_object, steps=steps)
print(result["stats"], result["steps"])
```

元メッシュに2枚以上の面が必要な例です。オブジェクトモードで一度に取り消せる形で実行するときは、上の最後の2行を `bpy.ops.object.meldor_edit_batch('EXEC_DEFAULT', True, steps_json=json.dumps(steps))` に置き換えます。配列の場合は `m.edit_mesh_batch(positions, faces, steps=steps)` を使います。いずれも一度に16手までです。

ループカットや、鏡映で面の向きが変わったときは、次に必要になった段階でつながりを調べ直します。接続表は処理が終わると破棄され、保存ファイルには入りません。

## 高精細モデルからテクスチャを焼く

オブジェクトモードで高精細の転写元を選び、軽い転写先を最後に選びます。F3で「Meldor テクスチャを焼く」を開き、上に表示される二つの名前を確かめます。接空間の法線、環境遮蔽、発光に使うカラー属性から一つを選んで焼きます。色は頂点か面の角に保存した値を使います。材質のノード全体を評価する機能はありません。

左右で模様を共有するUVは、そのまま焼くと別の面の陰影が重なります。「Meldor UV展開・配置」の「新しいUVマップ」に名前を入れると、複製に専用のマップを作れます。焼き付けの画面でその名前を選んでください。元のUVと材質は残ります。

形と面の順序が完全に一致し、ケージも反復も使わず押し出しがゼロなら、同じ面の同じ位置から転写します。形が違うときは光線で探します。細い板の裏面を拾ったら投射距離を短くします。投射の始点を自分で決めるには、転写先と同じ頂点番号と面順のケージを指定します。余白は近くの画素を延ばす方法と、縫い目をまたいで隣の面から補う方法があります。

画像は浮動小数点でファイルに同梱します。材質への接続は手動です。発光色の正規化を使ったときは、表示された復元倍率をRGBに掛けると元の明るさに戻ります。画像の「要確認」は採用を保留する印です。余白で穴が埋まって見えても、届かなかった光線の記録は消えません。検査しきれなかった場合も同じです。

```python
import bpy
import meldor as m

high = bpy.data.objects["Source"]
low = bpy.data.objects["Target"]
copy, layout = m.uv_object(low, new_uv="Bake", texture=(512, 512))
if layout["status"] == "done":
    image, result = m.bake_texture_object(high, copy, uv_map="Bake", margin=4)
    report = result["report"]
    if not result["accepted"]:
        print(result["issues"], report["first_collapsed_face"])
        if report["first_miss"] is not None:
            y, x = divmod(report["first_miss"], result["width"])
            print(x, y)
```

面番号は0から数え、画像の原点は左下です。投射距離と反復の移動量はメートルで指定します。配列を使う場合は `m.bake_texture(low, high)` と転写先を先に渡します。繰り返す部品には `repeat_offsets`、左右につなぐ余白には `wrap_u=True` を使います。`m.fit_bake_band(mesh, faces, v0=0.2, v1=0.4)` は指定面を帯状の模様に合わせ、UVと伸びの最大値、横に反復するかどうかを返します。

この版では各メッシュの頂点と角がそれぞれ65,536個まで、1面は32角までです。画像の各辺は2,048画素まで、合計は1,048,576画素までです。光線数や面の密度によっては、その範囲内でも計算を打ち切ります。

## 書き出したGLBを検査する

「ファイル」から「Meldor GLBを読み戻して検査」を選びます。通常のモデルでは「部品別に検査」を使います。扉と船体のように異なる部品を互いに比べることはありません。ファイルも作業中のシーンも変更しません。

同じ物の近景と遠景を比べる場合は「ノード名を指定」で `["原形", "近景", "遠景"]` のように入力します。英数字の名前も使えます。先頭が比較の基準です。ファイル順を使う場合は、メッシュノードの並びが意図した順番と一致することを確かめてください。

画面に収まる誤差でも、部品の寸法が変わることがあります。中心と寸法の許容差は既定で1 mmです。結果の差はglTFの世界座標で、軸の順番はX、Y、Zです。接線を比較できないときは、つぶれたUVがある材質、組番号、プリミティブ内で最初に該当した三角形の番号と面数を確認します。番号は0から始まります。

```python
from pathlib import Path
import meldor

report = meldor.check_glb(Path("parts.glb").read_bytes(), compare_levels=False)
for part in report["levels"]:
    print(part["name"], part["collapsed_uv"])
```

`status` が `done` のときに指定した検査を通過しています。`unchecked` は未確認、`invalid` は読み取り失敗です。`problems` では判明した問題と未確認の両方を見てください。画像はPNGとJPEGのヘッダーを調べます。画像全体の復号、動き、ゲームでの切り替えは別に確認してください。上塗りと発光強度の拡張は数値だけの設定に対応します。

## 鏡映、配列、厚み付け、辺の分離

オブジェクトモードでメッシュを選択し、「オブジェクト」から「モディファイアー」を開きます。結果は別のメッシュです。元の物体を残したまま、生成した面を編集できます。

鏡映では、反転する軸と中心にする物体を選べます。片側を切り取ってから合わせる場合は、残す側と結合距離を確認してください。配列の間隔は部品の幅に対する割合や移動量で指定できます。基準の物体を回せば円周に沿って並べられます。厚み付けでは縁を塞ぐかどうかを選べます。辺の分離には角度とシャープの印を使えます。

```python
import bpy
import meldor as m

part = bpy.context.active_object
result, info = m.array_object(part, count=4, relative=(1.1, 0, 0))
print(info["mesh"]["face_sources"])
```

`face_sources` の各要素は、生成した面に対応する元の面番号です。先頭は0です。`closed` は各辺が2回使われていることを示します。面の向きや食い込みは別に点検してください。

UVは4組まで扱えます。モディファイアーやシェイプキー、カスタム法線などを保てないときは、元を変更せずに止まります。

## メッシュを点検して直す

オブジェクトモードで対象を選び、「オブジェクト」の「クリーンアップ」から「メッシュを点検」を選びます。穴の数、向きがそろわない辺、面積のない面、孤立した頂点などを確認できます。開口部が必要な部品は、穴の位置と用途を先に確かめてください。

「複製をクリーンアップ」では、距離による結合、孤立頂点の削除、縮退した形の整理、穴埋め、法線の再計算、平らでない面の分割、凹面の分割を選べます。距離は物体のローカル座標で指定します。位置を残して結合する場合、候補が同じ距離にあるときは頂点番号の小さい方を優先します。

```python
import bpy
import meldor as m

part = bpy.context.active_object
_, before = m.cleanup_object(part, operation="check")
print(before["check"])
copy, after = m.cleanup_object(part, operation="fill_holes", sides=4, fill_material=0)
print(after["new_faces"], after["uv_unwrap_required"])
```

この例では4辺以下の穴だけを候補にします。材質の番号は0から始まります。新しい面は元の面番号を持ちません。UVがある場合、新しい角の値は仮に (0, 0) となるため、焼き付ける前に展開してください。閉じた形でも、面同士の交差がないことまでは保証しません。

## 減面時に寸法と中心を保つ

自動減面で「寸法と中心を保つ」をオンにし、各軸の許容差をミリで指定します。回転と拡大縮小を含めて、物体を囲む箱の幅、高さ、奥行きと中心を元の形と比べます。判定にはシーンの単位倍率を使います。取り付け穴など、箱の内側にある細部の位置は別に確かめてください。

前の例の貨物容器で、遠景では幅が約16.24 mm増えていました。許容差を1 mmにすると近景350、中景332、遠景186三角形となり、GLBに書き出して読み直した後も全段で寸法と中心の差が1 mm以内に収まりました。

```python
import bpy
import meldor

result = meldor.auto_reduce(bpy.context.active_object, pixels=120, error_px=2,
                            max_samples=768, fit_mm=1.0)
if result["passed"]:
    print(result["fit"]["size_delta_mm"], result["fit"]["center_delta_mm"])
else:
    print(result["stop"], result["trials"])
```

差はBlenderの世界座標のX、Y、Z順で、正の寸法差は元より大きいことを表します。候補ごとの記録にも、測定した場合は `fit` が入ります。許容差を省略すると画面と表面の検査だけを使います。

## シーンの切り替えとUV展開を修正

スクリプトから複数のシーンをGLBに書き出すときは、各シーンで選択されている物体が対象です。現在のシーンだけに絞るには、書き出し時に `use_active_scene=True` を指定します。

Blender 5.3.1では、シーンとビューレイヤーを一時指定した状態で別のシーンへ移ると、元のレイヤーが残り、書き出し中に異常終了することがありました。Meldorは指定のレイヤーが現在のシーンに属することを確認します。別のシーンのレイヤーなら、切り替え先のレイヤーを使います。同名のレイヤーも区別します。

UVの切れ目を補う処理で分割が進まないときは、元の切れ目に戻し、鋭い辺から一度だけ切り直します。計算量の上限は変わりません。たとえば機械部品で `hard_angle=35` を試し、UVの島の数、余白、占有率を確認してください。180度ではこの再試行を行いません。

## 材質を4枚の画像に焼き付ける

オブジェクトモードでメッシュを選び、「オブジェクト」の「ベイク」から「材質を焼き付ける」を選びます。UVマップの欄を空にすると現在のマップを使います。幅と高さはそれぞれ1〜1,024画素、余白は0〜64画素です。UVは0〜1の範囲に収めます。画像ノードで座標を指定しなければ、レンダー用のUVが読み取り元になります。

検査に通ると、基本色、粗さと金属度、法線、発光の4枚をファイルに同梱します。粗さは緑、金属度は青のチャンネルに入ります。法線は接空間のプラスYです。発光の最大成分が1を超える場合は、画像とは別に復元倍率を記録します。

「複製に画像を接続」を選ぶと、元の位置に独立したメッシュを作ります。元の物体と重なって見えないように、複製はビューポートとレンダーの両方で非表示になります。アウトライナーで複製を表示し、元の物体を隠して比較できます。GLBに出す際は複製を表示して選び、対象を選択物に絞ります。

```python
import bpy
import meldor as m

obj = bpy.context.active_object
copy, images, result = m.bake_material_copy(obj, width=512, height=512, margin=8)
print(copy.name, result["emission_scale"])
print(list(zip(result["material_slots"], result["checks"]["material_pixels"])))
```

`bake_material_object` は画像と結果を返し、材質を付け替えません。両方の操作とも失敗時は作成途中の画像を残しません。拒否の理由は例外の本文と、検査で得た `report` で確認できます。配列から調べる場合は `bake_materials(mesh, graphs, face_material)` を使います。`status` が `done` でも、採用できるのは `accepted` が真のときです。`checks` にUVの重なり、各材質の最終画素数、焼けなかった材質の番号、法線の反転や継ぎ目の差が入ります。画素数には余白を含めません。模様の細かさは抜き取りで調べます。

対象はプリンシプルBSDFを一つ使う材質です。座標変換、ノイズ、ボロノイ、れんが、カラーランプ、値の範囲変換、混合、HSV分離、数式、バンプの一部の設定を読めます。画像テクスチャと法線マップの使い方は次の節にまとめました。変位とボリュームは対象外です。画像への焼き付けは評価後の形状を使います。複製にはモディファイアーやシェイプキーのない静止メッシュを使います。透過や独自の屈折率がある場合は4枚で再現できないため、複製を作りません。

メッシュの頂点と面の角はそれぞれ65,536個まで、1面は32角までです。材質は128個まで、ノードは1材質128個、全体で2,048個までです。計算量が上限に達したときやUVの検査が終わらないときは、対象を分けてください。

## 画像を別のUVに焼き直す

元のUVをレンダー用に残し、焼き先のUVをもう一つ作ります。「材質を焼き付ける」で焼き先を指定し、「複製に画像を接続」を選びます。元の画像とメッシュを残したまま、複製で結果を確認できます。

画像のカラー出力は基本色か発光色に接続します。粗さや金属度にはグレーの画像を使うか、「カラー分離」をRGBにして成分を一つ選びます。凹凸は接空間の法線マップで緑がプラスYのものに対応します。画像と法線マップに同じ元UVを指定してください。上塗りの重み、粗さ、屈折率、色には固定値を使えます。

画像は平面投影で、補間はリニアか最近傍です。リピート、延長、クリップ、ミラーに対応します。元画像は128枚まで、各辺は8,192画素まで、合計は16,777,216画素までです。同じ画像を複数の材質から参照しても1枚と数えます。UVは焼き先を含めて4層までです。別のファイルにある画像は先に読み込むか、作業ファイルに同梱してください。

元UVの面積がゼロだと法線の向きが分かりません。表示された面番号のUVを直してからやり直してください。面番号は0から始まります。色だけを読む面は一点でも処理できます。焼き先の面はすべて、面積があり、ほかの面と重ならないようにします。

配列で作業するときは `bake_materials` に `images` と `bindings` を渡します。画像の `pixels` は下の行から順に並べた線形RGBAです。次の例は、2番目のUVから基本色と法線を読み、先頭のUVに焼きます。

```python
bindings = [{
    "base_color": {"image": 0, "uv_set": 1},
    "normal": {"image": 1, "uv_set": 1, "strength": 0.8},
}]
result = m.bake_materials(mesh, graphs, face_material, uv_set=0,
                          images=images, bindings=bindings)
```

`bindings` は材質ごとに一つ用意します。画像をつなぐ入力は末尾のプリンシプルBSDFの `inputs` から外してください。

## 標準メニューから操作する

F3で検索するときは従来の操作名も使えます。メニューでは「複製を面取り」のように、元の形が残る操作を区別できます。編集モードでの減面は「メッシュ」の「クリーンアップ」にあります。

組み立ての追加は「追加」、寸法と履歴は「オブジェクト」にあります。撮影は「ビュー」、GLBの検査は「ファイル」から開きます。Nキーで開く「アイテム」には選択中の組み立てと直近の結果が出ます。

画面を使わずに作業するときは[AI向けの使い方](AI.ja.md)に実行例があります。
