# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan and install a checked three-light rig for an evaluated mesh."""

from math import atan, dist, isclose, isfinite, pi, sin, tan
from numbers import Real

import bpy
from mathutils import Matrix, Vector

from .mesh_light import lighting_report, rescale_lights, three_point_lights


_MAX_VERTICES = 65_536
_MAX_CORNERS = 65_536
_ROLES = {"key": ("Key Light", "主光"), "fill": ("Fill Light", "補助光"),
          "back": ("Back Light", "背面光")}
_KINDS = {"point": "POINT", "spot": "SPOT", "area": "AREA", "sun": "SUN"}
_WORLD_UP = (0.0, 0.0, 1.0)
_CAMERA_KEYS = {"position", "target", "up", "fov", "width", "height"}
_RIG_KEYS = {"key_azimuth", "key_elevation", "fill_azimuth", "fill_elevation", "back_azimuth",
             "back_elevation", "distance", "size", "key_irradiance", "fill_ratio", "back_ratio"}
_REPORT_KEYS = {"albedo", "white", "shadow_samples", "black_share", "outline_share",
                "max_fill_over_key", "max_black"}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _error(stage, en, ja, *, report=None, status="invalid"):
    error = ValueError(_text(en, ja))
    error.reason_en = en
    error.reason_ja = ja
    details = dict(report or {})
    if stage == "apply" and "passed" in details:
        details["lighting_passed"] = details["passed"]
    error.report = {**details, "status": status, "passed": False, "stage": stage,
                    "reason_en": en, "reason_ja": ja}
    return error


def _dimensions(width, height):
    if (type(width) is not int or type(height) is not int
            or not 1 <= width <= 512 or not 1 <= height <= 512 or width * height > 65_536):
        raise _error("camera", "Use image sides of 1 to 512 and at most 65,536 sample pixels.",
                     "各辺を1〜512、全体を65,536画素以下にしてください。")


def _real(value, stage, field):
    if isinstance(value, Real) and not isinstance(value, bool):
        try:
            value = float(value)
            if isfinite(value):
                return value
        except OverflowError:
            pass
    raise _error(stage, f"{field} must be a finite number.", f"{field} は有限の数値で指定してください。")


def _vec(value, stage, field):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise _error(stage, f"{field} must contain three coordinates.", f"{field} には座標を3成分指定してください。")
    return tuple(_real(component, stage, field) for component in value)


def _options(value, stage, keys):
    if value is None:
        return {}
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise _error(stage, "Use a dictionary with named lighting settings.",
                     "照明設定は項目名をキーにした辞書で指定してください。")
    unknown = sorted(value.keys() - keys)
    if unknown:
        names = ", ".join(unknown)
        raise _error(stage, f"Unknown lighting settings. {names}", f"未対応の照明設定があります。{names}")
    return value.copy()


def _read_mesh(obj, depsgraph, unit):
    evaluated = obj.evaluated_get(depsgraph)
    try:
        mesh = evaluated.to_mesh()
        if mesh is None or not mesh.polygons:
            raise _error("mesh", "The evaluated mesh has no faces.", "評価後のメッシュに面がありません。")
        nv = len(mesh.vertices)
        triangles = len(mesh.loops) - 2 * len(mesh.polygons)
        if not 3 <= nv <= _MAX_VERTICES or not 1 <= triangles <= _MAX_CORNERS // 3:
            raise _error("mesh", "Use at most 65,536 vertices and 21,845 evaluated triangles.",
                         "頂点は65,536個、評価後の三角形は21,845枚以下にしてください。")

        matrix = evaluated.matrix_world
        rows = tuple(tuple(row) for row in matrix)
        positions = [tuple(unit * (row[3] + sum(row[i] * vertex.co[i] for i in range(3)))
                           for row in rows[:3]) for vertex in mesh.vertices]
        if any(not isfinite(v) for point in positions for v in point):
            raise _error("mesh", "The world coordinates contain non-finite values.",
                         "ワールド座標に有限でない値があります。")

        # Use the evaluated tessellation, including for concave polygons.
        mirrored = matrix.to_3x3().determinant() < 0
        faces, used = [], set()
        for tri in mesh.loop_triangles:
            indices = tuple(tri.vertices)
            if len(indices) != 3 or any(not 0 <= i < nv for i in indices):
                raise _error("mesh", "A triangle refers to an invalid vertex.",
                             "三角形に不正な頂点参照があります。")
            faces.append(indices[::-1] if mirrored else indices)
            used.update(indices)
        if len(faces) != triangles:
            raise _error("mesh", "The evaluated triangulation does not match the mesh.",
                         "評価後の三角形数がメッシュと一致しません。")
        points = [positions[i] for i in used]
        center = tuple(min(axis) * 0.5 + max(axis) * 0.5 for axis in zip(*points, strict=True))
        radius = max(dist(center, point) for point in points)
        if not isfinite(radius) or radius <= 0:
            raise _error("mesh", "The surface has no usable radius.", "面から有効な半径を求められません。")
        return {"positions": positions, "faces": faces}, points, center, radius
    finally:
        evaluated.to_mesh_clear()


def _camera_dict(camera, width, height):
    if set(camera) - _CAMERA_KEYS or not {"position", "target", "up", "fov"} <= camera.keys():
        raise _error("camera", "Specify position, target, up, and horizontal fov for the camera.",
                     "カメラには position、target、up、水平画角 fov を指定してください。")
    width, height = camera.get("width", width), camera.get("height", height)
    _dimensions(width, height)
    position, target, up = (_vec(camera[key], "camera", key) for key in ("position", "target", "up"))
    fov = _real(camera["fov"], "camera", "fov")
    if not 0 < fov < pi:
        raise _error("camera", "The horizontal field of view must be between 0 and π radians.",
                     "水平画角には0より大きくπより小さいラジアン値を指定してください。")
    forward = Vector(tuple(b - a for a, b in zip(position, target, strict=True)))
    up_vector = Vector(up)
    if (not isfinite(forward.length) or not isfinite(up_vector.length)
            or not forward.length or not up_vector.length
            or forward.normalized().cross(up_vector.normalized()).length < 1e-6):
        raise _error("camera", "The camera needs a viewing direction and a non-parallel up vector.",
                     "カメラには視線方向と、それに平行でない上方向が必要です。")
    return dict(position=position, target=target, up=up, fov=fov, width=width, height=height)


def _object_camera(camera, context, depsgraph, points, width, height):
    if (not isinstance(camera, bpy.types.Object) or camera.type != "CAMERA"
            or context.view_layer.objects.get(camera.name) != camera):
        raise _error("camera", "Choose a camera in the current view layer.",
                     "現在のビューレイヤーにあるカメラを指定してください。")
    evaluated = camera.evaluated_get(depsgraph)
    data = evaluated.data
    if data.type != "PERSP" or data.shift_x or data.shift_y or data.dof.use_dof:
        raise _error("camera", "Use a perspective camera with zero lens shift and depth of field disabled.",
                     "レンズシフトがゼロで被写界深度を無効にした透視カメラを使用してください。")
    render = context.scene.render
    if render.use_multiview or render.use_border or render.pixel_aspect_x != render.pixel_aspect_y:
        raise _error("camera", "Use a single, uncropped camera view with square pixels.",
                     "単眼でレンダー範囲を切り抜かず、正方形の画素を使用してください。")

    projection = camera.calc_matrix_camera(depsgraph, x=width, y=height, scale_x=1.0, scale_y=1.0)
    sx, sy = projection[0][0], projection[1][1]
    if (not isfinite(sx) or not isfinite(sy) or sx <= 0 or sy <= 0
            or not isclose(sy / sx, width / height, rel_tol=1e-5)):
        raise _error("camera", "The camera projection cannot be represented by a centered perspective view.",
                     "カメラの投影を中心がずれていない透視投影として扱えません。")

    matrix = evaluated.matrix_world
    axes = [axis.copy() for axis in matrix.to_3x3().col]
    if any(not isfinite(axis.length) or axis.length == 0 for axis in axes):
        raise _error("camera", "The camera transform has a missing or invalid axis.",
                     "カメラの変換に欠損または不正な軸があります。")
    right, up, back = (axis.normalized() for axis in axes)
    if (max(abs(right.dot(up)), abs(up.dot(back)), abs(back.dot(right))) > 1e-5
            or right.cross(up).dot(back) <= 0):
        raise _error("camera", "Camera shear and mirror transforms are unsupported.",
                     "せん断や鏡映の変換があるカメラには対応していません。")
    unit = context.scene.unit_settings.scale_length
    position = tuple(value * unit for value in matrix.translation)
    forward = -back
    # The report samples a pinhole camera without near and far planes.
    if any(not data.clip_start * unit <= sum((p - c) * d for p, c, d in zip(point, position, forward, strict=True))
           <= data.clip_end * unit for point in points):
        raise _error("camera", "The camera clipping planes cut off part or all of the subject.",
                     "対象の一部または全部がカメラのクリップ範囲から外れています。")
    target = tuple(a + b for a, b in zip(position, forward, strict=True))
    return _camera_dict(dict(position=position, target=target, up=tuple(up), fov=2 * atan(1 / sx)),
                        width, height)


def _camera(camera, context, depsgraph, points, center, radius, width, height):
    if isinstance(camera, dict):
        return _camera_dict(camera, width, height)
    _dimensions(width, height)
    if camera is None:
        camera = context.scene.camera
    if camera is not None:
        return _object_camera(camera, context, depsgraph, points, width, height)
    fov = 0.5
    half_short = atan(tan(fov / 2) * min(1.0, height / width))
    offset = radius / sin(0.9 * half_short)
    direction = Vector((0.0, -4.0, 1.0)).normalized()
    position = tuple(c + offset * d for c, d in zip(center, direction, strict=True))
    return _camera_dict(dict(position=position, target=center, up=_WORLD_UP, fov=fov), width, height)


def _rig_up(center, camera):
    to_camera = Vector(tuple(b - a for a, b in zip(center, camera["position"], strict=True)))
    if not isfinite(to_camera.length) or not to_camera.length:
        raise _error("camera", "The camera cannot be at the center of the subject.",
                     "カメラを対象の中心に置くことはできません。")
    direction = to_camera.normalized()
    # A world-up pole has no horizontal direction. Use a camera axis there.
    for candidate in (_WORLD_UP, camera["up"], (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)):
        up = Vector(candidate).normalized()
        if abs(direction.dot(up)) < 0.999999:
            return tuple(up)


def _layout(spec):
    kind = spec.get("kind")
    role = spec.get("role")
    if kind not in _KINDS or role not in _ROLES:
        raise _error("rig", "The rig returned an unsupported light type or role.",
                     "配置結果に対応していない灯りの種類または役割があります。")
    z = -Vector(_vec(spec.get("direction"), "rig", "direction"))
    if not z.length or not isfinite(z.length):
        raise _error("rig", "A light has no usable direction.", "灯りの向きが不正です。")
    z.normalize()
    x = Vector(_vec(spec.get("axis_u"), "rig", "axis_u"))
    x = x - z * x.dot(z)
    if not isfinite(x.length) or x.length < 1e-8:
        if kind == "area":
            raise _error("rig", "An area light needs a transverse axis.", "面光源には照射方向と交差する横軸が必要です。")
        axis = Vector((1, 0, 0) if abs(z.x) < 0.9 else (0, 1, 0))
        x = axis - z * axis.dot(z)
    x.normalize()
    y = z.cross(x)
    p = _vec(spec.get("position"), "rig", "position")
    matrix = Matrix(tuple(tuple(v[i] for v in (x, y, z, p)) for i in range(3)) + ((0, 0, 0, 1),))

    values = dict(normalize=True, use_shadow=True, use_temperature=False, exposure=0.0,
                  use_custom_distance=False, diffuse_factor=1.0, specular_factor=1.0,
                  transmission_factor=1.0, volume_factor=1.0,
                  energy=_real(spec.get("power"), "rig", "power"),
                  color=_vec(spec.get("color"), "rig", "color"))
    if values["energy"] < 0 or min(values["color"]) < 0:
        raise _error("rig", "Light power and color components must be nonnegative.",
                     "灯りの電力と色の各成分は0以上にしてください。")
    if kind in ("point", "spot"):
        values["shadow_soft_size"] = 0.0
    if kind == "spot":
        angle = _real(spec.get("spot_angle"), "rig", "spot_angle")
        blend = _real(spec.get("spot_blend"), "rig", "spot_blend")
        if not pi / 180 <= angle <= pi or not 0 <= blend <= 1:
            raise _error("rig", "The spot angle or blend is outside the supported range.",
                         "スポットの角度またはぼかしが使用範囲外です。")
        values.update(spot_size=angle, spot_blend=blend, use_square=False)
    if kind == "sun":
        values["angle"] = 0.0
    if kind == "area":
        shape = spec.get("shape")
        size = _real(spec.get("size_u"), "rig", "size_u")
        if shape not in ("rect", "disk") or size <= 0:
            raise _error("rig", "An area light needs a rectangle or disk with a positive size.",
                         "面光源は寸法が正の長方形か円形にしてください。")
        values.update(shape="RECTANGLE" if shape == "rect" else "DISK", size=size, spread=pi)
        if shape == "rect":
            size_y = _real(spec.get("size_v"), "rig", "size_v")
            if size_y <= 0:
                raise _error("rig", "The rectangle height must be positive.", "長方形の高さは正の値にしてください。")
            values["size_y"] = size_y
    return _text(*_ROLES[role]), _KINDS[kind], matrix, values


def _run_backend(function, stage, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except ValueError as cause:
        en = getattr(cause, "reason_en", None) or f"The lighting calculation rejected the input. {cause}"
        ja = getattr(cause, "reason_ja", None) or f"照明の計算が入力を受け付けませんでした。{cause}"
        report = getattr(cause, "report", None)
        raise _error(stage, en, ja, report=report if isinstance(report, dict) else None) from cause


def plan_object_lights(obj, *, camera=None, context=None, width=96, height=72, rig=None, settings=None):
    """Plan from the evaluated world-space triangles and one perspective camera.

    Positions and distances in a camera dictionary and the result use metres.
    A camera dictionary may supply its own width and height. The scene camera
    is used when camera is None. With no scene camera, frame the mesh bounds.
    Report settings are forwarded as given. Planning creates no scene data.
    """
    context = bpy.context if context is None else context
    if (not isinstance(obj, bpy.types.Object) or obj.type != "MESH" or obj.mode != "OBJECT"
            or context.mode != "OBJECT" or context.view_layer is None
            or context.view_layer.objects.get(obj.name) != obj):
        raise _error("mesh", "Choose a mesh in the current view layer in Object Mode.",
                     "オブジェクトモードで現在のビューレイヤーにあるメッシュを指定してください。")
    rig = _options(rig, "rig", _RIG_KEYS)
    settings = _options(settings, "report", _REPORT_KEYS)
    if "white" in settings and _real(settings["white"], "report", "white") <= 0:
        raise _error("report", "The white threshold must be positive.", "白の判定値は正の値にしてください。")
    try:
        depsgraph = context.evaluated_depsgraph_get()
        unit = context.scene.unit_settings.scale_length
        mesh, points, center, radius = _read_mesh(obj, depsgraph, unit)
        frame = _camera(camera, context, depsgraph, points, center, radius, width, height)
        lights = _run_backend(three_point_lights, "rig", center, radius, frame["position"],
                              up=_rig_up(center, frame), **rig)
        if (not isinstance(lights, list) or len(lights) != 3 or not all(isinstance(light, dict) for light in lights)
                or sorted(str(light.get("role")) for light in lights) != ["back", "fill", "key"]):
            raise _error("rig", "The rig must return one key, fill, and back light.",
                         "配置結果には主光、補助光、背面光が1灯ずつ必要です。")
        report = _run_backend(lighting_report, "report", mesh, lights, frame, **settings)
        if (not isinstance(report, dict) or report.get("status") != "done"
                or type(report.get("passed")) is not bool or not isinstance(report.get("lights"), list)
                or len(report["lights"]) != 3):
            raise _error("report", "The lighting check did not return a complete report.",
                         "照明検査の結果がそろっていません。", report=report if isinstance(report, dict) else None)
    except (RuntimeError, ReferenceError, OverflowError) as cause:
        raise _error("plan", f"The lighting plan could not be calculated. {cause}",
                     f"照明の配置を計算できませんでした。{cause}") from cause
    return dict(lights=lights, camera=frame, report=report, center=center, radius=radius)


def _matches(actual, expected):
    if type(expected) is float:
        return isclose(actual, expected, rel_tol=1e-6)
    if isinstance(expected, tuple):
        return all(_matches(a, b) for a, b in zip(actual, expected, strict=True))
    return actual == expected


def apply_object_lights(obj, **options):
    """Publish three new lights only after a passing report.

    A refusal raises ValueError with the measurements and cause in .report.
    """
    result = plan_object_lights(obj, **options)
    report = result["report"]
    if not report["passed"]:
        raise _error("report", "The lighting plan did not pass its checks.",
                     "照明の配置が検査に合格しませんでした。", report=report, status="done")
    context = options.get("context")
    context = bpy.context if context is None else context
    parent = context.scene.collection
    if not parent.is_editable:
        raise _error("apply", "The current scene is not editable.",
                     "現在のシーンは編集できません。", report=report)
    try:
        # Rendering uses raw scene coordinates. Keep the report in metres and
        # convert position, size and inverse-square power together for display.
        unit = context.scene.unit_settings.scale_length
        specs = result["lights"]
        if unit != 1.0:
            specs = rescale_lights(specs, (0.0, 0.0, 0.0), 1.0 / unit)
            if len(specs) != 3:
                raise ValueError("Invalid unit scale")
        lamps = [_layout(spec) for spec in specs]
    except (ValueError, OverflowError, TypeError) as cause:
        en = getattr(cause, "reason_en", None) or f"Light settings cannot be represented. {cause}"
        ja = getattr(cause, "reason_ja", None) or f"灯りの設定を表現できません。{cause}"
        raise _error("apply", en, ja, report=report) from cause

    collection = None
    objects, data_blocks = [], []
    linked = False
    try:
        collection = bpy.data.collections.new(_text("Three-Point Lighting", "三灯照明"))
        for name, kind, matrix, settings in lamps:
            data = bpy.data.lights.new(name, kind)
            data_blocks.append(data)
            for prop, value in settings.items():
                setattr(data, prop, value)
            if any(not _matches(getattr(data, prop), value) for prop, value in settings.items()):
                raise _error("apply", "A light value was clamped or could not be stored.",
                             "灯りの設定値が制限されたか、保存できませんでした。", report=report)
            lamp = bpy.data.objects.new(name, data)
            objects.append(lamp)
            lamp.matrix_world = matrix
            collection.objects.link(lamp)
        parent.children.link(collection)
        linked = True
    except (ValueError, RuntimeError, ReferenceError, OverflowError, TypeError, AttributeError) as cause:
        if getattr(cause, "report", None) is not None:
            raise
        raise _error("apply", f"The lights could not be created. {cause}",
                     f"灯りを作成できませんでした。{cause}", report=report) from cause
    finally:
        if not linked:
            if collection is not None:
                bpy.data.collections.remove(collection, do_unlink=True)
            for lamp in objects:
                bpy.data.objects.remove(lamp, do_unlink=True)
            for data in data_blocks:
                bpy.data.lights.remove(data, do_unlink=True)
    return {**result, "collection": collection}
