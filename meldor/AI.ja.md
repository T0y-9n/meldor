# AIエージェントからMeldorを使う

[English](AI.en.md) ・ [操作ガイド](GUIDE.ja.md)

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

`bake_materials` が返す色は線形で、画素は下の行から並びます。`extensions` のビットは1がコートとその法線、2が光沢、4が鏡面反射、8が透過です。`checks["ior_range"]` が示すのは材質ごとの屈折率の最小値と最大値です。`accepted` が偽なら画像を使わず、`not_in_maps` が0以外なら元のシェーダーを残します。計算量の上限に達すると、例外の `diagnostic["reason"]` に `work_limit` が入ります。
