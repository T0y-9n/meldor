# SPDX-License-Identifier: GPL-3.0-or-later
"""Create independent meshes for curve deformation, array fitting, and taper."""

from math import dist, fsum, isfinite

import bpy
from mathutils import Vector

from . import curve_object as _object
from . import mesh_curve as _curve
from . import mesh_curve_shape as _shape

__all__ = ("deform_curve_object", "fit_curve_object", "taper_curve_object")

_require = _object._require
_refuse = _object._refuse
_MAX_VERTICES = 32_768
_MAX_ELEMENTS = 1_000_000
_MAX_COPIES = 1000
_AXES = ("x", "y", "z", "-x", "-y", "-z")


def _axis(axis):
    _require(axis in _AXES, "axis", "Choose X, Y, Z, or a negative axis.",
             "X、Y、Z、またはそれらの負方向を指定してください。")
    i = _AXES.index(axis)
    return Vector(tuple((1 if i < 3 else -1) if j == i % 3 else 0 for j in range(3)))


def _point(point):
    coordinates = tuple(point)
    _require(all(isfinite(x) and abs(x) < 1e7 for x in coordinates), "coordinates",
             "A coordinate is outside the supported range.",
             "対応範囲外の座標があります。")
    return coordinates


def _flag(value):
    _require(type(value) is bool, "flag", "Use True or False for each switch.",
             "切り替えには True または False を指定してください。")
    return value


def _read_mesh(obj, context):
    _require(isinstance(obj, bpy.types.Object) and obj.type == "MESH" and obj.data is not None
             and obj.mode == context.mode == "OBJECT" and not obj.data.is_editmode,
             "mesh_type", "Choose a mesh in Object Mode.",
             "オブジェクトモードでメッシュを指定してください。")
    _require(context.scene is not None and context.view_layer is not None
             and context.view_layer.objects.get(obj.name) == obj,
             "view_layer", "Choose a mesh in the current view layer.",
             "現在のビューレイヤーにあるメッシュを指定してください。")
    mesh = obj.data
    _require(not obj.modifiers and not obj.vertex_groups
             and mesh.shape_keys is None and not mesh.has_custom_normals,
             "mesh_data", "Use a base mesh without modifiers, vertex groups, shape keys, or custom normals.",
             "モディファイアー、頂点グループ、シェイプキー、カスタム法線がないメッシュを使用してください。")
    size = len(mesh.vertices) + len(mesh.edges) + len(mesh.polygons) + len(mesh.loops)
    _require(1 <= len(mesh.vertices) <= _MAX_VERTICES and size <= _MAX_ELEMENTS,
             "mesh_budget", "The mesh is empty or exceeds the geometry limit.",
             "メッシュが空か、要素数が上限を超えています。")
    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
    _, _, mirrored = _object._pose(evaluated)
    matrix = evaluated.matrix_world.copy()
    return matrix, mirrored, size, [_point(vertex.co) for vertex in mesh.vertices]


def _read_path(path, context):
    data, evaluated, splines, styles, materials = _object._read_source(path, context, legacy=True)
    _require(data.dimensions == "3D", "path_dimensions", "Choose a 3D path curve.",
             "経路には3Dカーブを指定してください。")
    twist = dict(twist_mode=splines[0]["normal_mode"], twist_smooth=data.twist_smooth)
    return data, evaluated, splines, styles, materials, twist


def _first_path(splines):
    _require(splines[0]["kind"] in ("poly", "bezier"), "path_kind",
             "Use a poly or Bézier spline as the first path.",
             "最初の経路にはポリまたはベジェのスプラインを使用してください。")
    return splines[0]


def _copy_mesh(destination, source, origin, positions, mirrored, *, array=None):
    collection, name = destination
    mesh = result = None
    try:
        mesh = source.data.copy()
        mesh.name = name
        for vertex, co in zip(mesh.vertices, positions, strict=True):
            vertex.co = co
        if mirrored:
            mesh.flip_normals()
        mesh.update()
        result = bpy.data.objects.new(name, mesh)
        result.location = origin
        for index, slot in enumerate(source.material_slots):
            if slot.link == "OBJECT":
                result.material_slots[index].link = "OBJECT"
                result.material_slots[index].material = slot.material
        if array is not None:
            count, offset = array
            title = "曲線に合わせた配列" if bpy.app.translations.locale.startswith("ja") else "Curve Fit Array"
            modifier = result.modifiers.new(title, "ARRAY")
            modifier.fit_type = "FIXED_COUNT"
            modifier.count = count
            modifier.use_relative_offset = False
            modifier.use_constant_offset = True
            modifier.constant_offset_displace = offset
            modifier.use_merge_vertices = False
        collection.objects.link(result)
        return result
    except Exception:
        if result is not None:
            bpy.data.objects.remove(result, do_unlink=True)
        if mesh is not None:
            bpy.data.meshes.remove(mesh)
        _refuse("mesh_creation", "The new mesh could not be created in the scene.",
                "シーンに新しいメッシュを作成できませんでした。")


def deform_curve_object(obj, path, *, axis="x", stretch=None, bounds_clamp=None,
                        use_radius=True, weights=None, invert_weights=False,
                        require_passed=True, context=None, name=None):
    """Deform a mesh copy along a path. / メッシュの複製を経路に沿って変形します。"""
    context = _object._context(context)
    _axis(axis)
    _flag(require_passed)
    source_matrix, mirrored, _, positions = _read_mesh(obj, context)
    data, evaluated, splines, _, _, twist = _read_path(path, context)
    first = _first_path(splines)
    _, linear, _ = _object._pose(evaluated)
    origin = evaluated.matrix_world.translation
    try:
        inverse = linear.inverted()
    except ValueError:
        _refuse("transform", "The path transform cannot be inverted.",
                "経路のワールド変換を逆変換できません。")
    relative = inverse @ source_matrix.to_3x3()
    delta = inverse @ (source_matrix.translation - origin)
    points = [_point(relative @ Vector(co) + delta) for co in positions]
    destination = _object._destination(context, obj, name, "Curve Deform", "曲線変形")
    report = _shape.deform_curve(
        first, points, axis=axis, stretch=data.use_stretch if stretch is None else _flag(stretch),
        bounds_clamp=data.use_deform_bounds if bounds_clamp is None else _flag(bounds_clamp),
        use_radius=use_radius, weights=weights, invert_weights=invert_weights, **twist,
    )
    report["checks"]["ignored_splines"] = len(splines) - 1
    if report["status"] == "needs_blender":
        _refuse("needs_blender", "The path direction is sensitive to rounding. Use the Curve modifier.",
                "丸めで経路の向きが変わるため、カーブモディファイアを使ってください。", report=report)
    if report["status"] == "no_path":
        _refuse("no_path", "The first spline has no usable length.",
                "最初のスプラインに有効な長さがありません。", report=report)
    if require_passed and not report["checks"]["passed"]:
        _refuse("deform_checks", "The curve deformation did not pass inspection.",
                "曲線変形が検査に合格しませんでした。", report=report)
    output = [_point(linear @ Vector(co)) for co in report["positions"]]
    for co in output:
        _point(origin + Vector(co))
    created = _copy_mesh(destination, obj, origin, output, mirrored)
    return {**report, "object": created, "space": "PATH_LOCAL"}


def _distance(value, label, *, strictly_positive=False):
    label_ja = {"step": "間隔", "extent": "部品の幅", "length": "経路長"}[label]
    _require(type(value) in (float, int) and 0 <= value < 1e7
             and (not strictly_positive or value > 0), "distance",
             f"Use a valid distance for {label}.", f"{label_ja}に対応範囲内の距離を指定してください。")
    return float(value)


def fit_curve_object(obj, path, *, step, extent=None, axis="x", units="SCENE",
                     inside_only=False, context=None, name=None):
    """Create an editable fitted array. / 経路長に合わせた編集可能な配列を作ります。"""
    context = _object._context(context)
    _flag(inside_only)
    axis = _axis(axis)
    _require(units in ("SCENE", "METERS"), "units", "Choose SCENE or METERS for distances.",
             "距離の単位には SCENE または METERS を指定してください。")
    source_matrix, mirrored, size, positions = _read_mesh(obj, context)
    _, evaluated, splines, _, _, twist = _read_path(path, context)
    _, path_linear, _ = _object._pose(evaluated)
    destination = _object._destination(context, obj, name, "Curve Fit", "曲線に合わせた配列")
    samples = _shape.curve_path(_first_path(splines), **twist)
    if samples["status"] == "no_path":
        _refuse("no_path", "The first spline has no usable length.",
                "最初のスプラインに有効な長さがありません。",
                report={"status": "no_path", "ignored_splines": len(splines) - 1})

    cyclic = samples["cyclic"]
    coordinates = [_point(path_linear @ Vector(co)) for co in samples["positions"]]
    lengths = (dist(a, b) for a, b in zip(coordinates, coordinates[1:]))
    world_length = fsum(lengths) + (dist(coordinates[-1], coordinates[0]) if cyclic else 0.0)
    _require(world_length > 0, "no_path", "The path has no measurable world length.",
             "経路のワールド長を測れません。")
    scale = context.scene.unit_settings.scale_length if units == "METERS" else 1.0
    _require(isfinite(scale) and scale > 0, "units", "Set a positive scene unit scale.",
             "シーンの単位倍率を正の値に設定してください。")
    step = _distance(step, "step", strictly_positive=True)
    scene_step = _distance(step / scale, "step", strictly_positive=True)
    _require(scene_step > 1e-6, "distance", "The step must exceed 0.000001 scene units.",
             "間隔は0.000001シーン単位より大きくしてください。")

    source_linear = source_matrix.to_3x3()
    direction = (source_linear @ axis).normalized()
    output = [_point(source_linear @ Vector(co)) for co in positions]
    projected = [direction.dot(Vector(co)) for co in output]
    width = max(projected) - min(projected) if extent is None else _distance(extent, "extent") / scale
    width = _distance(width, "extent")
    # The count kernel depends only on arc length and the open-path extent.
    report = _shape.fit_curve({"positions": [(0, 0, 0), (_distance(world_length, "length"), 0, 0)]},
                              step=scene_step, extent=0.0 if cyclic else width)
    if report["status"] != "done":
        _refuse("no_path", "The path has no measurable world length.",
                "経路のワールド長を測れません。", report=report)
    fits = cyclic or width <= world_length
    inside = report["inside"] if fits else 0
    count = inside if inside_only else report["count"]
    report.update(inside=inside, used_count=count, ignored_splines=len(splines) - 1, cyclic=cyclic,
                  total_length=world_length * scale, step=step, extent=width * scale, units=units)
    if count == 0:
        _refuse("fit_extent", "The piece is longer than the open path.",
                "部品が開いた経路より長いため、全体は収まりません。", report=report)
    if count > _MAX_COPIES or size * count > _MAX_ELEMENTS:
        _refuse("array_budget", "The array exceeds the copy or geometry limit.",
                "配列の個数または要素数が上限を超えています。", report=report)
    offset = Vector(_point(direction * scene_step))
    origin = source_matrix.translation
    last = (count - 1) * offset
    for co in output:
        start = origin + Vector(co)
        _point(start)
        _point(start + last)
    created = _copy_mesh(destination, obj, origin, output, mirrored, array=(count, offset))
    return {**report, "object": created}


def taper_curve_object(obj, taper=None, *, taper_mode=None, context=None, name=None):
    """Build a mesh with a separate taper curve. / 別のテーパーカーブで幅を変えたメッシュを作ります。"""
    context = _object._context(context)
    data, evaluated, splines, styles, materials, twist = _read_path(obj, context)
    taper = obj.data.taper_object if taper is None else taper
    _require(taper is not None and taper != obj, "taper_object",
             "Choose a separate taper curve.", "経路とは別のテーパーカーブを指定してください。")
    taper_data, _, tapers, _, _ = _object._read_source(taper, context, legacy=True)
    _require(len(tapers) == 1 and not tapers[0]["cyclic"] and taper_data.taper_object is None,
             "taper_shape", "Use one open taper spline without a nested taper.",
             "テーパーには入れ子のテーパーがない開いたスプライン1本を使用してください。")
    _require(data.bevel_mode == "ROUND" and data.bevel_object is None and not data.use_fill_caps
             and data.bevel_factor_start == 0 and data.bevel_factor_end == 1 and not data.use_map_taper
             and data.fill_mode in ("FULL", "HALF", "FRONT", "BACK"),
             "taper_settings", "Use a full round bevel or extrusion without caps or mapped taper.",
             "丸型ベベルまたは押し出しを全区間に指定し、端蓋とテーパーの再マッピングを外してください。")
    _require(data.bevel_depth > 0 or data.extrude > 0, "empty_geometry",
             "Set a bevel depth or extrusion before applying taper.",
             "テーパーを適用する前に、ベベルの深さか押し出し量を設定してください。")
    taper_mode = data.taper_radius_mode.lower() if taper_mode is None else taper_mode
    _require(taper_mode in ("override", "multiply", "add"), "taper_mode",
             "Choose override, multiply, or add for taper and radius.",
             "テーパーと半径の組み合わせには置換、乗算、加算のいずれかを指定してください。")
    samples = _curve.evaluate_spline(tapers[0])["positions"]
    _require(len(samples) >= 2 and all(a[0] < b[0] for a, b in zip(samples, samples[1:]))
             and all(point[1] >= 0 for point in samples) and any(point[1] > 0 for point in samples),
             "taper_shape", "The taper needs increasing X values and nonnegative widths, with at least one above zero.",
             "テーパーはXが単調に増え、Yの幅は0以上で、少なくとも1点を正の幅にしてください。")
    destination = _object._destination(context, obj, name, "Curve Taper", "カーブのテーパー")
    pose = _object._pose(evaluated)
    report = _shape.bevel_curve(
        splines, bevel_depth=data.bevel_depth, bevel_resolution=data.bevel_resolution,
        extrude=data.extrude, fill_mode=data.fill_mode.lower(), offset=1 + data.offset,
        taper=tapers[0], taper_mode=taper_mode, **twist,
    )
    sources = [{"main": index} for index in report["face_sources"]]
    created = _object._build(destination, pose, report["positions"], [], report["faces"],
                             sources, styles, materials)
    return {**report, "object": created, "space": "PATH_LOCAL", "taper_mode": taper_mode}
