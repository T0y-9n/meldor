# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate legacy curve objects and build separate swept meshes."""

from math import dist, hypot, isfinite, pi

import bpy

from . import mesh_curve as _curve
from . import mesh_curve_shape as _shape

__all__ = ("evaluate_curve_object", "sweep_curve_object", "bevel_curve_object")

_MAX_SPLINES = 128
_MAX_CONTROL = 16_384
_MAX_EVALUATED = 32_768
_MAX_VERTICES = 65_536
_KINDS = {"POLY": "poly", "BEZIER": "bezier", "NURBS": "nurbs"}
_HANDLES = {"FREE": "free", "AUTO": "auto", "VECTOR": "vector", "ALIGNED": "align"}
_KNOTS = ("normal", "endpoint", "bezier", "endpoint_bezier")
_TWIST = ("Z_UP", "MINIMUM")
_FILL = ("FULL", "HALF", "FRONT", "BACK")


def _refuse(code, en, ja, *, report=None):
    locale = bpy.app.translations.locale
    error = ValueError(ja if locale.startswith("ja") else en)
    error.code, error.reason_en, error.reason_ja = code, en, ja
    error.report = report
    raise error


def _require(condition, code, en, ja):
    if not condition:
        _refuse(code, en, ja)


def _context(context):
    return bpy.context if context is None else context


def _read_source(obj, context, *, legacy=False):
    _require(isinstance(obj, bpy.types.Object) and obj.type == "CURVE" and obj.data is not None
             and obj.mode == "OBJECT" and context.mode == "OBJECT",
             "object_type", "Choose a legacy curve in Object Mode.",
             "オブジェクトモードで従来型のカーブを指定してください。")
    _require(context.scene is not None and context.view_layer is not None
             and context.view_layer.objects.get(obj.name) == obj,
             "view_layer", "Choose a curve in the current view layer.",
             "現在のビューレイヤーにあるカーブを指定してください。")
    _require(not obj.modifiers and obj.data.shape_keys is None,
             "unsupported_source", "Curves with modifiers or shape keys are unsupported here.",
             "モディファイアーやシェイプキーがあるカーブには対応していません。")

    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
    data = evaluated.data
    _require(isinstance(data, bpy.types.Curve), "curve_data", "The evaluated object has no curve data.",
             "評価後のオブジェクトにカーブデータがありません。")
    _require(1 <= len(data.splines) <= _MAX_SPLINES, "counts", "Use 1 to 128 splines.",
             "スプラインは1〜128本にしてください。")
    _require(data.twist_mode in _TWIST, "twist", "Use Z Up or Minimum Twist.",
             "ねじれにはZ向きか最小のねじれを指定してください。")
    if not legacy:
        _require(data.twist_smooth == 0, "twist_smooth", "Twist smoothing is available in legacy bevel only.",
                 "ねじれの平滑化は従来型ベベルでのみ使用できます。")

    materials = tuple(slot.material for slot in obj.material_slots)
    splines, styles = [], []
    remaining = _MAX_CONTROL
    for source in data.splines:
        _require(source.type in _KINDS and source.point_count_v <= 1,
                 "spline_type", "Use Bézier, poly, or NURBS curves.",
                 "ベジェ、ポリ、NURBSの曲線を指定してください。")
        points = source.bezier_points if source.type == "BEZIER" else source.points
        _require(1 <= len(points) <= remaining, "counts", "Use at most 16,384 control points in total.",
                 "制御点は合計16,384個以下にしてください。")
        remaining -= len(points)
        item = dict(kind=_KINDS[source.type], positions=[tuple(point.co[:3]) for point in points],
                    cyclic=source.use_cyclic_u, resolution=source.resolution_u,
                    normal_mode="z_up" if data.twist_mode == "Z_UP" else "minimum_twist",
                    radius=[point.radius for point in points], tilt=[point.tilt for point in points])
        if source.type == "BEZIER":
            for key, interpolation in (("radius", source.radius_interpolation), ("tilt", source.tilt_interpolation)):
                values = item[key]
                _require(interpolation == "LINEAR" or all(value == values[0] for value in values),
                         "interpolation", "Use linear interpolation for changing Bézier radius or tilt.",
                         "ベジェの半径や傾きが変化するときは、補間をリニアにしてください。")
            left = [_HANDLES.get(point.handle_left_type) for point in points]
            right = [_HANDLES.get(point.handle_right_type) for point in points]
            _require(None not in left and None not in right, "handles", "A Bézier handle type is unsupported.",
                     "未対応のベジェハンドル形式があります。")
            item.update(handles_left=[tuple(point.handle_left) for point in points],
                        handles_right=[tuple(point.handle_right) for point in points],
                        types_left=left, types_right=right)
        elif source.type == "NURBS":
            knot_mode = int(source.use_endpoint_u) + 2 * int(source.use_bezier_u)
            item.update(order=source.order_u, knots_mode=_KNOTS[knot_mode],
                        weights=[point.co[3] for point in points])
        slot = source.material_index
        _require(0 <= slot < max(1, len(materials)) and slot <= 65_535,
                 "materials", "A spline refers to an invalid material slot.",
                 "スプラインが無効な材質スロットを参照しています。")
        splines.append(item)
        styles.append((slot, source.use_smooth))
    return data, evaluated, splines, styles, materials


def _pose(evaluated):
    matrix = evaluated.matrix_world.copy()
    rows = tuple(tuple(row) for row in matrix)
    linear = matrix.to_3x3()
    determinant = linear.determinant()
    _require(all(isfinite(value) for row in rows for value in row) and isfinite(determinant) and determinant != 0,
             "transform", "Use a finite, invertible world transform.",
             "有限で逆変換できるワールド変換を使用してください。")
    return rows, linear, determinant < 0


def _transform_point(rows, point):
    return tuple(sum(a * b for a, b in zip(row[:3], point, strict=True)) + row[3] for row in rows[:3])


def _transform_direction(rows, vector):
    values = tuple(sum(a * b for a, b in zip(row, vector, strict=True)) for row in rows)
    length = hypot(*values)
    _require(isfinite(length), "transform", "The transformed direction is not finite.",
             "変換後の方向が有限ではありません。")
    return tuple(value / length for value in values) if length else (0.0, 0.0, 0.0)


def _world_evaluation(result, rows, directions, normals):
    for key in ("positions", "handles_left", "handles_right"):
        result[key] = [_transform_point(rows, point) for point in result[key]]
        _require(all(isfinite(v) for point in result[key] for v in point), "transform",
                 "The transformed coordinates are not finite.", "変換後の座標が有限ではありません。")
    result["tangents"] = [_transform_direction(directions, value) for value in result["tangents"]]
    for key in ("normals", "given_normals"):
        result[key] = [_transform_direction(normals, value) for value in result[key]]
    points = result["positions"]
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + dist(a, b))
    total = lengths[-1] + (dist(points[-1], points[0]) if result["cyclic"] else 0.0)
    _require(isfinite(total), "transform", "The transformed spline length is not finite.",
             "変換後のスプライン長が有限ではありません。")
    result.update(lengths=lengths, total_length=total,
                  factors=[length / total if total else 0.0 for length in lengths])


def evaluate_curve_object(obj, *, space="WORLD", context=None):
    """Evaluate each control spline. / 制御スプラインを1本ずつ評価します。"""
    _require(space in ("WORLD", "LOCAL"), "space", "Choose WORLD or LOCAL coordinates.",
             "座標系は WORLD または LOCAL を指定してください。")
    _, evaluated, splines, _, _ = _read_source(obj, _context(context))
    if space == "WORLD":
        rows, linear, _ = _pose(evaluated)
        directions = tuple(tuple(row) for row in linear)
        try:
            normals = tuple(tuple(row) for row in linear.inverted().transposed())
        except ValueError:
            _refuse("transform", "The world transform cannot be inverted.",
                    "ワールド変換の逆行列を求められません。")
    results = []
    remaining = _MAX_EVALUATED
    for spline in splines:
        result = _curve.evaluate_spline(spline)
        remaining -= len(result["positions"])
        _require(remaining >= 0, "budget", "The curve exceeds 32,768 evaluated points.",
                 "カーブの評価点が32,768個を超えています。")
        if space == "WORLD":
            _world_evaluation(result, rows, directions, normals)
        results.append(result)
    return dict(status="done", space=space, splines=results)


def _destination(context, obj, name, en, ja):
    scene = context.scene
    _require(scene is not None and scene.collection.is_editable, "destination",
             "The current scene cannot receive a mesh.", "現在のシーンにはメッシュを追加できません。")
    _require(name is None or (type(name) is str and name.strip() and "\0" not in name),
             "name", "Use a non-empty mesh name.", "空でないメッシュ名を指定してください。")
    label = ja if bpy.app.translations.locale.startswith("ja") else en
    return scene.collection, name if name is not None else f"{obj.name} · {label}"


def _build(destination, pose, positions, edges, faces, sources, styles, materials):
    collection, name = destination
    rows, _, mirrored = pose
    vertices = [_transform_point(rows, point) for point in positions]
    _require(bool(vertices) and bool(edges or faces), "empty_geometry",
             "The curve produced no faces or edges.", "曲線から面や辺を生成できませんでした。")
    _require(all(isfinite(value) and abs(value) < 1e7 for point in vertices for value in point),
             "transform", "The mesh has world coordinates outside the supported range.",
             "メッシュのワールド座標が対応範囲外です。")
    if mirrored:
        faces = [tuple(reversed(face)) for face in faces]
    mesh = created = None
    try:
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, edges, faces)
        _require(not mesh.validate(clean_customdata=False) and len(mesh.vertices) == len(vertices)
                 and len(mesh.polygons) == len(faces)
                 and all(tuple(poly.vertices) == face for poly, face in zip(mesh.polygons, faces, strict=True)),
                 "topology", "The generated topology could not be kept intact.",
                 "生成されたトポロジーをそのまま保持できませんでした。")
        if edges:
            saved = {tuple(sorted(edge.vertices)) for edge in mesh.edges}
            _require(all(tuple(sorted(edge)) in saved for edge in edges), "topology",
                     "A generated loose edge was lost.", "生成された孤立辺を保持できませんでした。")
        for material in materials:
            mesh.materials.append(material)
        for polygon, source in zip(mesh.polygons, sources, strict=True):
            polygon.material_index, polygon.use_smooth = styles[source["main"]]
        mesh.update()
        created = bpy.data.objects.new(name, mesh)
        collection.objects.link(created)
    except Exception as error:
        if created is not None:
            bpy.data.objects.remove(created, do_unlink=True)
        if mesh is not None:
            bpy.data.meshes.remove(mesh)
        if getattr(error, "reason_ja", None):
            raise
        _refuse("mesh_creation", "The new mesh could not be linked to the scene.",
                "新しいメッシュをシーンに追加できませんでした。")
    return created


def sweep_curve_object(obj, profile, *, caps=False, scale_mode="one", miter=False,
                       miter_limit_angle=3 * pi / 4, require_passed=True, context=None, name=None):
    """Sweep one profile into a new mesh. / 断面を掃引して新しいメッシュを作ります。"""
    context = _context(context)
    _, evaluated, splines, styles, materials = _read_source(obj, context)
    _, _, profiles, _, _ = _read_source(profile, context)
    _require(len(profiles) == 1, "profile_count", "Use a profile with exactly one spline.",
             "断面にはスプラインが1本だけのカーブを指定してください。")
    _require(scale_mode in ("one", "radius"), "scale_mode", "Use one or radius scale for an object sweep.",
             "オブジェクトの掃引では倍率に one または radius を指定してください。")
    _require(type(require_passed) is bool, "require_passed", "require_passed must be True or False.",
             "require_passed は True または False で指定してください。")
    destination = _destination(context, obj, name, "Sweep", "掃引")
    pose = _pose(evaluated)
    positions, edges, faces, sources, inspections = [], [], [], [], []
    for i, (spline, (material, _)) in enumerate(zip(splines, styles, strict=True)):
        result = _curve.sweep_spline(spline, profiles[0], caps=caps, scale_mode=scale_mode,
                                    miter=miter, miter_limit_angle=miter_limit_angle, material=material)
        offset = len(positions)
        _require(offset + len(result["positions"]) <= _MAX_VERTICES,
                 "budget", "The combined sweep exceeds 65,536 vertices.", "掃引の合計が65,536頂点を超えています。")
        positions.extend(result["positions"])
        edges.extend(tuple(offset + v for v in edge) for edge in result["edges"])
        faces.extend(tuple(offset + v for v in face) for face in result["faces"])
        sources.extend({**source, "main": i} for source in result["face_sources"])
        inspections.append({"spline": i, **result["checks"]})
    checks = dict(passed=all(item["passed"] for item in inspections), splines=inspections)
    if require_passed and not checks["passed"]:
        _refuse("sweep_checks", "The swept shape did not pass inspection.",
                "掃引した形状が検査に合格しませんでした。", report=checks)
    created = _build(destination, pose, positions, edges, faces, sources, styles, materials)
    return dict(status="done", object=created, checks=checks, face_sources=sources)


def _round_bevel(data, splines):
    supported = (data.dimensions == "3D" and data.bevel_mode == "ROUND"
                 and data.bevel_object is None and data.taper_object is None and not data.use_fill_caps
                 and data.bevel_factor_start == 0 and data.bevel_factor_end == 1 and data.fill_mode in _FILL)
    _require(supported, "bevel_settings",
             "Use a full 3D round bevel or extrusion without taper, custom profile, or caps.",
             "3Dの丸型ベベルまたは押し出しを全区間に指定し、テーパー、任意断面、端蓋を外してください。")
    _require(all(spline["kind"] in ("poly", "bezier") for spline in splines), "bevel_kind",
             "Legacy bevel requires Bézier or poly paths. Use an explicit sweep for NURBS.",
             "従来型ベベルの経路にはベジェかポリを指定してください。NURBSには断面掃引を使用できます。")
    _require(data.bevel_depth > 0 or data.extrude > 0, "empty_geometry",
             "Set a bevel depth or extrusion before building a mesh.", "ベベルの深さか押し出し量を設定してください。")
    # A 3D bevel uses point radii. The public offset is relative to one.
    return _shape.bevel_curve(
        splines, bevel_depth=data.bevel_depth, bevel_resolution=data.bevel_resolution,
        extrude=data.extrude, fill_mode=data.fill_mode.lower(), offset=1 + data.offset,
        twist_mode=splines[0]["normal_mode"], twist_smooth=data.twist_smooth,
    )


def bevel_curve_object(obj, *, context=None, name=None):
    """Build a new mesh from a supported legacy bevel. / 従来型ベベルから新規メッシュを作ります。"""
    context = _context(context)
    data, evaluated, splines, styles, materials = _read_source(obj, context, legacy=True)
    destination = _destination(context, obj, name, "Curve Bevel", "カーブのベベル")
    pose = _pose(evaluated)
    result = _round_bevel(data, splines)
    sources = [dict(main=i, material=styles[i][0]) for i in result["face_sources"]]
    created = _build(destination, pose, result["positions"], [], result["faces"], sources, styles, materials)
    return dict(status="done", object=created, face_sources=sources)
