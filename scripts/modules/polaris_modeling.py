# SPDX-License-Identifier: GPL-3.0-or-later
"""Measured first-wall cuts with editable Blender Boolean modifiers."""

from array import array
from dataclasses import dataclass
import math

import bpy
import bmesh
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree

try:
    from _bpy import polaris_panel_plan as _plan
except ImportError:
    _plan = None

version_string = "0.29.15"
available = _plan is not None


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


_LENGTH_NAMES = {
    'KILOMETERS': 'km', 'METERS': 'm', 'CENTIMETERS': 'cm',
    'MILLIMETERS': 'mm', 'MICROMETERS': 'µm',
    'MILES': 'mi', 'FEET': 'ft', 'INCHES': 'in', 'THOU': 'thou',
}


def _length(context, value):
    units = context.scene.unit_settings
    if units.system == 'NONE':
        return f"{value:.6g}"
    value *= units.scale_length
    suffix = _LENGTH_NAMES.get(units.length_unit)
    if suffix:
        step = bpy.utils.units.to_value(units.system, 'LENGTH', '1 ' + suffix)
        return f"{value / step:.6g} {suffix}"
    return bpy.utils.units.to_string(units.system, 'LENGTH', value, precision=6)


_ERRORS = (
    ("", ""),
    ("Check the dimensions and model scale", "寸法とモデルの縮尺を確認してください"),
    ("The full opening must fit on a flat face", "開口部全体が平らな面に収まるようにしてください"),
    ("The back of the first wall is incomplete", "手前の板の裏面が途切れています"),
    ("There is no safe clearance for the cutter", "切り抜き型を入れる隙間が足りません"),
    ("The wall is thinner than the requested reserve", "指定した残り厚さを確保できません"),
    ("The footprint crosses a step or another surface", "切り抜く範囲に段差か別の面があります"),
)


class PanelError(ValueError):
    """A stable reason code and an explanation in the interface language."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


_CODES = ("ok", "dimensions", "outside_face", "incomplete_wall",
          "clearance", "too_thin", "ambiguous")


@dataclass(frozen=True)
class Plan:
    face: int
    origin: Vector
    x: Vector
    y: Vector
    normal: Vector
    thickness_min: float
    thickness_max: float
    clearance: float
    lead: float
    depth: float
    removal: float
    remaining: float
    initial_volume: float
    options: dict
    face_vertices: tuple
    guards: tuple

    def report(self):
        """JSON-compatible measurements. The gap is null if no backing was found."""
        return dict(face=self.face, thickness_min=self.thickness_min,
                    thickness_max=self.thickness_max,
                    clearance=self.clearance if self.clearance >= 0 else None,
                    depth=self.depth, remaining=self.remaining, lead=self.lead,
                    initial_volume=self.initial_volume, removal=self.removal,
                    protected=[guard.name for guard in self.guards])


def _volume(mesh, determinant):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        if not bm.faces or any(not e.is_manifold or not e.is_contiguous for e in bm.edges):
            raise PanelError("open_mesh", _text("Expected a closed, consistently oriented solid", "面の向きが揃った閉じた立体が必要です"))
        if any(not v.is_manifold for v in bm.verts):
            raise PanelError("non_manifold", _text("The mesh has a non-manifold vertex", "複数の面が不正に接する頂点があります"))
        volume = bm.calc_volume(signed=True) * abs(determinant)
        if not math.isfinite(volume) or volume <= 0:
            raise PanelError("normals", _text("Check the face normals", "面の向きを確認してください"))
        return volume
    finally:
        bm.free()


def _face_index(mesh, requested):
    if requested < 0:
        selected = [f.index for f in mesh.polygons if f.select]
        requested = selected[0] if len(selected) == 1 else mesh.polygons.active
    if requested < 0 or requested >= len(mesh.polygons):
        raise PanelError("face", _text("Choose a face on the evaluated mesh", "加工後のメッシュの面を一つ指定してください"))
    return requested


def _add_protection(buffer, guard, position, center, x, y, normal, width, height):
    # The two translations are subtracted first to keep sub-millimetre gaps
    # when both objects are far from the scene origin.
    matrix = guard.matrix_world.to_3x3()
    offset = (guard.matrix_world.translation - position) - center
    bounds = [matrix @ Vector(corner) + offset for corner in guard.bound_box]
    for axis, half in ((x, width * 0.5), (y, height * 0.5)):
        distances = [axis.dot(point) for point in bounds]
        if min(distances) > half or max(distances) < -half:
            return
    mesh = guard.data
    mesh.calc_loop_triangles()
    if len(buffer) // 9 + len(mesh.loop_triangles) > 500000:
        raise PanelError("limit", _text("Select fewer parts to protect", "保護する部品を減らしてください"))
    points = []
    for vertex in mesh.vertices:
        p = matrix @ vertex.co + offset
        points.append((x.dot(p), y.dot(p), -normal.dot(p)))
    for tri in mesh.loop_triangles:
        for vertex in tri.vertices:
            buffer.extend(points[vertex])


def _workpiece(context, obj):
    if _plan is None:
        raise RuntimeError("Polaris Boolean is disabled in this build")
    if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or obj.mode != 'OBJECT':
        raise PanelError("object_mode", _text("Choose a mesh in Object Mode", "オブジェクトモードでメッシュを選択してください"))
    if context.view_layer.objects.get(obj.name) != obj:
        raise PanelError("missing_host", _text("The workpiece is outside this view layer", "加工対象がこのビューレイヤーにありません"))
    context.view_layer.update()
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.data
    linear = evaluated.matrix_world.to_3x3()
    determinant = linear.determinant()
    if not math.isfinite(determinant) or determinant == 0.0:
        raise PanelError(_CODES[1], _text(*_ERRORS[1]))
    if len(mesh.loops) - 2 * len(mesh.polygons) > 500000 or len(mesh.vertices) > 1500000:
        raise PanelError("limit", _text("Select a smaller part", "より小さな部品を指定してください"))
    return depsgraph, evaluated, mesh, linear, determinant


def _axes(mesh, face, linear, axis_index):
    normal = (linear.inverted().transposed() @ face.normal).normalized()
    edges = [linear @ (mesh.vertices[b].co - mesh.vertices[a].co)
             for a, b in zip(face.vertices, list(face.vertices[1:]) + [face.vertices[0]])]
    if axis_index == -1:
        axis_index = max(range(len(edges)), key=lambda i: edges[i].length_squared)
    if not 0 <= axis_index < len(edges):
        raise PanelError("reference", _text("The reference edge has changed", "基準にした辺が変わりました"))
    x = edges[axis_index]
    x = (x - x.dot(normal) * normal).normalized()
    if x.length_squared < 0.9 or normal.length_squared < 0.9:
        raise PanelError(_CODES[1], _text(*_ERRORS[1]))
    return axis_index, x, normal.cross(x).normalized(), normal


def locate_panel(context, obj, ray_origin, ray_direction, *, centered=False):
    """Convert a world-space ray into face and placement arguments for measure_panel."""
    _, evaluated, mesh, linear, _ = _workpiece(context, obj)
    inv = linear.inverted()
    start = inv @ (Vector(ray_origin) - evaluated.matrix_world.translation)
    direction = inv @ Vector(ray_direction)
    if (not all(math.isfinite(v) for p in (start, direction) for v in p)
            or direction.length_squared == 0 or not mesh.polygons):
        raise PanelError("ray", _text("Choose a valid view ray", "視線の始点と方向を確認してください"))
    # Object.ray_cast can return an original face index. Use the same evaluated
    # polygons as the measurement, including faces made by earlier modifiers.
    tree = BVHTree.FromPolygons([v.co for v in mesh.vertices], [p.vertices[:] for p in mesh.polygons])
    hit, _, index, _ = tree.ray_cast(start, direction.normalized())
    if hit is None:
        raise PanelError("miss", _text("Click a face on the active object", "加工するオブジェクトの面を選んでください"))
    face = mesh.polygons[index]
    _, x, y, _ = _axes(mesh, face, linear, -1)
    delta = linear @ (hit - face.center)
    return dict(face_index=index, offset_x=0.0 if centered else delta.dot(x),
                offset_y=0.0 if centered else delta.dot(y))


def measure_panel(context, obj, *, face_index=-1, width, height, depth=0.0, reserve=0.0,
                  through=True, offset_x=0.0, offset_y=0.0, angle=0.0, protect=(), axis_index=-1):
    """Measure in scene units. Any other meshes in protect act as two-sided stops."""
    # Validate values before passing them to mathutils or saving an editable recipe.
    dimensions = (width, height, depth, reserve, offset_x, offset_y, angle)
    if (any(type(v) not in (int, float) or not abs(v) <= 3.4028234e38 for v in dimensions)
            or type(through) is not bool or type(face_index) is not int or type(axis_index) is not int
            or face_index < -1 or axis_index < -1):
        raise PanelError(_CODES[1], _text(*_ERRORS[1]))
    depsgraph, evaluated, mesh, linear, determinant = _workpiece(context, obj)
    face_index = _face_index(mesh, face_index)
    face = mesh.polygons[face_index]
    axis_index, x, y, normal = _axes(mesh, face, linear, axis_index)
    inv = linear.inverted()
    # Rotate the cut around the chosen point, not around the face center.
    origin = face.center + inv @ (offset_x * x + offset_y * y)
    x = Quaternion(normal, angle) @ x
    y = normal.cross(x).normalized()
    tolerance = max(1e-9, 1e-6 * max(width, height, (linear @ origin).length))
    points = []
    for vertex in mesh.vertices:
        p = linear @ (vertex.co - origin)
        points.append((x.dot(p), y.dot(p), -normal.dot(p)))
    if any(abs(points[v][2]) > tolerance for v in face.vertices):
        raise PanelError(_CODES[2], _text(*_ERRORS[2]))
    mesh.calc_loop_triangles()
    triangles = array('d')
    for tri in mesh.loop_triangles:
        a, b, c = tri.vertices
        if determinant < 0:
            b, c = c, b
        for index in (a, b, c):
            triangles.extend(points[index])
    count = len(triangles) // 9
    guards = tuple(dict.fromkeys(g for g in protect if g != obj))
    for guard in guards:
        if not isinstance(guard, bpy.types.Object) or guard.type != 'MESH' or context.view_layer.objects.get(guard.name) != guard:
            raise PanelError("missing_guard", _text("A protected mesh is missing from this view layer", "保護するメッシュがこのビューレイヤーにありません"))
        _add_protection(triangles, guard.evaluated_get(depsgraph), evaluated.matrix_world.translation,
                        linear @ origin, x, y, normal, width, height)
    volume = _volume(mesh, determinant)
    code, *values = _plan(triangles, count, width, height, depth, reserve, through, tolerance)
    if code:
        raise PanelError(_CODES[code], _text(*_ERRORS[code]))
    options = dict(face_index=face_index, axis_index=axis_index, width=width, height=height,
                   depth=depth, reserve=reserve, through=through, offset_x=offset_x,
                   offset_y=offset_y, angle=angle)
    return Plan(face_index, origin, inv @ x, inv @ y, inv @ normal, *values,
                volume, options, tuple(face.vertices), guards)


def _tool_shape(plan):
    # Keep the cutter in the host's local space. It follows later transforms,
    # including nonuniform scale, without baking changes into the source mesh.
    width, height = plan.options["width"], plan.options["height"]
    coordinates = [sx * width * 0.5 * plan.x + sy * height * 0.5 * plan.y + z * plan.normal
                   for z in (-plan.depth, plan.lead)
                   for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    if plan.x.cross(plan.y).dot(plan.normal) < 0:
        faces = [tuple(reversed(face)) for face in faces]
    return coordinates, faces


def _verify(context, obj, plan):
    context.view_layer.update()
    result = obj.evaluated_get(context.evaluated_depsgraph_get())
    removed = plan.initial_volume - _volume(result.data, result.matrix_world.to_3x3().determinant())
    if removed <= 0 or not math.isclose(removed, plan.removal, rel_tol=0.0005, abs_tol=1e-15):
        raise PanelError("volume", _text("Cut volume disagrees with the measurement", "切削量が予測と合わないため元に戻しました"))
    return removed


def _shape_record(cutter):
    return [number for mat in (cutter.matrix_basis, cutter.matrix_parent_inverse)
            for row in mat for number in row] + [
        number for vertex in cutter.data.vertices for number in vertex.co
    ]


def _apply(context, obj, plan):
    coordinates, faces = _tool_shape(plan)
    mesh = bpy.data.meshes.new("Panel cutter")
    cutter = modifier = None
    try:
        mesh.from_pydata(coordinates, [], faces)
        mesh.update()
        cutter = bpy.data.objects.new(obj.name + " · Panel cutter", mesh)
        cutter.parent = obj
        cutter.location = plan.origin
        cutter.display_type = 'WIRE'
        cutter.hide_render = True
        context.collection.objects.link(cutter)
        modifier = obj.modifiers.new("Measured panel cut", 'BOOLEAN')
        modifier.operation = 'DIFFERENCE'
        modifier.solver = 'EXACT'
        modifier.object = cutter
        removed = _verify(context, obj, plan)
        # Keep object references so a renamed backing plate is still protected.
        cutter["_polaris_cut"] = dict(options=plan.options, vertices=list(plan.face_vertices),
                                      guards=len(plan.guards), shape=_shape_record(cutter))
        for i, guard in enumerate(plan.guards):
            cutter["_polaris_cut"][f"guard_{i}"] = guard
        cutter["polaris_last_depth"] = plan.depth
        cutter["polaris_face_at_creation"] = plan.face
        for key in ("thickness_min", "thickness_max", "clearance", "depth", "remaining"):
            cutter["polaris_" + key + "_at_creation"] = getattr(plan, key)
        cutter["polaris_removed_volume_at_creation"] = removed
        return cutter
    except Exception:
        if modifier is not None:
            obj.modifiers.remove(modifier)
        if cutter is not None:
            bpy.data.objects.remove(cutter, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        context.view_layer.update()
        raise


def cut_panel(context, obj, **options):
    """Measure again before applying. Return the editable cutter and verified plan."""
    if isinstance(obj, bpy.types.Object) and not obj.is_editable:
        raise PanelError("read_only", _text("The workpiece is read-only", "加工対象は読み取り専用です"))
    plan = measure_panel(context, obj, **options)
    return _apply(context, obj, plan), plan


def _last_cut(obj):
    if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or obj.mode != 'OBJECT':
        return None
    host = obj.parent if "_polaris_cut" in obj else obj
    if host is None or host.type != 'MESH' or not host.modifiers or not host.is_editable:
        return None
    mod = host.modifiers[-1]
    if (mod.type != 'BOOLEAN' or mod.operation != 'DIFFERENCE' or mod.solver != 'EXACT'
            or mod.operand_type != 'OBJECT' or not mod.show_viewport or not mod.object):
        return None
    cutter = mod.object
    if (cutter.type != 'MESH' or cutter.parent != host or "_polaris_cut" not in cutter
            or obj not in (cutter, host)):
        return None
    return host, mod, cutter


def _read_recipe(cutter, host):
    """Reject partial records before temporarily disabling the modifier."""
    spec = cutter["_polaris_cut"]
    try:
        options = spec["options"].to_dict()
        count = spec["guards"]
        if type(count) is not int or not 0 <= count <= len(spec):
            raise ValueError
        if {key for key in spec.keys() if key.startswith("guard_")} != {
                f"guard_{i}" for i in range(count)}:
            raise ValueError
        guards = tuple(spec[f"guard_{i}"] for i in range(count))
        if any(g in (cutter, host) for g in guards) or len(set(guards)) != count:
            raise ValueError
        vertices = tuple(spec["vertices"])
        shape = list(spec["shape"])
        if len(shape) != 56 or not all(math.isfinite(v) for v in shape):
            raise ValueError
        if len(vertices) < 3 or any(type(v) is not int or v < 0 for v in vertices):
            raise ValueError
        lengths = {"width", "height", "depth", "reserve", "offset_x", "offset_y", "angle"}
        if set(options) != lengths | {"face_index", "axis_index", "through"}:
            raise ValueError
        if any(type(options[key]) not in (int, float) or not math.isfinite(options[key])
               for key in lengths):
            raise ValueError
        if type(options["through"]) is not bool or any(
                type(options[key]) is not int or options[key] < 0 for key in ("face_index", "axis_index")):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise PanelError("recipe", _text("Check the saved measurements and protected parts",
                                         "保存した計測条件と保護部品を確認してください")) from None
    return spec, options, guards, vertices, shape


def refit_panel(context, obj):
    """Resize a retained, unedited cutter without adding a second modifier."""
    target = _last_cut(obj)
    if not target:
        raise PanelError("not_measured", _text("Choose the last measured cut or its host", "最後に測った型かその加工対象を選んでください"))
    host, mod, cutter = target
    if not host.is_editable:
        raise PanelError("read_only", _text("The workpiece is read-only", "加工対象は読み取り専用です"))
    context.view_layer.update()
    spec, options, guards, vertices, shape = _read_recipe(cutter, host)
    mesh = cutter.data
    owners = bpy.data.user_map(subset={cutter}, value_types={'OBJECT'}).get(cutter, set())
    if (not cutter.is_editable or not mesh.is_editable or mesh.users != 1 or owners - {host}
            or sum(getattr(m, "object", None) == cutter for m in host.modifiers) != 1
            or cutter.parent_type != 'OBJECT' or cutter.modifiers or cutter.constraints
            or cutter.animation_data or mesh.shape_keys
            or mesh.animation_data or cutter.mode != 'OBJECT' or len(mesh.vertices) != 8
            or _shape_record(cutter) != shape):
        raise PanelError("manual_edit", _text("The cutter was edited or shared. Its shape was kept",
                               "手直しか共有のある型はそのまま残しました"))

    # Evaluate the uncut stack, and restore visibility on every exit path.
    mod.show_viewport = False
    try:
        plan = measure_panel(context, host, **options, protect=guards)
    finally:
        mod.show_viewport = True
        context.view_layer.update()
    coordinates, faces = _tool_shape(plan)
    if vertices != plan.face_vertices or faces != [tuple(p.vertices) for p in mesh.polygons]:
        raise PanelError("reference", _text("The reference face or cutter topology changed", "基準面か型の構成が変わりました"))
    old_position = cutter.location.copy()
    old_vertices = [v.co.copy() for v in mesh.vertices]

    def place(position, points):
        cutter.location = position
        for vertex, point in zip(mesh.vertices, points, strict=True):
            vertex.co = point
        mesh.update()

    try:
        place(plan.origin, coordinates)
        _verify(context, host, plan)
    except Exception:
        place(old_position, old_vertices)
        context.view_layer.update()
        raise
    spec["shape"] = _shape_record(cutter)
    cutter["polaris_last_depth"] = plan.depth
    return plan
