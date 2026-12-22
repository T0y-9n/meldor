# SPDX-License-Identifier: GPL-3.0-or-later
"""Array interface for baking linear material maps from local-space meshes."""

from array import array
from base64 import b64decode
from io import StringIO
from math import isfinite
from struct import Struct
from sys import byteorder

from . import baking
from .dispatch import binary_query, query
from .material_packet import packet

_MAX_SIDE = 1024
_MAX_GRAPHS = 128
_MAX_NODES = 128
_MAX_TOTAL_NODES = 2048
_BATCH = 512
_PIXEL_BYTES = 65
_F64 = Struct(">d")
_MAPS = ("base_color", "metal_rough", "normal", "emission_map")
_KINDS = {
    # Wire number, inputs, outputs, parameters.
    "texcoord": (0, 0, 4, 0),
    "mapping": (1, 4, 1, 0),
    "noise": (2, 7, 2, 2),
    "voronoi": (3, 7, 4, 4),
    "brick": (4, 10, 2, 4),
    "ramp": (5, 1, 2, 0),
    "map_range": (6, 5, 1, 1),
    "mix": (7, 3, 1, 3),
    "separate_hsv": (8, 1, 3, 0),
    "math": (9, 2, 1, 2),
    "bump": (10, 5, 1, 1),
    "principled": (11, 8, 0, 0),
}
_SHADER_KINDS = {
    **_KINDS,
    "wave": (12, 7, 2, 4),
    "gradient": (13, 1, 2, 1),
    "checker": (14, 4, 2, 0),
    "magic": (15, 3, 2, 1),
    "white_noise": (16, 2, 2, 1),
    "math_full": (17, 3, 1, 2),
    "vector_math": (18, 4, 2, 1),
    "combine_xyz": (19, 3, 1, 0),
    "separate_xyz": (20, 1, 3, 0),
    "combine_color": (21, 3, 1, 1),
    "separate_color": (22, 1, 3, 1),
    "mix_full": (23, 3, 1, 5),
    "invert": (24, 2, 1, 0),
    "hue_saturation": (25, 5, 1, 0),
    "bright_contrast": (26, 3, 1, 0),
    "gamma": (27, 2, 1, 0),
    "clamp": (28, 3, 1, 1),
    "rgb_to_bw": (29, 1, 1, 0),
    "map_range_full": (30, 6, 1, 3),
    "fresnel": (31, 2, 1, 0),
    "layer_weight": (32, 2, 2, 0),
    "vector_rotate": (33, 5, 1, 2),
    "blackbody": (34, 1, 1, 0),
    "principled_full": (35, 32, 1, 0),
    "emission": (36, 2, 1, 0),
    "transparent": (37, 1, 1, 0),
    "mix_shader": (38, 3, 1, 0),
    "add_shader": (39, 2, 1, 0),
    "noise_full": (40, 9, 2, 3),
    "voronoi_full": (41, 9, 5, 4),
    "gabor": (42, 6, 3, 1),
    "geometry": (43, 0, 9, 0),
    "ambient_occlusion": (44, 3, 2, 3),
    "bevel": (45, 2, 1, 1),
}
_SHADER_OUTPUTS = {"principled", "principled_full", "emission", "transparent", "mix_shader", "add_shader"}
_EXTENSION_MAPS = ((1, "clearcoat"), (1, "clearcoat_normal"), (2, "sheen"),
                   (4, "specular"), (8, "transmission"))
_EDGE_MODES = {"nearest": 0, "blender": 1}
_COUNTS = ("covered", "out_of_range", "implausible_base", "turned_normals",
           "fine_sampled", "too_fine", "sharp_edges")
_INPUT_REASONS = {
    "coordinate", "real", "truncated", "integer", "range", "mesh_counts", "face_size",
    "repeated_vertex", "corner_count", "trailing_data", "image_size", "operation",
    "response_size", "request_size", "request_layout", "mesh_attributes", "graph_count",
    "work_limit", "texture_packet",
}
_GRAPH_REASONS = {
    "coordinate", "real", "truncated", "integer", "range", "duplicate_socket",
    "forward_link", "link_output", "socket_value", "ramp_order", "node_count",
}
_OUTPUT_REASONS = {"image_metadata", "image_mask", "image_pixel"}


def _error(en, ja, **diagnostic):
    exc = ValueError(f"{en} / {ja}")
    exc.reason_en, exc.reason_ja = en, ja
    exc.diagnostic = diagnostic
    return exc


def _require(valid, field):
    if not valid:
        raise _error(f"Invalid material bake reply ({field}).",
                     f"材質の焼き付け応答が不正です（{field}）。",
                     stage="response", reason=field)


def _vector(value, label, size):
    return tuple(baking._real(x, label) for x in baking._seq(value, label, size, size))


def _write_graph(write, graph, graph_index, *, extended=False):
    kinds = _SHADER_KINDS if extended else _KINDS
    fields = baking._write_fields
    fields(write, (len(graph),))
    prior = []
    for at, node in enumerate(graph):
        label = f"graphs[{graph_index}][{at}]"
        try:
            if type(node) is not dict or node.keys() - {"kind", "inputs", "params", "stops"}:
                raise ValueError(f"{label} must contain supported node keys")
            kind = node.get("kind")
            k, ni, no, np = kinds[kind] if type(kind) is str and kind in kinds else (None, 0, 0, 0)
            if extended:
                if k is None or (at == len(graph) - 1 and kind not in _SHADER_OUTPUTS):
                    raise ValueError(f"{label} needs a supported node and a final shader")
            elif k is None or (kind == "principled") != (at == len(graph) - 1):
                raise ValueError(f"{label} needs a supported kind with one final principled node")
            inputs = node.get("inputs", {})
            if type(inputs) is not dict or len(inputs) > ni:
                raise ValueError(f"{label}.inputs must map supported socket numbers to values")
            params = baking._seq(node.get("params", ()), f"{label}.params", 0, np)
            stops = baking._seq(node.get("stops", ()), f"{label}.stops", 0, 32 if kind == "ramp" else 0)
            fields(write, (k, len(inputs), len(params), len(stops)))
            for socket, value in inputs.items():
                socket = baking._int(socket, f"{label}.socket", 0, ni - 1)
                shader_input = (kind == "add_shader" or kind == "mix_shader" and socket in (1, 2))
                if shader_input and type(value) is not dict:
                    raise ValueError(f"{label} shader inputs need a shader link")
                if type(value) is dict:
                    if value.keys() != {"link"}:
                        raise ValueError(f"{label} needs a link pair")
                    source, out = baking._seq(value["link"], f"{label}.link", 2, 2)
                    source = baking._int(source, f"{label}.link source", 0, at - 1)
                    out = baking._int(out, f"{label}.link output", 0, prior[source] - 1)
                    if extended and (graph[source]["kind"] in _SHADER_OUTPUTS) != shader_input:
                        raise ValueError(f"{label} cannot connect shader and value sockets")
                    fields(write, (socket, "l", source, out))
                elif type(value) in (list, tuple):
                    row = baking._seq(value, f"{label}.input vector", 3, 4)
                    fields(write, (socket, "v" if len(row) == 3 else "c", *_vector(row, label, len(row))))
                else:
                    fields(write, (socket, "s", baking._real(value, label)))
            for value in params:
                fields(write, (baking._real(value, f"{label}.params"),))
            previous = 0.0
            for stop in stops:
                position, rgba = baking._seq(stop, f"{label}.stop", 2, 2)
                token = baking._real(position, f"{label}.stop position", previous, 1.0)
                previous = position
                fields(write, (token, *_vector(rgba, f"{label}.stop color", 4)))
            prior.append(no)
        except ValueError as exc:
            raise _error(str(exc), f"材質 {graph_index} のノード {at} の入力が不正です。",
                         stage="graph", graph=graph_index, node=at, reason=str(exc)) from exc


def _request(mesh, graphs, face_material, width, height, uv_set, margin, edges, *, extended=False, ray_passes=1):
    width = baking._int(width, "width", 1, _MAX_SIDE)
    height = baking._int(height, "height", 1, _MAX_SIDE)
    margin = baking._int(margin, "margin", 0, 64)
    mode = baking._choice(edges, "edges", _EDGE_MODES)
    ray_passes = baking._int(ray_passes, "ray_passes", 1, 64)
    if not extended and ray_passes != 1:
        raise ValueError("ray_passes requires an extended shader bake")
    if type(mesh) is not dict or len(mesh) > 5 or "colors" in mesh:
        raise ValueError("mesh must contain positions, faces and corner attributes")
    geo = baking._Mesh(mesh, "mesh")
    uv_set = baking._int(uv_set, "uv_set", 0, len(geo.uvs) - 1)
    graphs = baking._seq(graphs, "graphs", 1, _MAX_GRAPHS)
    total = 0
    for graph in graphs:
        total += len(baking._seq(graph, "graph", 1, _MAX_NODES))
    if total > _MAX_TOTAL_NODES:
        raise ValueError(f"graphs must contain at most {_MAX_TOTAL_NODES} nodes in total")
    faces = len(geo.faces)
    assignment = baking._seq(face_material, "face_material", faces, faces)
    # Bound the larger of a full shader and a ramp with 32 stops.
    if geo.wire_size + 6 * faces + 3700 * total + 1024 > baking._MAX_REQUEST:
        raise ValueError("material bake request exceeds the byte limit")
    with StringIO() as out:
        if extended and ray_passes != 1:
            out.write("materialnodes 1 bake_passes")
            baking._write_fields(out.write, (ray_passes,))
        else:
            out.write("materialnodes 1 bake" if extended else "bakematerial 1")
        baking._write_fields(out.write, (width, height, uv_set, margin, mode))
        geo.write(out.write)
        baking._write_fields(out.write, (len(graphs),))
        for g, graph in enumerate(graphs):
            _write_graph(out.write, graph, g, extended=extended)
        if extended:
            baking._write_fields(out.write, (faces,))
        baking._write_fields(out.write, (baking._int(g, "face_material index", 0, len(graphs) - 1)
                                        for g in assignment))
        command = out.getvalue()
    if len(command) > baking._MAX_REQUEST:
        raise ValueError("material bake request exceeds the byte limit")
    return command


def _integer(token, minimum, maximum, field):
    try:
        value = baking._out_int(token)
    except RuntimeError:
        _require(False, field)
    _require(minimum <= value <= maximum, field)
    return value


def _real(token, minimum, field):
    try:
        value, = baking._unpack(_F64, token)
    except RuntimeError:
        _require(False, field)
    _require(value >= minimum, field)
    return value


def _rejection(parts, graphs, faces):
    stage = parts[1] if len(parts) > 1 else ""
    diag = {"stage": stage}
    if stage == "input" or stage == "output":
        reasons = _INPUT_REASONS if stage == "input" else _OUTPUT_REASONS
        _require(len(parts) == 3 and parts[2] in reasons, "rejection")
        diag["reason"] = parts[2]
    elif stage == "graph":
        _require(len(parts) == 5 and parts[4] in _GRAPH_REASONS, "graph rejection")
        g = _integer(parts[2], -1, len(graphs) - 1, "graph index")
        if g < 0:
            diag.update(stage="assignment", face=_integer(parts[3], 0, faces - 1, "face index"))
        else:
            diag.update(graph=g, node=_integer(parts[3], -1, len(graphs[g]) - 1, "node index"))
        diag["reason"] = parts[4]
    elif stage == "kernel":
        _require(len(parts) == 6, "kernel rejection")
        invalid = _integer(parts[2], 1, 10, "kernel reason")
        _require(invalid in (1, 2, 3, 4, 10), "kernel reason")
        g = _integer(parts[4], -1, len(graphs) - 1, "kernel graph")
        reason = _integer(parts[5], 0, 4, "graph reason")
        _require((g >= 0 and reason > 0) if invalid == 10 else
                 (reason == 0 and (g == -1 or invalid == 3)),
                 "kernel diagnostic")
        maximum = len(graphs[g]) - 1 if g >= 0 else faces - 1
        bad = _integer(parts[3], -1, maximum, "kernel item")
        diag.update(invalid=invalid, bad=None if bad < 0 else bad,
                    graph=None if g < 0 else g, graph_reason=reason)
    else:
        _require(False, "rejection")
    if diag.get("invalid") == 4:
        face = diag["bad"]
        _require(face is not None, "normal map face")
        raise _error(f"Face {face} needs a non-collapsed, consistently oriented source UV for its normal map.",
                     f"面 {face} の法線マップ用の元UVがつぶれているか、面内で向きが反転しています。",
                     **diag, face=face)
    if diag.get("reason") == "texture_packet":
        raise _error("Check the image pixels, dimensions, material bindings and UV layers.",
                     "画像の画素、寸法、材質との対応、UV層を確認してください。", **diag)
    detail = ", ".join(f"{key}={value}" for key, value in diag.items())
    raise _error(f"Material bake was rejected ({detail}).", f"材質の焼き付けを受け付けられません（{detail}）。",
                 **diag)


def _image_block(line, start, count, images, mask, *, extended=False):
    size = count * (16 * len(images) + 1)
    _require(len(line) <= 4 * ((size + 2) // 3) + 24, "image record length")
    row = line.split(" ")
    _require(len(row) == 3 and row[0] == "pixels" and row[1] == str(start), "image record order")
    _require(len(row[2]) == 4 * ((size + 2) // 3), "image payload length")
    try:
        data = b64decode(row[2], validate=True)
    except ValueError:
        _require(False, "image encoding")
    _require(len(data) == size, "image payload size")
    stride = count * 16
    view = memoryview(data)
    for i, image in enumerate(images):
        block = array("f")
        _require(block.itemsize == 4, "float32 support")
        block.frombytes(view[i * stride:(i + 1) * stride])
        if byteorder != "little":
            block.byteswap()
        _require(all(map(isfinite, block)) and (extended or all(alpha == 1.0 for alpha in block[3::4])),
                 "image channels")
        image.extend(block)
    flags = data[len(images) * stride:]
    _require(not (set(flags) - {0, 1, 2}), "mask values")
    mask.extend(flags)


def _shader_rejection(parts):
    _require(len(parts) == 3 and parts[:2] == ["rejected", "materialnodes"]
             and parts[2].isascii() and parts[2].replace("_", "").isalnum()
             and len(parts[2]) <= 48, "shader rejection")
    reason = parts[2]
    if reason == "work_limit":
        raise _error("This material exceeds the work limit. Reduce the texture detail, image size or sample count.",
                     "材質の計算量が上限を超えます。模様の細かさ、画像の大きさ、評価する点の数を減らしてください。",
                     stage="shader", reason=reason)
    raise _error(f"The shader could not be evaluated ({reason}).",
                 f"シェーダーを評価できませんでした（{reason}）。",
                 stage="shader", reason=reason)


def _optics(fields, graphs, pixel_count, checks):
    _require(fields[17] == str(len(graphs)), "material count")
    counts = [_integer(word, 0, pixel_count, "material coverage")
              for word in fields[18:18 + len(graphs)]]
    keys = ("ior_range", "dispersion_range", "thin_film_ior_range")
    for key in keys:
        checks[key] = []
    varying = 0
    at = 18 + len(graphs)
    for pixels in counts:
        for key in keys:
            pair = fields[at:at+2]
            at += 2
            if pixels:
                lo = _real(pair[0], -float("inf"), key)
                hi = _real(pair[1], lo, key)
                checks[key].append((lo, hi))
                if key == "ior_range" and hi - lo > 1e-6:
                    varying += 1
            else:
                _require(pair == ["none", "none"], key)
                checks[key].append(None)
    _require(varying == checks["varying_ior"], "varying IOR count")
    return counts


def _response(response, width, height, margin, graphs, assignment, *, extended=False):
    faces = len(assignment)
    n = width * height
    maximum = (208 * 1024 * 1024) if extended else baking._MAX_RESPONSE
    stride = 145 if extended else _PIXEL_BYTES
    upper = 4 * ((n * stride + 2) // 3) + 28 * ((n + _BATCH - 1) // _BATCH) + 2048 + len(graphs) * 160
    _require(type(response) is str and 0 < len(response) <= min(upper, maximum)
             and response.isascii(), "response size or encoding")
    position = 0

    def line(limit):
        nonlocal position
        end = response.find("\n", position, position + limit + 1)
        if end < 0:
            end = len(response)
        _require(position < end <= position + limit, "record length")
        row = response[position:end]
        position = min(end + 1, len(response))
        return row

    parts = line(512).split(" ")
    if parts[0] == "rejected":
        _require(position == len(response), "trailing rejection data")
        if extended:
            _shader_rejection(parts)
        _rejection(parts, graphs, faces)
    flags = 0
    if extended:
        _require(len(parts) == 7 and parts[:4] == ["ok", "bake", str(width), str(height)],
                 "shader header or dimensions")
        flags = _integer(parts[4], 0, 15, "extension flags")
    else:
        _require(len(parts) == 6 and parts[:4] == ["material", "done", str(width), str(height)],
                 "header or image dimensions")
    emission_scale = _real(parts[-2], 1.0, "emission scale")
    passed = bool(_integer(parts[-1], 0, 1, "passed flag"))
    fields = line(1800 + 120 * len(graphs) if extended else 1800).split(" ")
    _require(len(fields) == (18 + 7 * len(graphs) if extended else 15 + len(graphs)) and fields[0] == "checks", "checks")
    checks = {key: _integer(value, 0, n, key) for key, value in zip(_COUNTS, fields[1:8])}
    checks["largest_step"] = _real(fields[8], 0.0, "largest step")
    checks["seam_edges"] = _integer(fields[9], 0, 2_000_000, "seam edges")
    checks["seam_jumps"] = _integer(fields[10], 0, checks["seam_edges"], "seam jumps")
    checks["largest_seam_jump"] = _real(fields[11], 0.0, "largest seam jump")
    worst = _integer(fields[12], -1, faces - 1, "seam face")
    checks["seam_worst_face"] = None if worst < 0 else worst
    checks["uv_overlap"] = ("none", "found", "unknown")[_integer(fields[13], 0, 2, "UV overlap")]
    missing = _integer(fields[14], 0, len(graphs), "missing materials")
    if extended:
        checks["varying_ior"] = _integer(fields[15], 0, len(graphs), "varying IOR")
        checks["not_in_maps"] = _integer(fields[16], 0, 63, "unmapped channels")
        counts = _optics(fields, graphs, n, checks)
    else:
        counts = [_integer(v, 0, n, "material coverage") for v in fields[15:]]
    used = set(assignment)
    lost = [i for i in sorted(used) if not counts[i]]
    _require(sum(counts) == checks["covered"] and len(lost) == missing
             and all(i in used or count == 0 for i, count in enumerate(counts)), "material totals")
    checks.update(material_pixels=counts, missing_materials=missing, missing_indices=lost)
    checks["passed"] = passed
    _require(all(checks[key] <= checks["covered"] for key in _COUNTS[1:5])
             and checks["too_fine"] + checks["sharp_edges"] <= checks["fine_sampled"]
             and (worst < 0) == (checks["largest_seam_jump"] == 0.0), "check totals")
    expected = (checks["covered"] > 0 and checks["uv_overlap"] == "none" and not lost
                and not any(checks[k] for k in
                            ("out_of_range", "implausible_base", "turned_normals", "seam_jumps"))
                and checks["too_fine"] <= 0.01 * checks["fine_sampled"]
                and checks.get("varying_ior", 0) == 0)
    _require(passed == expected, "check result")
    names = _MAPS + tuple(name for bit, name in _EXTENSION_MAPS if flags & bit)
    images = [array("f") for _ in names]
    stride = 16 * len(names) + 1
    mask = bytearray()
    for start in range(0, n, _BATCH):
        count = min(_BATCH, n - start)
        limit = 4 * ((count * stride + 2) // 3) + 24
        _image_block(line(limit), start, count, images, mask, extended=extended)
    _require(position == len(response) and mask.count(1) == checks["covered"]
             and (margin > 0 or 2 not in mask), "mask totals or trailing data")
    result = dict(zip(names, images), status="done", checks=checks,
                  accepted=passed, width=width, height=height, emission_scale=emission_scale, mask=mask)
    if extended:
        result["extensions"] = flags
        if passed:
            _require(all(min(image) >= 0.0 and max(image) <= 1.0 for image in images),
                     "linear map range")
    return result


def bake_materials(mesh, graphs, face_material, *, width=512, height=512, uv_set=0,
                   margin=8, edges="nearest", images=None, bindings=None, extended=False, ray_passes=1):
    """Bake graphs indexed per face into linear RGBA float arrays.

    Set extended=True to evaluate a shader graph, including optical maps and
    alpha. The extensions mask identifies additional packed images. Check
    checks["not_in_maps"] before replacing a source shader. Source image
    bindings use the four-map path. With extended=True, ray_passes (1 to 64)
    multiplies the ray samples for Ambient Occlusion and Bevel. They only
    see the mesh being baked. Increasing passes does not move pixel centers.

    Mesh coordinates are local. UVs and optional normals are per corner in
    face order. End each graph with a shader (principled for the four-map
    path). Missing sockets and parameters
    use the kernel defaults. Three-component inputs are vectors, four-component
    inputs are colors. A link is a pair of previous node and output indices.

    Source images have width, height and bottom-up linear RGBA pixels.
    Each binding dictionary maps surface inputs to image and uv_set indices.
    Normal maps use a tangent frame from their own UV layer.

    Each output image side is at most 1024. Rows run from the bottom up. Mask values
    are 0 empty, 1 baked and 2 margin. Multiply emission RGB by emission_scale
    to recover its magnitude. The accepted flag covers the reported material
    checks. It requires a completed overlap check, no overlapping UVs and
    at least one final pixel per assigned material, excluding the margin.
    Rejections raise ValueError with a diagnostic dictionary.
    """
    try:
        if type(extended) is not bool:
            raise ValueError("extended must be a bool")
        if extended and (images is not None or bindings is not None):
            raise ValueError("The shader path does not accept source image bindings")
        command = _request(mesh, graphs, face_material, width, height, uv_set, margin, edges,
                           extended=extended, ray_passes=ray_passes)
        payload = None
        if images is not None or bindings is not None:
            payload = packet(command, images, bindings, graphs, len(mesh["uvs"]))
    except ValueError as exc:
        if hasattr(exc, "diagnostic"):
            raise
        raise _error(str(exc), "メッシュまたは焼き付け設定を確認してください。",
                     stage="input", reason=str(exc)) from exc
    try:
        response = query(command) if payload is None else binary_query("materialmaps 1", payload)
    except (ValueError, RuntimeError) as exc:
        reason = str(exc)
        raise _error("Material bake transport failed.", "材質の焼き付け通信に失敗しました。",
                     stage="transport", reason=reason) from exc
    return _response(response, width, height, margin, graphs, face_material, extended=extended)
