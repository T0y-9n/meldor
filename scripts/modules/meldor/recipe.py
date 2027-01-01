# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay a local modeling script without reading files or evaluating Python."""

import hashlib
import json
import re

import bpy

from . import parts
from .dispatch import binary_query

_KEY = "meldor_recipe"
_FORMAT = "Meldor.Commands/1"
_NAME = re.compile(r"[a-zA-Z0-9_.-]{1,63}")
_FIELDS = ("positions", "starts", "corners", "materials", "uvs", "sharp", "seams",
           "smooth", "normals", "face_sources")


def _reject(en, ja):
    raise ValueError(ja if bpy.app.translations.locale.startswith("ja") else en)


def _source(script):
    if not isinstance(script, str) or not script.strip() or len(script) > 262144:
        _reject("Provide a modeling script up to 256 KiB.", "造形台本は256 KiB以内にしてください。")
    script = script.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"
    if len(script.encode("utf-8")) > 262144 or script.count("\n") > 4096 or "\0" in script:
        _reject("Check the script size and line count.", "台本の容量と行数を確認してください。")
    for i, text in enumerate(script.split("\n"), 1):
        words = text.partition("#")[0].split()
        if not words:
            continue
        if words[0] in {"load", "save"}:
            _reject(f"Line {i} needs the command-line tool for file access.",
                    f"{i}行目のファイル操作にはコマンドライン版を使ってください。")
        if words[0] == "polaris" and (i != 1 or words != ["polaris", "1"]):
            _reject("Unsupported script header.", "台本の先頭の形式を確認してください。")
    return script


def _vector(row, width):
    return (isinstance(row, list) and len(row) == width and
            all(type(v) in (int, float) and -1_000_000 <= v <= 1_000_000 for v in row))


def _validate(item):
    points, starts, corners = item["positions"], item["starts"], item["corners"]
    nv, nf, nc = len(points), len(starts) - 1, len(corners)
    # Match the sender limits in command_bridge.rs before traversing the payload.
    if not (3 <= nv <= 262_144 and 1 <= nf <= nc // 3 and nc <= 1_048_576):
        raise ValueError("Invalid face or coordinate")
    if type(starts[0]) is not int or starts[0] != 0 or starts[-1] != nc:
        raise ValueError("Invalid face or coordinate")
    for vertex in corners:
        if type(vertex) is not int or not 0 <= vertex < nv:
            raise ValueError("Invalid face or coordinate")
    start = 0
    for i in range(1, nf + 1):
        end = starts[i]
        if type(end) is not int or not start + 3 <= end <= nc:
            raise ValueError("Invalid face or coordinate")
        if len(set(corners[start:end])) != end - start:
            raise ValueError("Invalid face or coordinate")
        start = end

    # Ordered bounds reject NaN and both infinities without converting large ints.
    for key, width, count, error in (
            ("positions", 3, nv, "Invalid face or coordinate"),
            ("uvs", 2, nc, "Invalid corner data"),
            ("normals", 3, nc, "Invalid corner data")):
        rows = item[key]
        if not rows:
            continue
        if len(rows) != count:
            raise ValueError(error)
        for row in rows:
            if not isinstance(row, list) or len(row) != width:
                raise ValueError(error)
            for value in row:
                kind = type(value)
                if (kind is not float and kind is not int) or not -1_000_000 <= value <= 1_000_000:
                    raise ValueError(error)

    materials, smooth, sources = item["materials"], item["smooth"], item["face_sources"]
    if not len(materials) == len(smooth) == len(sources) == nf:
        raise ValueError("Invalid face attributes")
    slots = max(1, len(item["slots"]))
    for material in materials:
        if type(material) is not int or not 0 <= material < slots:
            raise ValueError("Invalid face attributes")
    for flag in smooth:
        if type(flag) is not bool:
            raise ValueError("Invalid face attributes")
    for pair in sources:
        if type(pair) is not list or len(pair) != 2:
            raise ValueError("Invalid face attributes")
        obj, face = pair
        if (type(obj) is not int or type(face) is not int or
                not 0 <= obj < 1 << 64 or not 0 <= face < 1 << 64):
            raise ValueError("Invalid face attributes")
    for edges in (item["sharp"], item["seams"]):
        for pair in edges:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError("Invalid edge data")
            a, b = pair
            if (type(a) is not int or type(b) is not int or
                    not 0 <= a < nv or not 0 <= b < nv or a == b):
                raise ValueError("Invalid edge data")


def _decode(reply, *, geometry_keys=None):
    if reply.startswith("error "):
        reason = reply[6:][:512]
        _reject("Cannot run the script. " + reason, "台本の処理を中止しました。 " + reason)
    lines = iter(reply.split("\n"))
    try:
        kind, version, count = next(lines).split()
        if kind != "recipe" or version != "1" or not 0 <= int(count) <= 128:
            raise ValueError("Unexpected recipe header")
        objects, names = [], set()
        keys = {}
        for _ in range(int(count)):
            kind, name, slots = next(lines).split()
            if kind != "mesh" or not _NAME.fullmatch(name) or name in names or not 0 <= int(slots) <= 4096:
                raise ValueError("Unexpected object header")
            names.add(name)
            obj = {"name": name, "slots": []}
            fields = [next(lines) for _ in _FIELDS]
            for key, line in zip(_FIELDS, fields):
                data = json.loads(line)
                if not isinstance(data, list):
                    raise ValueError("Expected an array of mesh data")
                obj[key] = data
            for _ in range(int(slots)):
                kind, title = next(lines).split()
                color, factors = json.loads(next(lines)), json.loads(next(lines))
                if (kind != "slot" or not _NAME.fullmatch(title) or not _vector(color, 4) or
                        not _vector(factors, 2) or not all(0 <= x <= 1 for x in color + factors)):
                    raise ValueError("Invalid material")
                obj["slots"].append((title, color, *factors))
            _validate(obj)
            if geometry_keys is not None:
                # The bridge emits one numeric JSON array per line in _FIELDS order.
                # Hash the validated lines with their boundaries, excluding the report.
                stamp = hashlib.sha256(parts.pack([name, obj["slots"]]).encode("utf-8"))
                for line in fields:
                    stamp.update(b"\n")
                    stamp.update(line.encode("utf-8"))
                keys[name] = "wire1:" + stamp.hexdigest()
            objects.append(obj)
        if next(lines) != "report":
            raise ValueError("No command report")
        report = "\n".join(lines)
        if not re.search(r"(?:^|\n)end status=done lines=\d+ objects=" + count + r"\Z", report):
            raise ValueError("Incomplete command report")
        if geometry_keys is not None:
            geometry_keys.update(keys)
        return {"objects": objects, "report": report}
    except (StopIteration, TypeError, OverflowError, ValueError) as err:
        raise ValueError("Incomplete modeling result") from err


def command_preview(script):
    """Return checked geometry and the per-line report, leaving the scene alone."""
    return _decode(binary_query("commands 1", _source(script).encode("utf-8")))


def _read(group):
    return parts.read(group, storage=_KEY, format_name=_FORMAT)


def recipe_text(group):
    """Return the source that generated this collection."""
    return _read(group)["revisions"][0]["source"]


def _material(slot, created):
    name, color, metal, rough = slot
    mat = bpy.data.materials.new(name)
    created.append(mat)
    mat["polaris_finish"] = name
    mat["polaris_recipe"] = parts.digest(slot)
    mat.diffuse_color = color
    mat.metallic = metal
    mat.roughness = rough
    mat.use_nodes = True
    shader = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    for field, value in (("Base Color", color), ("Metallic", metal),
                         ("Roughness", rough), ("Alpha", color[3])):
        shader.inputs[field].default_value = value
    return mat


def _decode_packed(reply, *, geometry_keys=None):
    """Read a commands 2 reply. The arrays are immutable views of decoded bytes."""
    import base64
    import numpy as np

    if not isinstance(reply, str) or len(reply) > 128 * 1024 * 1024:
        raise ValueError("Incomplete modeling result")
    if reply.startswith("error "):
        reason = reply[6:518]
        _reject("Cannot run the script. " + reason, "台本の処理を中止しました。 " + reason)

    offset = 0

    def line():
        # Keep empty fields. Do not allocate a list for the entire reply.
        nonlocal offset
        end = reply.find("\n", offset)
        if end < 0:
            raise ValueError("Missing record")
        value = reply[offset:end]
        offset = end + 1
        return value

    def field(dtype, width, limit):
        text = line()
        stride = np.dtype(dtype).itemsize * width
        if len(text) % 4 or len(text) > 4 * ((limit * stride + 2) // 3):
            raise ValueError("Invalid field size")
        encoded = text.encode("ascii")
        data = base64.b64decode(encoded, validate=True)
        if len(data) % stride or len(data) > limit * stride:
            raise ValueError("Invalid field size")
        # Strict decoding checks the alphabet but can still accept nonzero pad bits.
        tail = len(data) % 3
        if len(encoded) != 4 * ((len(data) + 2) // 3) or (
                tail and encoded[-4:] != base64.b64encode(data[-tail:])):
            raise ValueError("Invalid field padding")
        if geometry_keys is not None:
            fields.append(encoded)
        values = np.frombuffer(data, dtype=dtype)
        return values if width == 1 else values.reshape(-1, width)

    def check_faces(starts, corners, nv):
        nc = len(corners)
        if (len(starts) < 2 or starts[0] != 0 or starts[-1] != nc or
                starts.max() > nc or nc < 3 or corners.max() >= nv):
            raise ValueError("Invalid face or coordinate")
        # Subtract as signed integers only after bounding every offset.
        sizes = np.diff(starts.astype(np.int32))
        width = int(sizes.min())
        if width < 3:
            raise ValueError("Invalid face or coordinate")
        if width * len(sizes) == nc:
            # All faces have the same size. Sort each face independently.
            ordered = np.sort(corners.reshape(-1, width), axis=1)
        else:
            # A vertex can occur on different faces. Tag it with the face index.
            ordered = np.repeat(np.arange(len(sizes), dtype=np.uint64), sizes)
            ordered <<= 18  # the vertex count never exceeds 2**18
            ordered |= corners
            ordered.sort()
        if np.any(ordered[..., 1:] == ordered[..., :-1]):
            raise ValueError("Repeated face vertex")

    def edge_ids(a, b):
        return (np.minimum(a, b).astype(np.uint64) << 18) | np.maximum(a, b)

    def check_edges(starts, corners, nv, sharp, seams):
        if not len(sharp) and not len(seams):
            return
        following = np.roll(corners, -1)
        following[starts[1:] - 1] = corners[starts[:-1]]
        edges = edge_ids(corners, following)
        edges.sort()
        for pairs in (sharp, seams):
            if not len(pairs):
                continue
            a, b = pairs.T
            if pairs.max() >= nv or np.any(a == b):
                raise ValueError("Invalid edge data")
            marked = edge_ids(a, b)
            indices = np.searchsorted(edges, marked)
            if indices.max() >= len(edges) or np.any(edges[indices] != marked):
                raise ValueError("Edge marking refers to a missing edge")

    try:
        kind, version, count = line().split()
        if (kind != "recipe" or version != "2" or not re.fullmatch(r"[0-9]{1,3}", count)
                or int(count) > 128):
            raise ValueError("Unexpected recipe header")
        objects, names, keys = [], set(), {}
        points_left, corners_left = 262_144, 1_048_576
        for _ in range(int(count)):
            kind, name, slots = line().split()
            if (kind != "mesh" or not _NAME.fullmatch(name) or name in names
                    or not re.fullmatch(r"[0-9]{1,4}", slots) or int(slots) > 4096):
                raise ValueError("Unexpected object header")
            names.add(name)
            fields = []
            points = field("<f8", 3, points_left)
            starts = field("<u4", 1, corners_left // 3 + 1)
            corners = field("<u4", 1, corners_left)
            nv, nf, nc = len(points), len(starts) - 1, len(corners)
            if nv < 3 or not 1 <= nf <= nc // 3:
                raise ValueError("Invalid face or coordinate")
            points_left -= nv
            corners_left -= nc
            check_faces(starts, corners, nv)
            materials = field("<u4", 1, nf)
            uvs = field("<f8", 2, nc)
            sharp = field("<u4", 2, nc)
            seams = field("<u4", 2, nc)
            smooth = field("u1", 1, nf)
            normals = field("<f8", 3, nc)
            sources = field("<u8", 2, nf)
            if (len(materials) != nf or len(smooth) != nf or len(sources) != nf or
                    materials.max() >= max(1, int(slots)) or smooth.max() > 1):
                raise ValueError("Invalid face attributes")
            if len(uvs) not in (0, nc) or len(normals) not in (0, nc):
                raise ValueError("Invalid corner data")
            for values in (points, uvs, normals):
                # min/max propagate NaN. Ordered comparisons also reject infinities.
                if len(values) and not (values.min() >= -1_000_000 and values.max() <= 1_000_000):
                    raise ValueError("Invalid face or coordinate")
            check_edges(starts, corners, nv, sharp, seams)
            obj = dict(name=name, slots=[], positions=points, starts=starts, corners=corners,
                       materials=materials, uvs=uvs, sharp=sharp, seams=seams, smooth=smooth,
                       normals=normals, face_sources=sources)
            for _ in range(int(slots)):
                kind, title = line().split()
                color, factors = json.loads(line()), json.loads(line())
                if (kind != "slot" or not _NAME.fullmatch(title) or not _vector(color, 4) or
                        not _vector(factors, 2) or not all(0 <= x <= 1 for x in color + factors)):
                    raise ValueError("Invalid material")
                obj["slots"].append((title, color, *factors))
            if geometry_keys is not None:
                stamp = hashlib.sha256(parts.pack([name, obj["slots"]]).encode("utf-8"))
                for encoded in fields:
                    stamp.update(b"\n")
                    stamp.update(encoded)
                keys[name] = "wire2:" + stamp.hexdigest()
            objects.append(obj)
        if line() != "report":
            raise ValueError("No command report")
        report = reply[offset:]
        if not re.search(r"(?:^|\n)end status=done lines=[0-9]+ objects=" + count + r"\Z", report):
            raise ValueError("Incomplete command report")
    except (TypeError, ValueError, OverflowError, RecursionError) as err:
        raise ValueError("Incomplete modeling result") from err
    if geometry_keys is not None:
        geometry_keys.update(keys)
    return {"objects": objects, "report": report}


def _build_packed(name, raw, meshes, mats, materials):
    """Build one mesh from validated packed arrays, keeping Blender's edge order."""
    import numpy as np

    mesh = bpy.data.meshes.new(name)
    meshes.append(mesh)  # parts.commit owns cleanup even if a later write fails.
    points, starts, corners = raw["positions"], raw["starts"], raw["corners"]
    # Match Mesh.from_pydata with no supplied edges. Blender derives the edges
    # and the loop-to-edge mapping from the ordered polygon corners.
    mesh.vertices.add(len(points))
    mesh.loops.add(len(corners))
    mesh.polygons.add(len(starts) - 1)
    attrs = mesh.attributes
    attrs["position"].data.foreach_set("vector", np.ascontiguousarray(points, dtype=np.float32).ravel())

    # The decoder limits all indices to the signed RNA range. Reinterpret the
    # native uint32 buffers without modifying or requiring writable input.
    def indices(values):
        return np.ascontiguousarray(values, dtype=np.uint32).view(np.intc)

    mesh.polygons.foreach_set("loop_start", indices(starts[:-1]))
    attrs[".corner_vert"].data.foreach_set("value", indices(corners))
    # Write the requested shading once, including all-flat and all-smooth meshes.
    sharp = attrs.new("sharp_face", 'BOOLEAN', 'FACE')
    sharp.data.foreach_set("value", np.logical_not(raw["smooth"]))
    mesh.update(calc_edges=True, calc_edges_loose=False)

    for slot in raw["slots"]:
        key = slot[0], parts.digest(slot)
        if key not in materials:
            materials[key] = _material(slot, mats)
        mesh.materials.append(materials[key])
    if raw["slots"]:
        material = attrs.get("material_index")
        if material is None:
            material = attrs.new("material_index", 'INT', 'FACE')
        material.data.foreach_set("value", indices(raw["materials"]))
    if len(raw["uvs"]):
        layer = mesh.uv_layers.new(name="UVMap", do_init=False)
        layer.uv.foreach_set("vector", np.ascontiguousarray(raw["uvs"], dtype=np.float32).ravel())

    def edge_keys(pairs):
        a, b = pairs.T
        lo = np.minimum(a, b).astype(np.uint64)
        return (lo << 32) | np.maximum(a, b).astype(np.uint64)

    edge_ids = None
    for field, label in (("sharp", "sharp_edge"), ("seams", "uv_seam")):
        if not len(raw[field]):
            continue
        if edge_ids is None:
            endpoints = np.empty((len(mesh.edges), 2), dtype=np.intc)
            attrs[".edge_verts"].data.foreach_get("value", endpoints.ravel())
            edge_ids = edge_keys(endpoints)
            del endpoints
        # Only the requested pairs are sorted. Match them in Blender edge order
        # and collapse reversed duplicates in the same way as the original set.
        requested = np.unique(edge_keys(raw[field]))
        offsets = np.searchsorted(requested, edge_ids)
        marked = np.take(requested, offsets, mode="clip") == edge_ids
        if np.count_nonzero(marked) != len(requested):
            raise ValueError("Edge marking refers to a missing edge")
        flag = attrs.get(label)
        if flag is None:
            flag = attrs.new(label, 'BOOLEAN', 'EDGE')
        flag.data.foreach_set("value", marked)
        del offsets, marked, requested
    del edge_ids

    for i, label in enumerate(("meldor_source_object", "meldor_source_face")):
        source = raw["face_sources"][:, i]
        values = source.astype(np.intc)
        values[source > 2147483647] = -1
        attr = attrs.new(label, 'INT', 'FACE')
        attr.data.foreach_set("value", values)
    if mesh.validate(verbose=False):
        raise ValueError("Mesh validation required repairs. " + name)
    if len(raw["normals"]):
        # This RNA method requires a sequence of triples, not a flat buffer.
        mesh.normals_split_custom_set(raw["normals"].tolist())
    mesh.update()
    return mesh


def _previous_keys(source, original, result):
    """Compare the previous encoding just once when editing an older file."""
    if not original:
        return {}
    previous = original["members"]
    if all(row["geometry"].startswith("wire2:") for row in previous.values()):
        return {}
    keys = {}
    text = _decode(binary_query("commands 1", source.encode("utf-8")), geometry_keys=keys)
    if (len(text["objects"]) != len(result["objects"]) or text["report"] != result["report"]):
        raise ValueError("Inconsistent mesh replies")
    for row, packed in zip(text["objects"], result["objects"]):
        name = row["name"]
        if (name != packed["name"] or row["slots"] != packed["slots"] or
                any(row[key] != packed[key].tolist() for key in _FIELDS)):
            raise ValueError("Inconsistent mesh data")
        if name in previous and not previous[name]["geometry"].startswith("wire1:"):
            keys[name] = parts.digest([{**row, "material": name}, row["slots"]])
    return keys


def _apply(source, label, group=None, original=None):
    geometry_keys = {}
    result = _decode_packed(binary_query("commands 2", source.encode("utf-8")), geometry_keys=geometry_keys)
    geom = {"instances": {}, "meshes": {}, "materials": {}}
    for row in result["objects"]:
        name = row["name"]
        geom["instances"][name] = {"mesh": name, "position": (0, 0, 0), "angle": 0, "mirror": 1}
        geom["materials"][name] = row["slots"]
        geom["meshes"][name] = {**row, "material": name}
    revision = {"source": source, "label": label}
    group, _ = parts.commit(bpy.context, group, geom, [revision], 0,
                            expected=parts.digest(original) if original else None,
                            storage=_KEY, format_name=_FORMAT, mesh_builder=_build_packed,
                            geometry_keys=geometry_keys,
                            previous_keys=_previous_keys(source, original, result))
    return group


def create_recipe(script, *, label="Recipe"):
    """Create a local, editable collection. Never bind an existing object by name."""
    if not isinstance(label, str) or not label.strip() or len(label.encode("utf-8")) > 128 or "\0" in label:
        raise ValueError("Use a short collection label")
    return _apply(_source(script), label)


def replace_recipe(group, script):
    """Rebuild only changed parts. Refuse to overwrite hand edits."""
    state = _read(group)
    return _apply(_source(script), state["revisions"][0]["label"], group, state)


def _extend(source, command):
    lines = source.rstrip("\n").split("\n")
    for i in range(len(lines) - 1, -1, -1):
        token = lines[i].partition("#")[0].strip()
        if token:
            if token == "end":
                lines.pop(i)
            break
    return "\n".join(lines) + "\n" + command


def append_command(group, line):
    """Apply one additional line to an existing recipe."""
    line = _source(line)
    if line.count("\n") != 1 or not line.partition("#")[0].strip():
        raise ValueError("Provide one modeling command")
    state = _read(group)
    revision = state["revisions"][0]
    source = _source(_extend(revision["source"], line))
    if line.split()[0] == "check":
        return command_preview(source)
    return _apply(source, revision["label"], group, state)
