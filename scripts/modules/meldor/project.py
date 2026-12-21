# SPDX-License-Identifier: GPL-3.0-or-later
"""Portable, self-contained assembly projects. Opening one never replaces the current scene."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZIP_STORED, ZipFile

import bmesh
import bpy

from . import parts

_FORMAT = "Polaris.Project/1"
_LIMITS = {"design.pma": 4, "history.json": 16, "inspection.json": 32,
           "model.blend": 512, "model.glb": 512, "manifest.json": 1}
_MIB = 1024 ** 2


def _path(value, suffix):
    path = Path(bpy.path.abspath(os.fspath(value)))
    if path.suffix.lower() != suffix or path.is_symlink():
        raise ValueError("Expected a local " + suffix + " file")
    return path


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(path, obj):
    path.write_text(parts.pack(obj) + "\n", encoding="utf-8", newline="\n")


def _check_group(group):
    objects = set(parts.members(group).values())
    if group.library or group.children or set(group.objects) != objects:
        raise ValueError("Save a local assembly without unrelated objects or child collections")
    # A Blender library includes indirect dependencies. Never silently include
    # a reference to another object, external rig, scene, script or disk file.
    dependencies = {}
    for block, users in bpy.data.user_map().items():
        for user in users:
            dependencies.setdefault(user, []).append(block)
    pending, seen = [group], set()
    while pending:
        block = pending.pop()
        if block in seen:
            continue
        seen.add(block)
        if (block.library or block.override_library or
                (isinstance(block, bpy.types.Object) and block not in objects) or
                (isinstance(block, bpy.types.Collection) and block != group) or
                isinstance(block, (bpy.types.Scene, bpy.types.Text, bpy.types.Sound,
                                   bpy.types.MovieClip, bpy.types.Volume)) or
                (isinstance(block, bpy.types.Image) and not block.packed_file)):
            raise ValueError("External assembly dependency: " + block.name)
        pending.extend(dependencies.get(block, ()))
    return objects


def _check_glb(path, objects, report, names):
    with path.open("rb") as stream:
        magic, version, size, count, chunk = struct.unpack("<4sIII4s", stream.read(20))
        if (magic != b"glTF" or version != 2 or size != path.stat().st_size or
                chunk != b"JSON" or not 0 < count <= min(size - 20, 32 * _MIB)):
            raise ValueError("Incomplete binary glTF")
        gltf = json.loads(stream.read(count))
    nodes = [n for n in gltf["nodes"] if "mesh" in n]
    for node in nodes:
        node["name"] = names[node["name"]]
    if len(nodes) != len(objects) or {n["name"] for n in nodes} != {o.name for o in objects}:
        raise ValueError("Exported objects differ from the assembly")
    if any("uri" in entry for k in ("images", "buffers") for entry in gltf.get(k, ())):
        raise ValueError("The GLB depends on external files")
    counts = []
    for mesh in gltf["meshes"]:
        total = 0
        for prim in mesh["primitives"]:
            if prim.get("mode", 4) != 4 or "POSITION" not in prim["attributes"]:
                raise ValueError("The GLB must contain triangle surfaces")
            if not report["modified"] and (not {"NORMAL", "TEXCOORD_0", "TANGENT"}.issubset(
                    prim["attributes"]) or "pbrMetallicRoughness" not in gltf["materials"][prim["material"]]):
                raise ValueError("The GLB lost UVs, shading or PBR materials")
            size = gltf["accessors"][prim["indices"]]["count"]
            if size % 3:
                raise ValueError("Incomplete triangle")
            total += size // 3
        counts.append(total)
    if sum(counts[n["mesh"]] for n in nodes) != report["actual"]["triangles"]:
        raise ValueError("Triangle count changed in the GLB")
    if not report["modified"] and len(counts) != len({o.data for o in objects}):
        raise ValueError("The GLB lost shared mesh data")

    # Only change node labels. The exported triangles and binary offsets stay intact.
    header = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header += b" " * (-len(header) % 4)
    with path.open("rb") as src, path.with_suffix(".tmp").open("xb") as dst:
        src.seek(20 + count)
        total = path.stat().st_size - count + len(header)
        dst.write(struct.pack("<4sIII4s", magic, version, total, len(header), chunk))
        dst.write(header)
        shutil.copyfileobj(src, dst, length=_MIB)
    path.with_suffix(".tmp").replace(path)


@contextmanager
def _export_geometry(objects, context, scene):
    """Freeze modifiers and triangulate n-gons only in the export scene."""
    graph = context.evaluated_depsgraph_get()
    collection = bpy.data.collections.new("Export")
    copies, meshes, names = [], {}, {}
    try:
        scene.collection.children.link(collection)
        for obj in sorted(objects, key=lambda item: item.name):
            evaluated = obj.evaluated_get(graph)
            key = (evaluated.data, tuple(s.material for s in obj.material_slots))
            if key not in meshes:
                mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=graph)
                meshes[key] = mesh
                for i, slot in enumerate(obj.material_slots):
                    if slot.link == 'OBJECT':
                        mesh.materials[i] = slot.material
                if any(len(p.vertices) > 4 for p in mesh.polygons):
                    bm = bmesh.new()
                    try:
                        bm.from_mesh(mesh)
                        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
                        bm.to_mesh(mesh)
                    finally:
                        bm.free()
                    mesh.update()
            proxy = bpy.data.objects.new(obj.name, meshes[key])
            copies.append(proxy)
            proxy.matrix_world = evaluated.matrix_world
            names[proxy.name] = obj.name
            collection.objects.link(proxy)
        yield collection, names
    finally:
        bpy.data.batch_remove([collection, *copies, *meshes.values()])


def _models(group, context, directory, report):
    objects = _check_group(group)
    # The glTF exporter changes the actual window even inside temp_override.
    # The window may differ from the collection's temporary scene.
    window = context.window
    if window is None:
        raise ValueError("A window context is required to export GLB")
    original_scene, original_layer = window.scene, window.view_layer
    scene = bpy.data.scenes.new("Assembly")
    try:
        scene.unit_settings.system = 'METRIC'
        glb = directory / "model.glb"
        with _export_geometry(objects, context, scene) as (collection, names), \
                context.temp_override(scene=scene, view_layer=scene.view_layers[0]):
            result = bpy.ops.export_scene.gltf(
                filepath=str(glb), collection=collection.name, export_format='GLB',
                export_yup=True, export_texcoords=True, export_normals=True,
                export_tangents=True, export_materials='EXPORT', export_extras=False,
                export_apply=False, export_animations=False,
                export_cameras=False, export_lights=False)
        if 'FINISHED' not in result:
            raise ValueError("The GLB exporter could not finish")
        _check_glb(glb, objects, report, names)
        scene.collection.children.link(group)
        scene.frame_set(context.scene.frame_current, subframe=context.scene.frame_subframe)
        bpy.data.libraries.write(str(directory / "model.blend"), {scene},
                                 path_remap='NONE', compress=False)
    finally:
        if window.scene != original_scene:
            window.scene = original_scene
        if window.view_layer != original_layer:
            window.view_layer = original_layer
        bpy.data.scenes.remove(scene)


def _publish(source, path):
    # Do not replace a destination created by another process during export.
    with source.open("rb") as src, path.open("xb") as dst:
        try:
            shutil.copyfileobj(src, dst, length=_MIB)
            dst.flush()
        except BaseException:
            dst.close()
            path.unlink(missing_ok=True)
            raise
    return path


def save(group, path, *, context=None):
    """Save design, revisions, diagnostics, editable geometry and a game mesh."""
    from . import __version__, design, inspect
    path = _path(path, ".pmz")
    if path.exists():
        raise FileExistsError(path)
    ctx = context or bpy.context
    state = parts.read(group)
    if ctx.mode != 'OBJECT' or group not in ctx.scene.collection.children_recursive:
        raise ValueError("Select a local assembly in Object Mode")
    with TemporaryDirectory(prefix="polaris-") as tmp:
        directory = Path(tmp)
        report = inspect(group, context=ctx)
        _json(directory / "design.pma", design(group))
        _json(directory / "history.json", state)
        _json(directory / "inspection.json", report)
        _models(group, ctx, directory, report)
        if parts.read(group) != state or parts.differences(group) != report["modified"]:
            raise ValueError("The assembly changed during export")
        manifest = {"format": _FORMAT, "version": __version__, "sha256": {
            n: _hash(directory / n) for n in _LIMITS if n != "manifest.json"}}
        _json(directory / "manifest.json", manifest)
        archive = directory / "project.pmz"
        with ZipFile(archive, "x", compression=ZIP_STORED) as output:
            for name, limit in _LIMITS.items():
                if (directory / name).stat().st_size > limit * _MIB:
                    raise ValueError("Project component too large: " + name)
                output.write(directory / name, name)
        return _publish(archive, path)


@contextmanager
def _unpack(path):
    path = _path(path, ".pmz")
    if not path.is_file() or path.stat().st_size > (sum(_LIMITS.values()) + 1) * _MIB:
        raise ValueError("Missing or oversized project")
    with TemporaryDirectory(prefix="polaris-") as tmp:
        directory = Path(tmp)
        try:
            with ZipFile(path) as source:
                if sorted(source.namelist()) != sorted(_LIMITS):
                    raise ValueError("Unknown, duplicate or missing project entries")
                for name, limit in _LIMITS.items():
                    info = source.getinfo(name)
                    if (info.compress_type != ZIP_STORED or info.flag_bits & 1 or
                            not 0 < info.file_size <= limit * _MIB or info.compress_size != info.file_size):
                        raise ValueError("Invalid project entry: " + name)
                    with source.open(name) as src, (directory / name).open("xb") as dst:
                        shutil.copyfileobj(src, dst, length=_MIB)
            manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
            expected = {n: _hash(directory / n) for n in _LIMITS if n != "manifest.json"}
            if manifest["format"] != _FORMAT or manifest["sha256"] != expected:
                raise ValueError("Project integrity check failed")
            state = json.loads((directory / "history.json").read_text("utf-8"))
            design = json.loads((directory / "design.pma").read_text("utf-8"))
            report = json.loads((directory / "inspection.json").read_text("utf-8"))
            if (state["format"] != parts.FORMAT or type(state["cursor"]) is not int or
                    not 0 <= state["cursor"] < len(state["revisions"]) or
                    state["revisions"][state["cursor"]]["design"] != design):
                raise ValueError("The current design does not match the history")
        except (BadZipFile, KeyError, TypeError, IndexError, UnicodeError, RecursionError) as exc:
            raise ValueError("Damaged Polaris project") from exc
        yield directory, state, report


def extract(path, target):
    """Copy one verified file by extension without opening the embedded scene."""
    suffix = Path(target).suffix.lower()
    name = {".blend": "model.blend", ".glb": "model.glb", ".pma": "design.pma"}.get(suffix)
    if not name:
        raise ValueError("Choose a .blend, .glb or .pma destination")
    with _unpack(path) as (directory, _, _):
        return _publish(directory / name, _path(target, suffix))


def open_project(path, *, context=None):
    """Append one trusted project as a local collection. Checksums detect damage, not authorship."""
    ctx = context or bpy.context
    if ctx.mode != 'OBJECT' or ctx.scene.library or abs(ctx.scene.unit_settings.scale_length - 1) > 1e-7:
        raise ValueError("Open the project in a local scene in Object Mode with unit scale 1.0")
    with _unpack(path) as (directory, state, report):
        before = set(bpy.data.user_map())
        try:
            with bpy.data.libraries.load(str(directory / "model.blend"), link=False) as (source, dest):
                if (len(source.collections) != 1 or len(source.objects) != len(state["members"]) or
                        source.texts or source.libraries):
                    raise ValueError("Unexpected data in the project library")
                dest.collections = list(source.collections)
            group = dest.collections[0]
            if parts.read(group) != state or parts.differences(group) != report["modified"]:
                raise ValueError("Editable geometry and project history disagree")
            objects = _check_group(group)
            state["id"] = uuid4().hex
            for obj in objects:
                obj[parts.ID] = state["id"]
            group[parts.KEY] = parts.encode(state)
            ctx.scene.collection.children.link(group)
            ctx.view_layer.update()
        except Exception:
            added = set(bpy.data.user_map()) - before
            if added:
                bpy.data.batch_remove(added)
            raise
    return group
