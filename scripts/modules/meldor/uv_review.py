# SPDX-License-Identifier: GPL-3.0-or-later
"""Review an existing UV layer and optionally preview a tangent-space normal image."""

from array import array
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from .shots import _aim, _frame, _publish, _rig, _temporary_scene, _vector, _write, parse_plan


__all__ = ["uv_review"]

_MIN_LAYOUT = 64
_MAX_LAYOUT = 2048
_MAX_CORNERS = 524_288
_MAX_LINE_STEPS = 16_777_216
_MAX_NORMAL_SIDE = 4096
_MAX_NORMAL_PIXELS = 8_388_608
_MAX_NORMAL_FILE = 96 * 1024 * 1024
_EDGE = array("f", [0.95, 0.85, 0.45, 1])
_GRID = array("f", [0.17, 0.20, 0.24, 1])
_BORDER = array("f", [0.37, 0.44, 0.51, 1])
_U_AXIS = array("f", [0.86, 0.32, 0.32, 1])
_V_AXIS = array("f", [0.36, 0.79, 0.45, 1])


def _options(uv_map, layout_size, normal_strength, resolution, view):
    if uv_map is not None and (not isinstance(uv_map, str) or not uv_map or "\0" in uv_map):
        raise ValueError("uv_map must be a UV layer name")
    if type(layout_size) is not int or not _MIN_LAYOUT <= layout_size <= _MAX_LAYOUT:
        raise ValueError("layout_size must be an integer from 64 to 2048")
    if type(normal_strength) not in (float, int) or not 0 <= normal_strength <= 10:
        raise ValueError("normal_strength must be a finite number from 0 to 10")
    return parse_plan({"shots": [
        {"name": "uv_grid", "view": view, "resolution": resolution}
    ]})[0]


def _normal_size(width, height):
    if (not 1 <= width <= _MAX_NORMAL_SIDE or not 1 <= height <= _MAX_NORMAL_SIDE
            or width * height > _MAX_NORMAL_PIXELS):
        raise ValueError("normal image exceeds the size limit")
    return width, height


def _normal_png(path):
    if path.suffix.lower() != ".png" or not path.is_file():
        raise ValueError("normal_image must name a local PNG file")
    if path.stat().st_size > _MAX_NORMAL_FILE:
        raise ValueError("normal image file exceeds 96 MiB")
    with path.open("rb") as stream:
        header = stream.read(33)
    if len(header) != 33 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR":
        raise ValueError("invalid normal image PNG header")
    width, height, bits, color_type = struct.unpack_from(">IIBB", header, 16)
    if bits not in (8, 16) or color_type not in (2, 6):
        raise ValueError("normal PNG must contain 8-bit or 16-bit RGB or RGBA")
    return _normal_size(width, height)


def _local_path(bpy, value):
    if not isinstance(value, (str, Path)) or not str(value).strip() or "\0" in str(value):
        raise ValueError("expected a nonempty local path")
    return Path(bpy.path.abspath(str(value))).absolute()


def _normal_source(bpy, value):
    if value is None:
        return None, None
    if isinstance(value, bpy.types.Image):
        if (value.source not in {"FILE", "GENERATED"} or not value.has_data
                or value.channels not in (3, 4)):
            raise ValueError("normal_image must contain one loaded RGB or RGBA image")
        if value.colorspace_settings.name != "Non-Color":
            raise ValueError("use a Non-Color image or pass its PNG path")
        return value, _normal_size(*value.size)
    if isinstance(value, (str, Path)):
        path = _local_path(bpy, value)
        return path, _normal_png(path)
    raise ValueError("normal_image must be a PNG path or a loaded Non-Color image")


def _load_normal(bpy, own, source, size):
    if not isinstance(source, Path):
        return source
    # Never change a loaded copy that another material may already reference.
    image = own(bpy.data.images.load(str(source), check_existing=False))
    if tuple(image.size) != size or image.channels not in (3, 4):
        raise ValueError("normal image dimensions or color channels changed during load")
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    return image


def _read_uv(mesh, uv_map):
    layer = mesh.uv_layers.active if uv_map is None else mesh.uv_layers.get(uv_map)
    if layer is None:
        raise ValueError("the evaluated mesh has no requested UV layer")
    corners = len(mesh.loops)
    faces = len(mesh.polygons)
    if not 3 <= corners <= _MAX_CORNERS or not 1 <= faces <= corners // 3:
        raise ValueError("empty mesh or too many UV corners")
    if len(layer.uv) != corners:
        raise ValueError("UV corner count differs from mesh loop count")
    xy = array("f", [0.0]) * (2 * corners)
    starts = array("i", [0]) * faces
    layer.uv.foreach_get("vector", xy)
    mesh.polygons.foreach_get("loop_start", starts)
    starts.append(corners)
    if starts[0] != 0 or any(starts[i + 1] - starts[i] < 3 for i in range(faces)):
        raise ValueError("invalid polygon loop ranges")
    if any(not math.isfinite(value) or abs(value) > 1e6 for value in xy):
        raise ValueError("UV coordinates must be finite and within magnitude 1000000")
    return layer.name, xy, starts


def _layout(xy, starts, size):
    """Plot the existing UV edges in one scale, with a visible 0–1 reference tile."""
    u, v = xy[0::2], xy[1::2]
    lo_u, hi_u, lo_v, hi_v = min(u), max(u), min(v), max(v)
    outside = sum(not (0 <= a <= 1 and 0 <= b <= 1) for a, b in zip(u, v))
    left, right = min(0, lo_u), max(1, hi_u)
    bottom, top = min(0, lo_v), max(1, hi_v)
    margin = max(4, size // 32)
    scale = (size - 1 - 2 * margin) / max(right - left, top - bottom)
    middle_u, middle_v = (left + right) * 0.5, (bottom + top) * 0.5
    mid = (size - 1) * 0.5

    def at(a, b):
        return round(mid + (a - middle_u) * scale), round(mid + (b - middle_v) * scale)

    points = [at(a, b) for a, b in zip(u, v)]
    lines = set()
    steps = 0
    for start, end in zip(starts, starts[1:]):
        a = points[end - 1]
        for i in range(start, end):
            b = points[i]
            edge = (a, b) if a <= b else (b, a)
            if edge not in lines:
                lines.add(edge)
                steps += max(abs(b[0] - a[0]), abs(b[1] - a[1])) + 1
                if steps > _MAX_LINE_STEPS:
                    raise ValueError("UV layout exceeds the drawing work limit")
            a = b

    pixels = array("f", [0.07, 0.09, 0.12, 1]) * (size * size)

    def line(a, b, color):
        x, y = a
        x1, y1 = b
        dx, dy = abs(x1 - x), -abs(y1 - y)
        sx, sy = (1 if x < x1 else -1), (1 if y < y1 else -1)
        error = dx + dy
        while True:
            offset = (y * size + x) * 4
            pixels[offset:offset + 4] = color
            if x == x1 and y == y1:
                return
            double = 2 * error
            if double >= dy:
                error += dy
                x += sx
            if double <= dx:
                error += dx
                y += sy

    for i in range(1, 8):
        t = i / 8
        line(at(t, 0), at(t, 1), _GRID)
        line(at(0, t), at(1, t), _GRID)
    line(at(1, 0), at(1, 1), _BORDER)
    line(at(0, 1), at(1, 1), _BORDER)
    line(at(0, 0), at(1, 0), _U_AXIS)
    line(at(0, 0), at(0, 1), _V_AXIS)
    for a, b in lines:
        line(a, b, _EDGE)

    return pixels, dict(uv_bounds=(lo_u, lo_v, hi_u, hi_v), outside_unit_corners=outside,
                        corner_count=len(u), face_count=len(starts) - 1)


def _save_layout(bpy, own, pixels, size, path):
    image = own(bpy.data.images.new("UV Layout", width=size, height=size, alpha=True))
    image.pixels.foreach_set(pixels)
    image.update()
    image.file_format = "PNG"
    image.filepath_raw = str(path)
    image.save()
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError("UV layout was not saved")


def _input_object(bpy, obj, context):
    if not isinstance(obj, bpy.types.Object) or obj.type != "MESH":
        raise ValueError("obj must be a mesh object")
    if not context.scene or context.mode != "OBJECT":
        raise ValueError("review UVs in Object Mode")
    if context.view_layer.objects.get(obj.name) != obj:
        raise ValueError("obj must belong to the current view layer")
    if obj.instance_type != "NONE":
        raise ValueError("realize object instances before reviewing UVs")
    graph = context.evaluated_depsgraph_get()
    for instance in graph.object_instances:
        if instance.is_instance and instance.parent and instance.parent.original == obj:
            raise ValueError("realize modifier instances before reviewing UVs")
    source = obj.evaluated_get(graph)
    if not source.data.polygons:
        raise ValueError("the evaluated mesh has no faces")
    return graph, source


def _snapshot(bpy, scene, own, graph, source):
    from mathutils import Vector

    mesh = own(bpy.data.meshes.new_from_object(
        source, preserve_all_data_layers=True, depsgraph=graph,
    ))
    copy = own(bpy.data.objects.new("UV Review Subject", mesh))
    scene.collection.objects.link(copy)
    copy.matrix_world = source.matrix_world.copy()
    bounds = tuple(tuple(source.matrix_world @ Vector(p)) for p in source.bound_box)
    if len(bounds) != 8 or any(not _vector(p) for p in bounds):
        raise ValueError("invalid evaluated mesh bounds")
    return mesh, bounds


def _grid_material(bpy, own, mesh, uv_name):
    grid = own(bpy.data.images.new("UV Grid", width=1024, height=1024, alpha=False))
    grid.generated_type = "COLOR_GRID"
    material = own(bpy.data.materials.new("UV Review Material"))
    material.use_nodes = True
    tree = material.node_tree
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name
    checker = tree.nodes.new("ShaderNodeTexImage")
    checker.image = grid
    checker.extension = "REPEAT"
    bsdf = tree.nodes.get("Principled BSDF")
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.6
    tree.links.new(uv.outputs["UV"], checker.inputs["Vector"])
    tree.links.new(checker.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.materials.clear()
    mesh.materials.append(material)
    mesh.polygons.foreach_set("material_index", array("i", [0]) * len(mesh.polygons))
    return tree, uv, bsdf


def _apply_normal(tree, uv, bsdf, image, uv_name, strength):
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "EXTEND"
    mapped = tree.nodes.new("ShaderNodeNormalMap")
    mapped.space = "TANGENT"
    mapped.uv_map = uv_name
    mapped.inputs["Strength"].default_value = strength
    tree.links.new(uv.outputs["UV"], texture.inputs["Vector"])
    tree.links.new(texture.outputs["Color"], mapped.inputs["Color"])
    tree.links.new(mapped.outputs["Normal"], bsdf.inputs["Normal"])


def uv_review(obj, path, *, normal_image=None, context=None, uv_map=None,
              view=(1, -2, 1), resolution=(960, 960), layout_size=1024, normal_strength=1):
    """Write a UV layout and grid render, plus a matched normal-map render when supplied.

    path is a new output directory with an existing parent. The active evaluated
    UV layer is used unless uv_map specifies another. normal_image is a single
    RGB(A) PNG path or a loaded Non-Color image in Blender's +Y tangent convention.
    UVs outside the unit tile are visible in the layout and grid-only review.
    The optional normal preview requires the selected UVs to fit that tile.
    """
    import bpy

    shot = _options(uv_map, layout_size, normal_strength, resolution, view)
    if bpy.app.is_job_running("RENDER"):
        raise RuntimeError("a render job is already running")
    destination = _local_path(bpy, path)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not destination.parent.is_dir():
        raise ValueError("the output parent directory must exist")
    source_image, normal_size = _normal_source(bpy, normal_image)
    graph, source = _input_object(bpy, obj, context or bpy.context)

    with TemporaryDirectory(prefix=".uv-review-", dir=destination.parent) as folder:
        stage = Path(folder)
        layout_file, grid_file = stage / "uv_layout.png", stage / "uv_grid.png"
        normal_file = stage / "normal_preview.png" if source_image is not None else None
        images = [layout_file, grid_file]
        with _temporary_scene(bpy) as (scene, own):
            mesh, bounds = _snapshot(bpy, scene, own, graph, source)
            uv_name, xy, starts = _read_uv(mesh, uv_map)
            if source_image is not None and any(not 0 <= value <= 1 for value in xy):
                raise ValueError("normal image review requires UVs within the 0 to 1 tile")
            image = _load_normal(bpy, own, source_image, normal_size)
            pixels, detail = _layout(xy, starts, layout_size)
            _save_layout(bpy, own, pixels, layout_size, layout_file)
            del pixels
            tree, uv, bsdf = _grid_material(bpy, own, mesh, uv_name)
            lights = _rig(bpy, scene, own)
            frame = _frame(shot, {"subject": bounds}, {}, {})
            _aim(scene, lights, frame)
            _write(bpy, scene, grid_file, shot["resolution"], 32)
            if normal_file is not None:
                _apply_normal(tree, uv, bsdf, image, uv_name, normal_strength)
                _write(bpy, scene, normal_file, shot["resolution"], 32)
                images.append(normal_file)
        _publish(images, destination)

    return dict(**detail, uv_layer=uv_name, resolution=shot["resolution"],
                layout_size=layout_size, normal_size=normal_size,
                uv_layout=destination / layout_file.name, uv_grid=destination / grid_file.name,
                normal_preview=destination / normal_file.name if normal_file is not None else None)
