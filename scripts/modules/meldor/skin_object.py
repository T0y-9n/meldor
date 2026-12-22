# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect and build an editable surface from open edges and isolated points."""

from array import array
import json
from math import dist, isfinite

import bpy

from . import generating_objects as _base
from .generating_objects import _text
from .skin import _MAX_COORD, _MAX_INPUT, _MAX_OUTPUT, skin, SkinError


_REASONS = {
    "branch": ("Three or more edges meet here. Split the branch first.",
               "3本以上の辺が集まっています。枝分かれを分けてください。"),
    "loop": ("Open the closed loop first.", "閉じた辺の輪を開いてください。"),
    "root": ("Mark exactly one endpoint as root on each chain.",
             "つながった辺ごとに片方の端だけをルートに指定してください。"),
    "degenerate": ("Separate coincident points and avoid a direct reversal.",
                   "重なった点や、来た道をそのまま戻る辺を直してください。"),
    "mesh": ("Check the edge endpoints and remove duplicate edges.",
             "辺の両端を確認し、重複する辺を取り除いてください。"),
    "too_big": ("Output vertex limit exceeded. Use larger radii or shorter edges.",
                "出力頂点数が上限を超えました。半径を大きくするか辺を短くしてください。"),
}


def _require(valid, en, ja):
    if not valid:
        raise ValueError(_text(en, ja))


def _source(obj, context, radius, smooth, dry_run):
    _require(isinstance(obj, bpy.types.Object) and obj.type == 'MESH' and obj.data
             and context.mode == obj.mode == 'OBJECT' and not obj.data.is_editmode
             and context.scene and context.view_layer.objects.get(obj.name) == obj,
             "Choose a mesh in Object Mode in the current view layer.",
             "オブジェクトモードで、現在のビューレイヤーにあるメッシュを選んでください。")
    mesh = obj.data
    _require(not (obj.library or obj.override_library or mesh.library or mesh.override_library)
             and mesh.users == 1 and (dry_run or context.scene.collection.is_editable),
             "Use a local, single-user mesh in an editable scene.",
             "編集可能なシーンで、共有されていないローカルメッシュを使ってください。")
    _require(0 < len(mesh.vertices) <= _MAX_INPUT and len(mesh.edges) <= _MAX_INPUT and not mesh.polygons,
             "Use points and open edges without faces. The limit is 100,000 points and 100,000 edges.",
             "面のない点と開いた辺を使ってください。上限は10万点、10万辺です。")
    _require(not (mesh.materials or mesh.uv_layers or obj.parent or obj.constraints
                  or mesh.animation_data or obj.animation_data),
             "Use an unparented mesh without materials, UVs, animation or constraints.",
             "親、材質、UV、アニメーション、拘束のないメッシュを使ってください。")
    modifier = obj.modifiers[0] if obj.modifiers else None
    _require(modifier is None or (len(obj.modifiers) == 1 and modifier.type == 'SKIN'),
             "Only a single Skin modifier is supported.", "使えるモディファイアーはスキン1個だけです。")
    _require(not any(e.use_edge_sharp for e in mesh.edges),
             "Sharp edges cannot be carried to the new surface.", "シャープの印は新しい面に引き継げません。")
    _base._check_attributes(obj, mesh, (), skin=modifier is not None)
    if modifier is not None:
        _require(radius is None, "The Skin modifier already provides radii.",
                 "スキンの半径を使います。半径の重複指定を外してください。")
        layers = mesh.skin_vertices
        _require(len(layers) == 1 and len(layers[0].data) == len(mesh.vertices),
                 "Skin radius data is missing or incomplete.", "スキンの半径データが不足しています。")
        data = layers[0].data
        _require(not any(v.use_loose for v in data), "Clear Loose marks before skinning.",
                 "スキンのルーズ指定を解除してください。")
        radii = [tuple(v.radius) for v in data]
        roots = [v.use_root for v in data]
        if smooth is None:
            smooth = modifier.use_smooth_shade
    else:
        radius = 0.25 if radius is None else radius
        _require(type(radius) in (int, float) and 0 < radius <= _MAX_COORD,
                 "Use a positive radius up to 1,000,000.", "半径は0より大きく100万以下にしてください。")
        radii, roots = [(radius, radius)] * len(mesh.vertices), None
    positions = [tuple(v.co) for v in mesh.vertices]
    for i, (point, pair) in enumerate(zip(positions, radii)):
        _require(all(-_MAX_COORD <= x <= _MAX_COORD for x in point)
                 and all(0 < x <= _MAX_COORD for x in pair),
                 f"Check coordinates and radii at vertex {i}.", f"頂点{i}の座標と半径を確認してください。")
    return positions, [tuple(e.vertices) for e in mesh.edges], radii, roots, bool(smooth)


def _inspect(raw):
    corners = raw["corners"]
    faces = [tuple(corners[i:i+4]) for i in raw["face_starts"][:-1]]
    collapsed, hit = _base._tessellation_check(raw["positions"], faces)
    checks = dict(raw["checks"])
    for key in ("max_safe_scale", "worst_gap"):
        if not isfinite(checks[key]):
            checks[key] = None
    problem = not checks["passed"] or collapsed or hit["pairs"]
    status = "issues" if problem else ("checked" if hit["status"] == "checked" else "incomplete")
    return faces, dict(status=status, rings=checks, collapsed=collapsed, intersection=hit)


def _changes(points, edges, check):
    # Only the worst bend and the nearer adjacent point may change.
    # Changing a radius can introduce new rings, so every candidate needs a fresh mesh.
    rings = check["rings"]
    at, limit = rings["worst_vertex"], rings["max_safe_scale"]
    if (not rings["folded_rings"] or rings["near_vertical"] or at is None
            or limit is None or limit <= 0 or check["intersection"]["status"] != "checked"):
        return
    nearby = [b if a == at else a for a, b in edges if at == a or at == b]
    neighbor = min(nearby, key=lambda i: (dist(points[at], points[i]), i))
    scale = min(limit, 1.0) * 0.99
    yield {at: scale}
    for factor in (1.0, 0.75, 0.5, 0.375, 0.25):
        yield {at: scale, neighbor: scale * factor}


def _warning(check):
    notes = []
    rings = check["rings"]
    if rings["folded_rings"]:
        v = rings["worst_vertex"]
        notes.append(_text(f"Folded corners near vertex {v}", f"頂点{v}の付近で折れ込み"))
    if rings["near_vertical"]:
        notes.append(_text("First edge near the vertical threshold", "最初の辺が垂直判定の境目です"))
    if check["collapsed"]:
        notes.append(_text("Collapsed triangles", "つぶれた三角形があります"))
    if check["intersection"]["pairs"]:
        count = check["intersection"]["pairs"]
        notes.append(_text(f"{count} intersecting triangle pairs", f"三角形が{count}組交差しています"))
    if check["intersection"]["status"] != "checked":
        notes.append(_text("Intersections not checked", "交差を確認できませんでした"))
    return _text(". ", "。").join(notes)


def _offset_x(matrix, original, result):
    """Separate the two local meshes along world X, including rotation and scale."""
    x, y, z = matrix[0][:3]
    def bounds(points):
        values = [x * a + y * b + z * c for a, b, c in points]
        return min(values), max(values)
    left, right = bounds(original)
    new_left, new_right = bounds(result)
    return right - new_left + max(right - left, new_right - new_left) * 0.1


def skin_object(obj, *, context=None, radius=None, smooth_shade=None, fit_radius=False,
                allow_issues=False, dry_run=False, beside=False, max_vertices=_MAX_OUTPUT):
    """Return (copy, result), or (None, result) for dry_run.

    Read the active Skin data if a modifier is present. Otherwise use a
    uniform radius and automatic roots. Only apply a local change when
    fit_radius is true and the new geometry passes all the checks.
    """
    context = context or bpy.context
    _require(all(type(x) is bool for x in (dry_run, fit_radius, allow_issues, beside))
             and (smooth_shade is None or type(smooth_shade) is bool)
             and type(max_vertices) is int and 0 < max_vertices <= _MAX_OUTPUT,
             "Use Boolean switches and a vertex limit between 1 and 200,000.",
             "各設定はオンかオフ、出力頂点数の上限は1から20万までで指定してください。")
    points, edges, radii, roots, smooth = _source(obj, context, radius, smooth_shade, dry_run)
    matrix = _base._world_pose(obj, context)

    def generate(values):
        return skin(points, edges, values, roots, smooth_shade=smooth, max_vertices=max_vertices)

    try:
        raw = generate(radii)
    except SkinError as exc:
        message = _text(*_REASONS.get(exc.reason, ("Check the skeleton.", "辺と点を確認してください。")))
        if exc.vertex is not None:
            message += _text(f" Vertex {exc.vertex}.", f" 頂点番号は{exc.vertex}です。")
        raise ValueError(message) from exc

    faces, initial = _inspect(raw)
    original = raw["positions"]
    chosen = initial
    attempts, applied, suggested = [], [], []
    for factors in _changes(points, edges, initial):
        candidate = radii.copy()
        for i, factor in factors.items():
            candidate[i] = tuple(x * factor for x in radii[i])
        if any(min(candidate[i]) <= 0.0 for i in factors):
            break
        changes = [{"vertex": i, "scale": factor, "before": list(radii[i]), "after": list(candidate[i])}
                   for i, factor in factors.items()]
        try:
            trial = generate(candidate)
        except SkinError as exc:
            if exc.reason != "too_big":
                raise
            attempts.append({"changes": changes, "status": "too_big"})
            break
        quads, inspected = _inspect(trial)
        attempts.append({"changes": changes, "status": inspected["status"],
                         "folds": inspected["rings"]["folded_rings"], "collapsed": inspected["collapsed"],
                         "pairs": inspected["intersection"]["pairs"]})
        if inspected["status"] == "checked":
            suggested = changes
            if fit_radius:
                raw, faces, chosen, applied = trial, quads, inspected, changes
            break

    offset = _offset_x(matrix, original, raw["positions"]) if beside else 0.0
    matrix.translation.x += offset
    report = {"vertices": len(raw["positions"]), "faces": len(faces), "offset_x": offset,
              "automatic_roots": roots is None, "requested_check": initial, "skin_check": chosen,
              "attempts": attempts, "recommended_radii": suggested, "applied_radii": applied}
    raw["report"] = report
    if dry_run:
        return None, raw
    if chosen["status"] != "checked" and not allow_issues:
        tip = _text(". Enable Fit Radius at Bend.", "。「半径を局所調整」を有効にしてください。") if suggested else ""
        raise ValueError(_warning(chosen) + tip)

    created = _base._build_object(
        obj, context, _text("Skin", "肉付け"), matrix, (),
        (raw["positions"], faces, (), ()), [(0, smooth)] * len(faces), (), ())
    try:
        for key in ("vertex_source", "edge_source"):
            attr = created.data.attributes.new("skin_" + key, "INT", "POINT")
            attr.data.foreach_set("value", array("i", (-1 if v is None else v for v in raw[key])))
        created["meldor_report"] = json.dumps(
            {"operation": "skin", "source": obj.name, "report": report}, allow_nan=False,
            ensure_ascii=False, separators=(",", ":"))
        created.data.update()
    except Exception:
        _base._discard_created(created)
        raise
    return created, raw
