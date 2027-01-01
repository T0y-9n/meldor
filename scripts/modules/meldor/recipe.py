# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay a local modeling script without reading files or evaluating Python."""

import hashlib
import json
import re
from itertools import chain
from array import array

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


def _build_mesh(name, raw, meshes, mats, materials):
    mesh = bpy.data.meshes.new(name)
    meshes.append(mesh)
    starts, corners = raw["starts"], raw["corners"]
    faces = [corners[a:b] for a, b in zip(starts, starts[1:])]
    mesh.from_pydata(raw["positions"], [], faces)
    for slot in raw["slots"]:
        key = slot[0], parts.digest(slot)
        if key not in materials:
            materials[key] = _material(slot, mats)
        mesh.materials.append(materials[key])
    if raw["slots"]:
        mesh.polygons.foreach_set("material_index", array("i", raw["materials"]))
    # from_pydata creates the flat shading attribute. Assign all face flags
    # in one call instead of opening an attribute writer for every polygon.
    if any(raw["smooth"]):
        flat = array("b", (not smooth for smooth in raw["smooth"]))
        mesh.attributes["sharp_face"].data.foreach_set("value", flat)
    if raw["uvs"]:
        layer = mesh.uv_layers.new(name="UVMap", do_init=False)
        layer.uv.foreach_set("vector", array("f", chain.from_iterable(raw["uvs"])))
    for field, prop in (("sharp", "use_edge_sharp"), ("seams", "use_seam")):
        if raw[field]:
            pairs = {tuple(sorted(x)) for x in raw[field]}
            marked = array("b", (edge.key in pairs for edge in mesh.edges))
            if sum(marked) != len(pairs):
                raise ValueError("Edge marking refers to a missing edge")
            mesh.edges.foreach_set(prop, marked)
    for i, label in enumerate(("meldor_source_object", "meldor_source_face")):
        values = array("i", (v[i] if v[i] <= 2147483647 else -1 for v in raw["face_sources"]))
        attr = mesh.attributes.new(label, 'INT', 'FACE')
        attr.data.foreach_set("value", values)
    if mesh.validate(verbose=False):
        raise ValueError("Mesh validation required repairs. " + name)
    if raw["normals"]:
        mesh.normals_split_custom_set(raw["normals"])
    mesh.update()
    return mesh


def _apply(source, label, group=None, original=None):
    geometry_keys = {}
    result = _decode(binary_query("commands 1", source.encode("utf-8")), geometry_keys=geometry_keys)
    geom = {"instances": {}, "meshes": {}, "materials": {}}
    for row in result["objects"]:
        name = row["name"]
        geom["instances"][name] = {"mesh": name, "position": (0, 0, 0), "angle": 0, "mirror": 1}
        geom["materials"][name] = row["slots"]
        geom["meshes"][name] = {**row, "material": name}
    revision = {"source": source, "label": label}
    group, _ = parts.commit(bpy.context, group, geom, [revision], 0,
                            expected=parts.digest(original) if original else None,
                            storage=_KEY, format_name=_FORMAT, mesh_builder=_build_mesh,
                            geometry_keys=geometry_keys)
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
