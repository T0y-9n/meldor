# AIエージェントからMeldorを使う

[English](AI.en.md) ・ [操作ガイド](GUIDE.ja.md)

## ベジェ曲線を NURBS に変換する

ベジェ曲線を選択し、スプラインのタイプを NURBS に変更します。全スプラインを変換する場合、制御点が合計4,096点以上あり、追加で引き継ぐ点属性が半径と傾きだけなら、変換先に座標と属性を直接書き込みます。部分選択や独自の点属性がある場合は標準の処理を使います。新しい操作は必要ありません。

変換前に複製を保存し、変換後は点数、位置、半径、傾きと再サンプリングした形を比較します。変換済みの NURBS ではベジェ用の取っ手種別を比較対象から外します。未変換のベジェ曲線では左右の取っ手種別も確認します。

## 変位で形が崩れないか調べる

オブジェクトモードで静止メッシュを選びます。ディスプレイスが一つあればその設定を、モディファイアーがなければ各面の材質出力につないだ変位を使います。次の例は、まず形状を調べ、材質の凹凸が粗い場合だけ細分割を許します。複製はまだ作りません。

```python
import bpy
import meldor

source = bpy.context.active_object
info = meldor.inspect_displacement(source)
options = {"detail_tolerance": 0.005}
if info["source"] == "material" and info["checks"]["worst_detail"] > 0.005:
    options["max_levels"] = 4

_, preview = meldor.displace_object(source, dry_run=True, **options)
report = preview["report"]
check = report["displacement_check"]
print(report["steps"], report["stop"])
print(check["status"], check["checks"], check["intersection"])
```

最初の `inspect_displacement` は数値だけを返します。`displace_object` に `dry_run=True` を渡すと、実際のメッシュと同じ精度で三角形のつぶれと交差も調べます。`checked` は実施した検査を通った状態です。`issues` のときは `checks` の反転数や継ぎ目のずれ、`intersection` の交差数を読みます。`not_checked` は交差の検査を完了できなかった状態です。

次の例で、確認できたものだけを横に並べます。APIは元の選択を保ちます。複製の `meldor_report` に元の名前と検査結果がJSONで残ります。

```python
if check["status"] == "checked":
    copy, result = meldor.displace_object(source, beside=True, **options)
    print(copy.name, result["report"]["changed"])
```

辺の途中の最大のずれは `worst_detail`、その辺の頂点番号は `coarse_edge` です。継ぎ目には `worst_seam` と `seam_vertex` を使います。距離はローカル単位で、番号は0から始まります。細分割後の面から元の面へ戻るには `result["face_source"]` を使います。

### 物体を作らずに強さと面数を試す

一枚の板で二つの設定を試します。最初は左側の頂点だけを右に動かす例です。次はUVの横座標を2乗した高さで板を曲げます。

```python
from meldor import displace_material, displace_modifier

panel = {
    "positions": [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
    "faces": [(0, 1, 2, 3)],
    "uvs": [[(0, 0), (1, 0), (1, 1), (0, 1)]],
}
trial = displace_modifier(
    panel, direction="x", strength=3.0, weights=[1, 0, 0, 1], adjust=True
)
print(trial["before"]["flipped_faces"], trial["factor"], trial["checks"]["passed"])

nodes = [
    {"kind": "texcoord"},
    {"kind": "separate_xyz", "inputs": {0: {"link": (0, 2)}}},
    {"kind": "math_full", "params": [2, 0],
     "inputs": {0: {"link": (1, 0)}, 1: {"link": (1, 0)}}},
]
surface = {"nodes": nodes, "height": {"link": (2, 0)}, "midlevel": 0}
curve = displace_material(panel, [surface], max_levels=4, detail_tolerance=0.005)
print(curve["levels"], [step["worst_detail"] for step in curve["steps"]])
```

最初の例では面が1枚反転するので、`adjust=True` で強さの倍率を最大10回探し直します。この例では倍率が0.666015625になります。次の例では最大のずれが0.25、0.0625、0.015625、0.00390625と減り、3段目で許容差に収まります。面数や計算量の上限で止まった場合は `stop` が `face_limit` か `work_limit` になります。

複数の材質は `face_material` で各面に材質番号を指定します。画像の高さには `{"image": 0, "channel": "red"}` のように書き、`images` に幅 `width`、高さ `height`、左下から行順に並べたリニアRGBAの `pixels` を渡します。接線空間のベクトル変位にはUVのある三角形か四角形が必要です。

数値だけを扱う二つの関数は三角形同士の交差を検査しません。辺で測るのは内部の5点です。面の内部だけにある起伏は別途確認してください。交差検査は頂点を共有する三角形を除き、同じ平面の重なりを見落とす場合があります。

## 辺から立体を作る前に調べる

オブジェクトモードで面のないメッシュを選びます。次の例は、検査結果と半径の候補を返します。シーンには何も足しません。

```python
import bpy
from meldor import skin_object

source = bpy.context.active_object
_, preview = skin_object(source, dry_run=True)
report = preview["report"]
print(report["skin_check"])
print(report["recommended_radii"])
```

`skin_check.status` が `checked` なら検査を通っています。`issues` なら折れ込み、垂直の判定、面のつぶれ、交差を調べてください。`incomplete` は検査を終えられなかった状態です。三角形の検査では頂点を共有する組は数えません。同一平面の重なりも見落とすことがあります。

補正を許可するときは次のように続けます。折れ込みがあれば、元の半径と変更後の半径、倍率を頂点番号とともに確認できます。検査に通らない場合は作成を止めます。

```python
copy, result = skin_object(source, fit_radius=True, beside=True)
print(result["report"]["applied_radii"])
```

`beside` の初期値は `False` です。`True` にすると複製をワールドX方向にずらします。移動量は `offset_x` に残ります。複製の `meldor_report` はJSON文字列です。頂点属性の `skin_vertex_source` と `skin_edge_source` は元の頂点番号か辺番号を記録し、該当しない側には −1 が入ります。

形状の配列だけが必要なら、座標、辺、各点の半径の組を渡します。次の例は16頂点、14面になります。

```python
from meldor import skin

result = skin(
    [(0, 0, 0), (1, 0, 0)],
    [(0, 1)],
    [(0.25, 0.25)] * 2,
)
print(len(result["positions"]), len(result["corners"]) // 4)
```

`roots` を省くと、各列の端のうち頂点番号が小さい方から始めます。指定する場合は頂点ごとに真偽値を渡し、各列の片方の端だけを真にします。分岐、閉路、根の位置などで計算が止まるときは `SkinError.reason` と `vertex` で原因と頂点を確認できます。

入力は10万点、10万辺まで、出力は20万頂点までです。`max_vertices` で出力をさらに制限できます。配列版の `checks.passed` が示すのは断面の順序と向きです。面の交差は `skin_object` で調べます。

## 枠を作り、太さとUVを確認する

オブジェクトモードで、面のあるメッシュをアクティブにします。次の例は開いた縁も囲い、交差したときの太さの調整と、複製へのUV展開を許可します。元のメッシュと選択は変わりません。

```python
import bpy
from meldor import wireframe_object

frame, result = wireframe_object(
    bpy.context.active_object, thickness=0.02, boundary=True,
    fit_thickness=True, frame_uv=True,
)
report = result["report"]
check = report["frame_check"]
print(frame.name, report["requested_thickness"], report["applied_thickness"])
print(check["status"], check["intersection"])
print(report["frame_uv"]["name"], report["frame_uv"]["overlaps"])
```

`result["status"]` は生成の成否を示します。形を採用する前に `frame_check` も確認します。`checked` は対象の検査を通過、`issues` は交差や角の突出などの検出、`incomplete` は交差の未確認です。頂点を共有する三角形の組は調べません。同じ平面上の重なりは検出できない場合があります。

`requested_check` は指定時の結果、`attempts` は太さを変えて試した記録です。`fit_thickness` の既定値は `False` です。候補があれば `recommended_thickness` で確認でき、許可した場合だけ採用されます。

`inherited_uv_collapsed` は引き継いだレンダー用UVで面積が0の三角形の数です。元のUVがなければ `None` です。`frame_uv=True` で新しいUVと必要な切れ目を複製に作ります。展開できない場合は複製を残さずに止まります。名前が重複すると番号が付くので、結果の `name` を使ってください。

シーンに追加する前に、頂点と面の配列だけで調べることもできます。面の頂点番号は0から数えます。配列版の `checks` は辺の重なりや角の突出を調べます。三角形どうしの交差の検査とUV展開はオブジェクト版で行います。

```python
from meldor import wireframe

vertices = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
result = wireframe(vertices, [(0, 1, 2, 3)], thickness=0.02, boundary=True)
print(len(result["faces"]), result["checks"]["overlapping_edges"])
```

## 動作を切り替えたときの指を確認する

`meldor.retarget_action(source, target, inspect_only=True)` が返す報告で、`fingers` が真なら指の動きも移します。`finger_rest_count` が30なら、指のない動作を移すときに移動先の指を基準姿勢に戻すキーを付けます。別の動作で手を握ってから新しい動作に切り替えて確認してください。指を別に制御する場合は、確認時と作成時の両方で `rest_fingers=False` を渡します。

## 動作から重みの調整案を調べる

人型の骨格にアクションを1本割り当て、NLAのストリップをミュートします。オブジェクトモードで素体を選び、まず複製を作らずに調べます。

```python
import bpy
import meldor

body = bpy.context.active_object
options = dict(samples=24, protected=(), exclude=())
_, plan = meldor.refine_skin_motion(body, inspect_only=True, **options)
print(plan["action"], plan["samples"], plan["verified"], len(plan["changes"]))
print(plan["before_rms"], plan["after_rms"], plan["unweighted"])
```

`protected` に固定する頂点番号、`exclude` に除外する骨の実名を渡せます。調整に使う姿勢数は2〜96です。`verified` は途中のコマも含めて検査した時点の数です。`details` には時刻、調整前、調整後の順で記録されます。各測定値はメッシュの座標系での最大の伸び、最大の縮み、全辺の伸縮の二乗平均平方根です。検査時刻は調整に使った姿勢が先に並びます。

`changes` が空なら元の重みを使います。重みのない頂点は `unweighted` に数え、ここでは補いません。案を残すときは同じ状態で `preview, report = meldor.refine_skin_motion(body, **options)` を実行します。戻り値の先頭が `None` なら複製はありません。台本からは元の表示と選択を変えません。画面で案を選んで表示するには、元の素体だけを選んだ状態で `bpy.ops.object.meldor_compare_skin_motion(preview=preview.name)` を実行します。

### 複数の動作で同じ重みを使う

例えば、歩行と階段の上り下りで同じ重みを使うときは、歩行を現在の動作にしてから次の例を実行します。表示された候補から追加する動作の名前を選び、`check_actions(["Up", "Down"])` のように渡します。現在の動作は自動で含まれます。

```python
def check_actions(names):
    actions = meldor.related_humanoid_actions(body.find_armature())
    choices = {a.name: a for a in actions[1:]}
    extra = tuple(choices[name] for name in names)
    count = 1 + len(extra)
    if count > 8:
        raise ValueError("1–8 actions / 動作は合計8本までです")
    per_action = min(options["samples"], 96 // count)
    settings = dict(options, samples=per_action, additional_actions=extra)
    _, report = meldor.refine_skin_motion(body, inspect_only=True, **settings)
    for take in report["takes"]:
        print(take["action"], take["verified"], take["before_rms"], take["after_rms"])
    return settings, report

print([a.name for a in meldor.related_humanoid_actions(body.find_armature())[1:]])
```

合計8本まで指定できます。`samples` は動作ごとの姿勢数です。上の例は各動作に同じ数を割り当て、合計が96を超えないようにします。4本なら各24姿勢、8本なら各12姿勢です。結果の `samples` は合計です。同じ時刻が複数の動作に現れるので、時刻ごとの値は各動作の `details` で確認します。案を残すときは、返された設定を `meldor.refine_skin_motion(body, **settings)` に渡してください。

選ばなかった動作も元の素体と複製で再生してください。全体の誤差が減っても、待機中の一部の辺が余計に縮むことがあります。整数コマの間にキーがあれば、その時刻も確認します。問題の辺の両端を `options["protected"]` に追加し、元の素体で同じ動作を指定して再調整します。隣の辺に影響が移ることがあるので、最後にすべての動作をもう一度比べてください。

## 確定前の案を3Dビューで見せる

Meldorの画面で船体の部品を一つ選び、Pythonコンソールから次の例を実行します。オブジェクトモードの3Dビューを開いておきます。

```python
import bpy
import meldor as m

group = m.parts.assembly(bpy.context.active_object)
proposal = m.preview(group, length=45)
result = m.review(group, proposal)
```

`RUNNING_MODAL` は比較画面が開いたことを表します。反映は利用者が決めます。ここで続けて `m.apply` を呼ぶと、確認を待たずにシーンが変わります。画面が閉じてから `m.history(group)` と `m.design(group)` を読み、結果を確認してください。古い案は作り直します。画面のない実行では `m.preview` で止めます。

## 減面案を3Dビューで開く

オブジェクトモードで静的なメッシュを一つ選び、`bpy.ops.view3d.meldor_review('INVOKE_DEFAULT', entry='reduce')` を呼びます。仕上がりの確認だけなら `entry='surface'` にします。選択した物体の複製は、利用者が「複製を作成」を押して初めてシーンに加わります。

配列で処理する場合は `m.reduce(vertices, faces, mode="collapse", ratio=0.5, normals=normals)` のように、各面の角の順で単位法線を渡せます。法線が分かれる頂点は固定されます。法線を渡した場合だけ結果に `normals` が含まれます。目標の割合と実際の三角形数は別々に報告してください。

## 船体を45 mにして検査する

次の例は同梱の船体を新しいシーンに作り、全長を45 mに変えます。変更案を計算してから反映し、設計とシーンの実物を検査します。両方が合格したときだけ、設計と履歴、編集用のBlend、GLBを一つのプロジェクトに保存します。

Windows x64向けに[ビルド](GUIDE.ja.md#windows-でのビルド)したMeldorのPythonを使います。次のコードを `build_hull.py` として保存してください。

```python
import json
import sys
from pathlib import Path

import bpy
import meldor as m


def build(output):
    if not m.available or bpy.context.scene.unit_settings.scale_length != 1:
        raise RuntimeError("Use a Meldor build with a scene unit scale of 1")
    if output.suffix != ".pmz" or output.exists() or not output.parent.is_dir():
        raise ValueError("Choose a new .pmz path in an existing folder")

    group = m.create("@hull")
    initial = m.history(group)["current"]
    proposal = m.preview(group, length=45)
    if proposal["blocked"]:
        raise RuntimeError(f"Protected parts: {proposal['blocked']}")
    change = m.apply(group, proposal)
    result = m.inspect(group)
    actual = result["actual"]
    if not result["design"]["valid"] or not actual["valid"] or result["modified"]:
        m.restore(group, initial)
        raise RuntimeError(f"Inspection failed: {result}")

    m.save(group, output)
    print("MELDOR_RESULT", json.dumps({
        "project": str(output),
        "revision": change["current"],
        "updated": change["changes"]["update"],
        "triangles": actual["triangles"],
        "contacts": actual["contacts"],
        "declared": actual["declared"],
    }))


build(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
```

書き込み可能な作業フォルダーで実行します。実行ファイルや台本の場所が異なる場合は、各ファイルへのパスを指定します。引数の最後は新しいファイル名です。

```powershell
.\meldor.exe --background --factory-startup --offline-mode --disable-autoexec --python-exit-code 7 --python build_hull.py -- demo.pmz
```

この例は初期設定を使った別のプロセスで動きます。すでに開いているシーンの選択状態には依存しません。

## 判定とやり直し

終了コードが0で、標準出力に `MELDOR_RESULT` で始まる行が一つあり、指定したプロジェクトが存在することを確認します。行の後半はJSONです。今回の例では履歴番号が1、変更された部品が `Skin`、三角形数が276でした。接合を指定しない単体の船体なので、接触数も宣言数も0です。

- 新しい寸法を試すときは `m.preview` の `changes` で更新・追加・削除される部品を確認します。`blocked` に名前があれば、手で直した部品に変更が及びます。部品名を報告して止めます。
- 提案後に別の操作が入ったら `m.history(group)` を読み、変更案を作り直します。計算済みの辞書を書き換えないでください。
- `actual` の `interference` は部品どうしの干渉、`missing_joints_upper_bound_m` は接触を確認できなかった接合部の距離の上限です。設計が正しくても、実際の形に問題があれば保存を止めます。
- `m.restore(group, initial)` でこの組み立ての履歴を戻せます。過去へ戻って別の変更を反映すると、その先の履歴は置き換わります。残したい版は別名で保存しておきます。
- 同じ出力先を二度指定すると、この台本は終了コード7で止まります。最初のファイルを残し、新しい名前を選んでください。

## ほかの作業を選ぶ

| 目的 | 最初に使う関数 | 確認するもの |
| --- | --- | --- |
| 既存のメッシュを調べる | `m.audit_mesh(obj)` | `status`、`issue_codes`、自己交差の未検査理由 |
| 画面での大きさに合わせて減面する | `m.auto_reduce(obj, pixels=120, error_px=2)` | 判定結果と輪郭の差。必要なら寸法にも上限を指定 |
| 部品の名前を調べる | `m.objects(group)` | 設計内の部品名と実際のオブジェクト |
| 保存したGLBを調べる | `m.check_glb(path.read_bytes(), compare_levels=False)` | 部品ごとの形状、材質、検査できなかった項目 |

検査が途中で止まったときは、分かった範囲と未確認の箇所を分けて返します。形状の合格だけでは、材質の見え方やゲーム内での表示までは保証できません。

## 三灯を追加する前に陰影を確かめる

オブジェクトモードで照らしたいメッシュをアクティブにします。カメラは透視投影に設定します。シーンにカメラがなければ、対象が収まるように検査範囲を決めます。次の例は検査に合格した場合だけ、主光、補助光、背面光を新しいコレクションに作ります。

```python
import bpy
import meldor as m

obj = bpy.context.active_object
plan = m.plan_object_lights(obj, width=96, height=72)
report = plan["report"]
if report["status"] != "done" or not report["passed"]:
    raise RuntimeError(report)

result = m.apply_object_lights(obj, width=96, height=72)
print("MELDOR_LIGHTS", result["collection"].name,
      report["visible"], report["over_white"])
```

`visible` は検査した画面のうち対象が写った点の数、`over_white` は白飛びのしきい値を超えた点の数です。計算が完了しても `passed` が偽なら、光量やカメラの向きを調整して再検査します。検査の後で対象が変わることもあるため、追加時にもう一度計算します。追加を繰り返すと別の三灯が作られます。

## 配管の端面と部品のはみ出しを確かめる

MeldorのPythonコンソールかテキストエディターで実行します。この例では、長さ5の経路に四角い断面を通し、両端を閉じます。座標と間隔と部品の幅には同じ単位を使います。

```python
import meldor as m

path = {"positions": [(0, 0, 0), (0, 0, 2), (0, 0, 5)]}
profile = {"positions": [(0.2, 0, 0), (0, 0.2, 0), (-0.2, 0, 0), (0, -0.2, 0)],
           "cyclic": True}
tube = m.sweep_spline(path, profile, caps=True)
if not tube["checks"]["passed"]:
    raise ValueError(tube["checks"])
print(len(tube["positions"]), len(tube["faces"]))
print(m.fit_curve(path, step=2.0, extent=1.3)["inside"])
```

頂点は12個、面は10枚です。間隔2で始点から並べると3個目の開始位置は4です。幅が1.3あるので、最後まで収まるのは2個です。数値だけを調べるこの例はシーンを変更しません。

経路と断面がシーンにある場合は `m.sweep_curve_object(path_obj, profile_obj, caps=True)` で新しいメッシュを作れます。検査に落ちたら `ValueError` の `report` にある `splines` を確認します。`open_ends` は閉じられなかった端、`collapsed_segments` は両側の断面がつぶれた区間の数です。形状を直してから再度実行してください。

## シーン全体の圧縮コピーを作る

保存先を引数にして、MeldorのPythonから `archive_project(folder)` を呼びます。手元のファイルを開いたまま、作業中のシーンを `revision.meld` に書き出します。返り値はファイルのバイト数です。

```python
from pathlib import Path
import bpy

def archive_project(folder):
    path = Path(folder).resolve() / "revision.meld"
    if not path.parent.is_dir() or path.exists():
        raise ValueError("Choose an existing folder without revision.meld")
    result = bpy.ops.wm.save_as_mainfile(
        filepath=str(path), copy=True, compress=True, meld_compression='MAXIMUM')
    if 'FINISHED' not in result or not path.is_file():
        raise RuntimeError("Project copy failed")
    return path.stat().st_size
```

作業中の頻繁な保存には `FAST`、標準の強さには `HIGH`、容量を優先する場合には `MAXIMUM` を使います。シーンのデータはMeldorの形式で記録されます。Blenderへの受け渡しには出力先を `.blend` に変更し、`meld_compression` を省きます。外部参照は別に管理してください。

## 造形台本を検査してから反映する

ローカルシーンで単位の倍率を1にし、オブジェクトモードで実行します。台本の長さはUTF-8で256 KiB、行数は4,096行、部品は128個までです。画面で一度に扱えるのは262,144頂点と1,048,576面コーナーまでです。

```python
import bpy
import meldor as m

source = """cube plate size=1
scale plate 0.12 0.02 0.08
bevel plate width=0.004 segments=3
check plate
"""
preview = m.command_preview(source)
line = next(s for s in preview["report"].splitlines() if s.startswith("check "))
fields = dict(item.split("=", 1) for item in line.split()[3:])
if fields["closed"] != "true" or fields["nonmanifold_edges"] != "0":
    raise ValueError(line)

group = m.create_recipe(source, label="Plate")
m.append_command(group, "move plate 0 0 0.1")
previous = m.recipe_text(group)
m.replace_recipe(group, previous.replace("width=0.004", "width=0.002"))
```

`command_preview` は形状と行ごとの報告を返し、シーンを変更しません。`check` では穴の有無や非多様体の辺、境界、面数を確認できます。用途に応じて許容する値を決めてください。`append_command` に `check plate` を渡すと、台本の履歴を変えずに報告を返します。台本が表す形を調べる操作です。手作業後のメッシュはシーン側でも検査してください。

保存後は `bpy.data.collections` から対象を取得し直し、`recipe_text` で台本を読みます。変更先の部品に手作業の変更があれば、上書きを避けるために更新を中止します。別の台本に同名の部品があっても独立しています。

### 開いている画面で再生する

利用者が再生を選んだときにメインスレッドで呼びます。次の例は別のコレクションに造形します。テキストはMeldorのメモリ上に置きます。

```python
draft = bpy.data.texts.new("Plate.pol")
draft.from_string(source)
result = bpy.ops.text.meldor_play('EXEC_DEFAULT', text_name=draft.name, interval=0.6)
if 'FINISHED' not in result:
    raise RuntimeError("Playback did not start")
```

`FINISHED` は再生を開始したという意味です。最後まで処理したことは完成したコレクションの台本と検査結果で確かめてください。再生を止めるには `bpy.ops.wm.meldor_stop_script()` を使います。

画面なしで動かす場合は `meldor-command.exe` にUTF-8の台本を標準入力またはファイルで渡します。終了値は成功が0、造形の拒否が1、構文や入力の誤りが2、ファイルの読み書きや出力先の問題が3です。行ごとの `passed` は形状の判定です。終了値が0でも、形状を採用する前に各行の判定と `check` を確認します。

## 辺を細分割して印の引き継ぎを確かめる

頂点番号は0から数えます。辺は両端の頂点番号で指定します。以下の例では、長さ3の辺にシームを付け、2点を加えて3本に分割します。シーンは変わりません。

```python
import meldor as m

points = [(0, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0)]
faces = [(0, 1, 2, 3)]
path = m.select_mesh(points, faces, operation="shortest_path", start=0, end=1)
assert path["selection"]["edges"] == [(0, 1)]
assert abs(path["length"] - 3.0) < 1e-9

marks = m.mark_mesh(points, faces, operation="mark", kind=0,
                    edges=path["selection"]["edges"])
assert marks["changed"] == 1
result = m.edit_mesh(points, faces, operation="subdivide_edges",
                     edges=marks["seams"], seams=marks["seams"], cuts=2)
assert result["status"] == "done" and not result["warnings"]
assert len(result["mesh"]["seams"]) == 3
assert len(result["mesh"]["positions"]) == 6
```

`select_mesh` の `selection` には `vertices`、`edges`、`faces` が入ります。`mark_mesh` で指定する `kind` はシームが0、シャープが1、クリースが2です。クリースの `value` は0から1の範囲です。UV島の境界から印を作る場合は `operation="seams_from_islands"` と `mark_seams`、`mark_sharp` を使います。既存の `seams` と `sharp` は辺の組、`creases` は両端と重みの3値で渡します。

シーンでは `select_object` が編集モードの選択を置き換えます。`mark_object` はコピーと報告、`edit_object` はコピー、分離先または `None`、報告の順で返します。座標と距離はメッシュのローカル座標系で指定し、角度にはラジアンを使います。切断後は `warnings` に22が含まれていないか確認します。22は切断面を埋められなかったことを表します。

## 焼き付ける前に材質を試す

半透明の塗装を作り、ノイズで粗さを変える例です。中央の一点で透明度を調べてから、平面全体を64画素四方の画像にします。シーンには何も追加しません。

```python
import meldor as m

uv = [(0, 0), (1, 0), (1, 1), (0, 1)]
mesh = {"positions": [(u, v, 0) for u, v in uv],
        "faces": [(0, 1, 2, 3)], "uvs": [uv]}
graph = [
    {"kind": "texcoord"},
    {"kind": "noise_full", "params": (3, 2, 1),
     "inputs": {0: {"link": (0, 0)}, 2: 0.8, 3: 1.0}},
    {"kind": "principled_full",
     "inputs": {0: (0.31, 0.21, 0.11, 1.0), 2: {"link": (1, 0)},
                3: 1.4, 4: 0.75, 17: 0.38, 20: 0.5}},
]
sample, = m.sample_material(graph, [{"generated": (0.5, 0.5, 0.5)}])
assert abs(sample["alpha"] - 0.75) < 1e-6

maps = m.bake_materials(mesh, [graph], [0], width=64, height=64,
                        margin=0, extended=True)
checks = maps["checks"]
if not maps["accepted"] or checks["not_in_maps"]:
    raise ValueError(checks)
assert {"clearcoat", "clearcoat_normal", "transmission"} <= maps.keys()
print(sample["roughness"], checks["covered"], checks["ior_range"])
```

`noise_full` のパラメーターは次元、種類、正規化の順です。この例では3次元のリッジノイズを正規化して使います。`link` の二つの番号は、先に置いたノードとその出力を表します。番号は0から始まります。`principled_full` では2が粗さ、3が屈折率、4がアルファ、17が透過、20がコートの強さです。

`sample_material` は一度に1〜4,096点を扱います。点ごとに位置、UV、生成座標、法線などを指定できます。必要な座標は明示してください。たとえば生成座標を省略すると原点になります。選択中の材質を使う場合は `m.graph_for_material(material, uv_map="UVMap", render_uv="UVMap", extended=True)` に実際のUV名を渡します。

メッシュを参照するノードには `geometry`、`ambient_occlusion`、`bevel` があります。`geometry` の出力番号は、位置、法線、接線、面法線、入射方向、面内座標、裏面、尖り具合、島ごとの乱数の順で0から8です。AOの `params` はサンプル数、内側、ローカルのみの順です。ベベルではサンプル数だけを指定します。

`bake_materials(..., extended=True, ray_passes=4)` は各画素でAOとベベルの光線数を4倍にします。1から64までの整数を指定し、既定値は1です。周りの物体は検査対象に含みません。上限を超えたときは解像度か回数を下げてください。

`sample_material` は周囲のメッシュを参照できません。尖り具合は0.5、島の値は0、AOは1、未接続のベベル法線は入力面の法線になります。形状による違いは必ず焼き付けて比較してください。

`bake_materials` が返す色は線形で、画素は下の行から並びます。`extensions` のビットは1がコートとその法線、2が光沢、4が鏡面反射、8が透過です。`checks["ior_range"]` が示すのは材質ごとの屈折率の最小値と最大値です。`accepted` が偽なら画像を使わず、`not_in_maps` が0以外なら元のシェーダーを残します。計算量の上限に達すると、例外の `diagnostic["reason"]` に `work_limit` が入ります。
