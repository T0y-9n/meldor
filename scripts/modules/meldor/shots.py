# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan and render collection review shots from the current evaluated view layer.

Use plan(collection, data) to preview camera parameters, and
render(collection, new_directory, data) to write one transparent PNG per shot.
Omitting data gives six orthographic views. A request has a "shots" list, with
"name", "view" (a side or an outward XYZ vector), and optional "resolution".
A shot can target a "part", a "feature" from a supplied mapping, or a world
"center_m". "width_m" is the horizontal span and is required for "center_m".
"isolate" includes only the named part of a part or feature shot.

The render uses mesh snapshots of the current viewport evaluation. It ignores
source lights and cameras, keeps source materials, and uses its own world and
lighting. The render engine's session-wide Render Result can be replaced.
"""

from array import array
from contextlib import contextmanager
import math
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import TemporaryDirectory


__all__ = ["axes", "standard_plan", "parse_plan", "plan", "render"]

_VIEWS = {
    "front": ((1, 0, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, 0, 1)),
    "left": ((0, -1, 0), (0, 0, 1)),
    "right": ((0, 1, 0), (0, 0, 1)),
    "top": ((1, 0, 0), (0, 1, 0)),
    "bottom": ((1, 0, 0), (0, -1, 0)),
}
_DEFAULT_SIZE = (960, 960)
_MAX_SHOTS = 32
_MAX_SIDE = 4096
_MAX_PIXELS = 8_388_608
_MAX_BATCH_PIXELS = 33_554_432
_MAX_OBJECTS = 32768
_MAX_VALUE = 1e12
_MIN_WIDTH = 1e-6
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[0-9]", re.I)
_FIELDS = {"name", "view", "part", "feature", "center_m", "width_m", "isolate", "resolution"}


def _number(value):
    return type(value) in (int, float) and -_MAX_VALUE <= value <= _MAX_VALUE


def _vector(value):
    return isinstance(value, (list, tuple)) and len(value) == 3 and all(map(_number, value))


def _width(value):
    if not _number(value) or value < _MIN_WIDTH:
        raise ValueError("width_m must be finite and at least 0.000001")
    return float(value)


def _resolution(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(v) is not int or not 16 <= v <= _MAX_SIDE for v in value)):
        raise ValueError("resolution must have two integer sides from 16 to 4096")
    w, h = value
    if w * h > _MAX_PIXELS or max(w, h) > 16 * min(w, h):
        raise ValueError("resolution exceeds the pixel or aspect-ratio limit")
    return w, h


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def axes(view):
    """Return screen right, screen up and the unit vector toward the camera."""
    if isinstance(view, str) and view in _VIEWS:
        right, up = _VIEWS[view]
        return right, up, _cross(right, up)
    if not _vector(view) or not any(view):
        raise ValueError("view must be a side name or a nonzero XYZ direction")
    magnitude = max(map(abs, view))
    x, y, z = (component / magnitude for component in view)
    length = math.hypot(x, y, z)
    eye = (x / length, y / length, z / length)
    span = math.hypot(x, y)
    right = (-y / span, x / span, 0) if span else (1, 0, 0)
    return right, _cross(eye, right), eye


def standard_plan(resolution=_DEFAULT_SIZE):
    """Return a new six-direction request, in front/back/left/right/top/bottom order."""
    size = _resolution(resolution)
    return {"shots": [{"name": side, "view": side, "resolution": size} for side in _VIEWS]}


def parse_plan(data):
    """Validate a request and return independent shot records with normalized options."""
    if data is None:
        data = standard_plan()
    if not isinstance(data, dict) or data.keys() != {"shots"}:
        raise ValueError("expected an object containing shots")
    requests = data["shots"]
    if not isinstance(requests, list) or not 1 <= len(requests) <= _MAX_SHOTS:
        raise ValueError("expected 1 to 32 shots")
    result = []
    names = set()
    pixels = 0
    for shot in requests:
        if not isinstance(shot, dict) or shot.keys() - _FIELDS:
            raise ValueError("invalid shot or unknown setting")
        name = shot.get("name")
        if (not isinstance(name, str) or not _NAME.fullmatch(name)
                or _DEVICE.fullmatch(name) or name.lower() in names):
            raise ValueError("unsafe or duplicate shot name")
        names.add(name.lower())
        basis = axes(shot.get("view"))
        targets = shot.keys() & {"part", "feature", "center_m"}
        if len(targets) > 1:
            raise ValueError(f"{name}: choose one target")
        for key in targets & {"part", "feature"}:
            label = shot[key]
            if (not isinstance(label, str) or not label.strip() or len(label) > 512
                    or any(c in label for c in "\0\r\n")):
                raise ValueError(f"{name}: invalid target name")
        isolate = shot.get("isolate", False)
        if type(isolate) is not bool or (isolate and not targets & {"part", "feature"}):
            raise ValueError(f"{name}: isolate requires a part or feature")
        center = shot.get("center_m")
        if "center_m" in shot and (not _vector(center) or "width_m" not in shot):
            raise ValueError(f"{name}: center_m requires finite XYZ and width_m")
        width = _width(shot["width_m"]) if "width_m" in shot else None
        size = _resolution(shot.get("resolution", _DEFAULT_SIZE))
        pixels += size[0] * size[1]
        if pixels > _MAX_BATCH_PIXELS:
            raise ValueError("batch resolution exceeds the pixel limit")
        result.append(dict(name=name, basis=basis, part=shot.get("part"),
                           feature=shot.get("feature"),
                           center=tuple(center) if center is not None else None,
                           width=width, resolution=size, isolate=isolate))
    return result


def _collection_objects(context, group):
    """Walk visible occurrences of this collection in the source view layer."""
    pending = [(context.view_layer.layer_collection, False)]
    found = False
    objects = {}
    while pending:
        layer, inside = pending.pop()
        collection = layer.collection
        if layer.exclude or layer.hide_viewport or collection.hide_viewport or collection.hide_render:
            continue
        inside = inside or collection == group
        if inside:
            found = True
            for obj in collection.objects:
                if obj.hide_render or obj.hide_viewport or obj.hide_get(view_layer=context.view_layer):
                    continue
                if obj.instance_type != "NONE":
                    raise ValueError("realize visible collection and object instances before shooting")
                if obj.type == "MESH":
                    objects[obj.name] = obj
                elif obj.type not in {"EMPTY", "CAMERA", "LIGHT", "LIGHT_PROBE", "ARMATURE",
                                      "LATTICE", "SPEAKER"}:
                    raise ValueError(f"convert visible {obj.type} objects to meshes before shooting")
            if len(objects) > _MAX_OBJECTS:
                raise ValueError("too many meshes in the collection")
        pending.extend((child, inside) for child in layer.children)
    if not found or not objects:
        raise ValueError("select a visible collection containing meshes in the current view layer")
    return objects


def _source(context, group, requests):
    from mathutils import Vector

    if not context.scene or context.mode != "OBJECT":
        raise ValueError("shoot from Object Mode in an open scene")
    objects = _collection_objects(context, group)
    graph = context.evaluated_depsgraph_get()
    evaluated = {}
    bounds = {}
    for name, obj in objects.items():
        item = obj.evaluated_get(graph)
        if not item.data.polygons:
            continue
        points = tuple(tuple(item.matrix_world @ Vector(p)) for p in item.bound_box)
        if len(points) != 8 or any(not _vector(p) for p in points):
            raise ValueError("invalid evaluated mesh bounds")
        evaluated[name] = item
        bounds[name] = points
    if not bounds:
        raise ValueError("the collection has no evaluated mesh faces")
    # Evaluated meshes alone omit un-realized geometry instanced by modifiers.
    for instance in graph.object_instances:
        if instance.is_instance and instance.parent:
            parent = instance.parent.original
            if objects.get(parent.name) == parent:
                raise ValueError("realize visible modifier instances before shooting")

    aliases = {name: name for name in bounds}
    if any(shot["part"] or shot["feature"] for shot in requests):
        from . import parts

        if parts.KEY in group:
            for key, obj in parts.members(group).items():
                if objects.get(obj.name) == obj and obj.name in bounds:
                    aliases[key] = obj.name
                else:
                    aliases.pop(key, None)
    return graph, evaluated, bounds, aliases


def _limits(points, origin, basis):
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for point in points:
        relative = tuple(p - o for p, o in zip(point, origin))
        for i, axis in enumerate(basis):
            value = _dot(axis, relative)
            lo[i] = min(lo[i], value)
            hi[i] = max(hi[i], value)
    return lo, hi


def _frame(request, bounds, aliases, features):
    part = request["part"]
    center = request["center"]
    span = request["width"]
    if request["feature"] is not None:
        feature = features.get(request["feature"])
        if not isinstance(feature, dict):
            raise ValueError(f"{request['name']}: unknown feature")
        part = feature.get("part")
        center = feature.get("position_m")
        radius = feature.get("radius_m")
        if not isinstance(part, str) or not _vector(center):
            raise ValueError(f"{request['name']}: feature requires a part and position_m")
        if span is None and radius is not None:
            if not _number(radius) or radius <= 0:
                raise ValueError(f"{request['name']}: invalid feature radius_m")
            span = _width(4 * radius)
    if part is not None and part not in aliases:
        raise ValueError(f"{request['name']}: target part is absent or hidden")
    subject = bounds[aliases[part]] if part is not None else None
    names = (aliases[part],) if request["isolate"] else tuple(bounds)
    basis = request["basis"]
    size = request["resolution"]
    origin = tuple(center) if center is not None else (subject or next(iter(bounds.values())))[0]
    measure = subject if subject is not None else (p for name in names for p in bounds[name])
    lo, hi = _limits(measure, origin, basis)
    if center is None:
        midpoint = [(a + b) * 0.5 for a, b in zip(lo, hi)]
        center = tuple(origin[i] + sum(midpoint[j] * basis[j][i] for j in range(3))
                       for i in range(3))
    if span is None:
        if request["center"] is not None or request["feature"] is not None:
            across = 2 * max(abs(lo[0]), abs(hi[0]))
            vertical = 2 * max(abs(lo[1]), abs(hi[1]))
        else:
            across = hi[0] - lo[0]
            vertical = hi[1] - lo[1]
        span = max(_MIN_WIDTH, 1.12 * max(across, vertical * size[0] / size[1]))
    eye = basis[2]
    # Keep foreground occlusion for contextual shots and place both clip planes
    # beyond the included geometry, even when the close-up is much smaller.
    min_depth = math.inf
    max_depth = -math.inf
    for name in names:
        for p in bounds[name]:
            depth = _dot(eye, tuple(a - b for a, b in zip(p, center)))
            min_depth = min(min_depth, depth)
            max_depth = max(max_depth, depth)
    pad = max(1e-5, span * 0.5)
    distance = max(0.0, max_depth) + pad
    position = tuple(c + distance * axis for c, axis in zip(center, eye))
    return dict(name=request["name"], resolution=size, center_m=tuple(center), width_m=span,
                camera_m=position, basis=basis, clip_start=pad * 0.25,
                clip_end=max(pad * 2, distance - min_depth + pad), objects=names)


def _features(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("features must map names to part, position_m and optional radius_m")
    return value


def plan(collection, data=None, *, context=None, features=None):
    """Return camera and object records for the selected collection without rendering."""
    import bpy

    requests = parse_plan(data)
    features = _features(features)
    _, _, bounds, aliases = _source(context or bpy.context, collection, requests)
    return [_frame(request, bounds, aliases, features) for request in requests]


@contextmanager
def _temporary_scene(bpy):
    created = []

    def own(block):
        created.append(block)
        return block

    scene = own(bpy.data.scenes.new("Review"))
    try:
        yield scene, own
    finally:
        bpy.data.batch_remove(ids=created)


def _snapshot(bpy, scene, own, graph, evaluated, names):
    copies = {}
    for name in names:
        source = evaluated[name]
        mesh = own(bpy.data.meshes.new_from_object(
            source, preserve_all_data_layers=True, depsgraph=graph,
        ))
        if not mesh.polygons:
            raise ValueError("an evaluated mesh became empty during capture")
        obj = own(bpy.data.objects.new("Subject", mesh))
        scene.collection.objects.link(obj)
        obj.matrix_world = source.matrix_world.copy()
        obj.color = source.color
        obj.pass_index = source.pass_index
        for i, slot in enumerate(source.material_slots):
            if slot.link == "OBJECT":
                obj.material_slots[i].link = "OBJECT"
                obj.material_slots[i].material = slot.material
        copies[name] = obj
    return copies


def _rig(bpy, scene, own):
    settings = scene.render
    settings.engine = "CYCLES"
    settings.resolution_percentage = 100
    settings.pixel_aspect_x = settings.pixel_aspect_y = 1
    settings.film_transparent = True
    settings.use_compositing = settings.use_sequencer = False
    settings.use_file_extension = True
    settings.image_settings.file_format = "PNG"
    settings.image_settings.color_mode = "RGBA"
    settings.image_settings.color_depth = "8"
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.view_settings.view_transform = "AgX"

    world = own(bpy.data.worlds.new("Review World"))
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs[0].default_value = (0.32, 0.34, 0.38, 1.0)
    background.inputs[1].default_value = 0.35
    scene.world = world

    camera = own(bpy.data.cameras.new("Review Camera"))
    camera.type = "ORTHO"
    camera.sensor_fit = "HORIZONTAL"
    scene.camera = own(bpy.data.objects.new("Review Camera", camera))
    scene.collection.objects.link(scene.camera)

    lights = []
    for label, energy, color in (
        ("Key", 3.2, (1.0, 0.91, 0.83)),
        ("Fill", 1.0, (0.84, 0.91, 1.0)),
        ("Rim", 2.2, (0.86, 0.93, 1.0)),
    ):
        light = own(bpy.data.lights.new(label, "SUN"))
        light.angle = math.radians(15)
        light.energy = energy
        light.color = color
        obj = own(bpy.data.objects.new(label, light))
        scene.collection.objects.link(obj)
        lights.append(obj)
    return lights


def _aim(scene, lights, shot):
    from mathutils import Matrix, Vector

    camera = scene.camera
    camera.location = shot["camera_m"]
    camera.rotation_mode = "QUATERNION"
    camera.rotation_quaternion = Matrix(shot["basis"]).transposed().to_quaternion()
    camera.data.ortho_scale = shot["width_m"]
    camera.data.clip_start = shot["clip_start"]
    camera.data.clip_end = shot["clip_end"]
    right, up, eye = map(Vector, shot["basis"])
    for light, direction in zip(lights, (
        0.85 * eye - 0.65 * right + 0.75 * up,
        0.95 * eye + 0.75 * right - 0.3 * up,
        -0.65 * eye + 0.55 * right + 0.8 * up,
    )):
        light.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()


def _measure(pixels):
    """Measure saved display values, excluding the background and thin alpha edges."""
    levels = [0] * 256
    count = clipped = visible = 0
    for i in range(0, len(pixels), 4):
        alpha = pixels[i + 3]
        if alpha > 1 / 255:
            visible += 1
        if alpha < 0.95:
            continue
        r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
        if not all(math.isfinite(v) for v in (r, g, b)):
            raise ValueError("invalid probe pixel")
        level = round(255 * (0.2126 * r + 0.7152 * g + 0.0722 * b))
        levels[max(0, min(255, level))] += 1
        count += 1
        clipped += max(r, g, b) >= 254 / 255
    if not count:
        return dict(visible=visible, pixels=0)

    def percentile(q):
        rank = math.ceil(count * q)
        accumulated = 0
        for level, occurrences in enumerate(levels):
            accumulated += occurrences
            if accumulated >= rank:
                return level / 255

    return dict(visible=visible, pixels=count, p05=percentile(0.05),
                median=percentile(0.5), p98=percentile(0.98),
                white_fraction=sum(levels[250:]) / count,
                black_fraction=sum(levels[:6]) / count, clipped_fraction=clipped / count)


def _score(metrics):
    return (8 * (metrics["white_fraction"] + metrics["black_fraction"])
            + 0.7 * metrics["clipped_fraction"] + 2 * max(0, metrics["p98"] - 0.95)
            + max(0, 0.10 - metrics["p05"]) + abs(metrics["median"] - 0.48))


def _adjust(metrics, exposure, fill):
    mid = max(metrics["median"], 0.001)
    step = 2.3 * math.log2(0.48 / mid)
    if metrics["p98"] > 0.955 or metrics["white_fraction"] > 0.004:
        step = min(step, -0.65 if metrics["white_fraction"] < 0.1 else -2.0)
    if metrics["white_fraction"] > 0.75:
        step = -4.0
    if metrics["p05"] < 0.09 or mid < 0.32:
        fill *= 1.9 if mid < 0.32 else 1.5
        if step > 0:
            step *= 0.8
    elif mid > 0.65 and metrics["p05"] > 0.2:
        fill *= 0.7
    return (max(-16.0, min(10.0, exposure + max(-4.0, min(3.0, step)))),
            max(0.35, min(6.0, fill)))


def _tune(probe, attempts):
    exposure, fill = (0.0, 1.0)
    best = None
    for _ in range(attempts):
        metrics = probe(exposure, fill)
        if not metrics["visible"]:
            raise ValueError("camera probe contains no visible subject")
        if metrics["pixels"] < 8:
            if best is None:
                return exposure, fill, metrics, ["insufficient_opaque_pixels"]
            break
        score = _score(metrics)
        if best is None or score < best[0]:
            best = score, exposure, fill, metrics
        if score < 0.06:
            break
        following = _adjust(metrics, exposure, fill)
        if abs(following[0] - exposure) < 0.05 and abs(following[1] - fill) < 0.05:
            break
        exposure, fill = following
    _, exposure, fill, metrics = best
    warnings = []
    if metrics["white_fraction"] > 0.01:
        warnings.append("clipped_highlights")
    if metrics["black_fraction"] > 0.01:
        warnings.append("crushed_shadows")
    if not 0.16 <= metrics["median"] <= 0.86:
        warnings.append("check_exposure")
    return exposure, fill, metrics, warnings


def _saved_probe(bpy, path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = "Non-Color"
        width, height = image.size
        if not 0 < width * height <= 256 * 256 or len(image.pixels) != width * height * 4:
            raise RuntimeError("invalid RGBA probe image")
        pixels = array("f", [0.0]) * (width * height * 4)
        image.pixels.foreach_get(pixels)
        return _measure(pixels)
    finally:
        bpy.data.images.remove(image)


def _write(bpy, scene, path, resolution, samples):
    scene.render.resolution_x, scene.render.resolution_y = resolution
    scene.cycles.samples = samples
    scene.render.filepath = str(path)
    outcome = bpy.ops.render.render("EXEC_DEFAULT", scene=scene.name, write_still=True)
    if "FINISHED" not in outcome or not path.is_file() or not path.stat().st_size:
        raise RuntimeError("render failed to write an image")


def _take(bpy, scene, lights, shot, stage, attempts):
    _aim(scene, lights, shot)
    w, h = shot["resolution"]
    factor = min(1.0, 256 / max(w, h))
    preview = (max(4, round(w * factor)), max(4, round(h * factor)))
    probe_path = stage / ".probe.png"

    def lighting(exposure, fill):
        scene.view_settings.exposure = exposure
        lights[1].data.energy = fill

    def probe(exposure, fill):
        lighting(exposure, fill)
        probe_path.unlink(missing_ok=True)
        _write(bpy, scene, probe_path, preview, 8)
        return _saved_probe(bpy, probe_path)

    exposure, fill, metrics, warnings = _tune(probe, attempts)
    lighting(exposure, fill)
    image = stage / (shot["name"] + ".png")
    _write(bpy, scene, image, shot["resolution"], 32)
    return image, dict(**shot, exposure=exposure, fill=fill, probe=metrics, warnings=warnings)


def _publish(images, destination):
    destination.mkdir(exist_ok=False)
    written = []
    try:
        for image in images:
            path = destination / image.name
            with image.open("rb") as source, path.open("xb") as target:
                written.append(path)
                copyfileobj(source, target)
    except BaseException:
        for path in written:
            path.unlink()
        # Another writer's files must survive a collision.
        if not any(destination.iterdir()):
            destination.rmdir()
        raise


def render(collection, output_dir, data=None, *, context=None, features=None, light_passes=5):
    """Render and return shot records with paths, exposure, fill and probe metrics.

    The parent output directory must exist. The requested output directory must
    be new. light_passes is 1 to 8, where 1 measures the unadjusted baseline.
    Features map feature IDs to part IDs, position_m and optional radius_m.
    Blank probes and failed renders abort the batch before final files are copied.
    """
    import bpy

    if type(light_passes) is not int or not 1 <= light_passes <= 8:
        raise ValueError("light_passes must be an integer from 1 to 8")
    if bpy.app.is_job_running("RENDER"):
        raise RuntimeError("a render job is already running")
    destination = Path(output_dir).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not destination.parent.is_dir():
        raise ValueError("the output parent directory must exist")
    requests = parse_plan(data)
    features = _features(features)
    graph, evaluated, bounds, aliases = _source(context or bpy.context, collection, requests)
    frames = [_frame(request, bounds, aliases, features) for request in requests]
    names = dict.fromkeys(name for shot in frames for name in shot["objects"])

    with TemporaryDirectory(prefix=".shots-", dir=destination.parent) as folder:
        stage = Path(folder)
        images, results = [], []
        with _temporary_scene(bpy) as (scene, own):
            copies = _snapshot(bpy, scene, own, graph, evaluated, names)
            lights = _rig(bpy, scene, own)
            for shot in frames:
                included = set(shot["objects"])
                for name, obj in copies.items():
                    obj.hide_render = name not in included
                image, result = _take(bpy, scene, lights, shot, stage, light_passes)
                images.append(image)
                results.append(dict(**result, path=destination / image.name))
        _publish(images, destination)
    return results
