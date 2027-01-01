# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply a validated assembly revision. Never reset or rename the user's scene."""

from array import array
from functools import lru_cache
import hashlib
import json
import math
import sys
from uuid import uuid4

import bpy

from . import mesh_support

KEY = "polaris_design"
ID = "polaris_assembly"
PART = "polaris_part"
PROTOTYPE = "polaris_mesh"
FORMAT = "Polaris.Assembly/1"


def pack(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(pack(data).encode("utf-8")).hexdigest()


def encode(state):
    text = pack({"state": state, "checksum": digest(state)})
    if len(text.encode("utf-8")) > 16 * 1024 * 1024:
        raise ValueError("Assembly history is full. Save a design and start a new assembly")
    return text


def read(group, *, storage=KEY, format_name=FORMAT):
    if not isinstance(group, bpy.types.Collection) or storage not in group:
        raise ValueError("Select a Meldor assembly")
    try:
        payload = json.loads(group[storage])
        state = payload["state"]
        if (state["format"] != format_name or digest(state) != payload["checksum"] or
                not (0 <= state["cursor"] < len(state["revisions"])) or
                not isinstance(state["members"], dict)):
            raise ValueError("Incorrect assembly state")
    except (IndexError, KeyError, TypeError, ValueError) as err:
        raise ValueError("Damaged or unsupported Meldor assembly. The original was kept") from err
    return state


def members(group, state=None):
    state = state or read(group)
    result = {}
    for obj in group.objects:
        if obj.get(ID) != state["id"]:
            continue
        key = obj.get(PART)
        if not key or key in result or obj.type != 'MESH' or key not in state["members"]:
            raise ValueError("A part was duplicated or replaced outside the design")
        result[key] = obj
    missing = state["members"].keys() - result.keys()
    if missing:
        raise ValueError("Missing assembly part: " + min(missing))
    return result


def assembly(obj):
    if obj is None or not obj.get(ID):
        raise ValueError("Select an object generated from a Polaris design")
    groups = [c for c in obj.users_collection if KEY in c and read(c)["id"] == obj[ID]]
    if len(groups) != 1:
        raise ValueError("A part must refer to exactly one assembly")
    return groups[0]


# Both paths must produce the same SHA-256 for saved parts and recipe geometry.
# Below this size the Windows API setup costs more than it saves.
_CNG_MIN_CORNERS = 4096


@lru_cache(maxsize=1)
def _cng():
    from ctypes import WinDLL, POINTER, c_void_p, c_uint32, c_int32

    dll = WinDLL("bcrypt.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    dll.BCryptCreateHash.argtypes = (c_void_p, POINTER(c_void_p), c_void_p, c_uint32,
                                     c_void_p, c_uint32, c_uint32)
    dll.BCryptHashData.argtypes = dll.BCryptFinishHash.argtypes = (c_void_p, c_void_p, c_uint32, c_uint32)
    dll.BCryptDestroyHash.argtypes = (c_void_p,)
    for fn in (dll.BCryptCreateHash, dll.BCryptHashData, dll.BCryptFinishHash, dll.BCryptDestroyHash):
        fn.restype = c_int32
    return dll


def _check_status(status):
    if status < 0:
        raise RuntimeError(f"Could not compute mesh fingerprint (0x{status & 0xffffffff:08x})")


class _WindowsFingerprint:
    def __enter__(self):
        from ctypes import byref, c_void_p
        self._dll = _cng()
        self._handle = c_void_p()
        # BCRYPT_SHA256_ALG_HANDLE on Windows 10 and later. CNG owns the storage.
        _check_status(self._dll.BCryptCreateHash(0x41, byref(self._handle), None, 0, None, 0, 0))
        return self

    def __exit__(self, exc_type, exc, traceback):
        handle, self._handle = self._handle, None
        result = self._dll.BCryptDestroyHash(handle)
        if exc_type is None:
            _check_status(result)

    def update(self, data):
        from ctypes import byref, c_ubyte
        # Only the private byte strings and arrays produced below are passed to CNG.
        if not data:
            return
        if type(data) is bytes:
            buf, size = data, len(data)
        elif isinstance(data, array):
            buf, size = byref(c_ubyte.from_buffer(data)), len(data) * data.itemsize
        else:
            raise TypeError("Expected mesh bytes or an array")
        if size > 0xffffffff:
            raise OverflowError("Mesh attribute exceeds Windows buffer limit")
        _check_status(self._dll.BCryptHashData(self._handle, buf, size, 0))

    def hexdigest(self):
        from ctypes import c_ubyte
        out = (c_ubyte * 32)()
        _check_status(self._dll.BCryptFinishHash(self._handle, out, len(out), 0))
        return bytes(out).hex()


def _geometry_stamp(name, slots, fields, corner_count):
    def sign(h):
        h.update(pack([name, slots]).encode("utf-8"))
        for encoded in fields:
            h.update(b"\n")
            h.update(encoded)
        return h.hexdigest()

    if sys.platform == "win32" and corner_count >= _CNG_MIN_CORNERS:
        with _WindowsFingerprint() as h:
            return sign(h)
    return sign(hashlib.sha256())


def _mesh_stamp(mesh):
    if sys.platform == "win32" and len(mesh.loops) >= _CNG_MIN_CORNERS:
        with _WindowsFingerprint() as h:
            return _mesh_fingerprint(mesh, h)
    return _mesh_fingerprint(mesh, hashlib.sha256())


def _mesh_fingerprint(mesh, h):

    def feed(items, prop, code, width):
        values = array(code, [0]) * (len(items) * width)
        if values:
            items.foreach_get(prop, values)
        h.update(values)

    # These built-in Blender attributes store the exact data exposed through
    # the per-element RNA properties. Read them in bulk, in the same order.
    attrs = mesh.attributes
    if mesh.vertices:
        feed(attrs["position"].data, "vector", 'f', 3)
    if mesh.edges:
        feed(attrs[".edge_verts"].data, "value", 'i', 2)
    if mesh.loops:
        feed(attrs[".corner_vert"].data, "value", 'i', 1)
    feed(mesh.polygons, "loop_start", 'i', 1)
    if mesh.polygons:
        materials = attrs.get("material_index")
        if materials is None:
            h.update(bytes(len(mesh.polygons) * array("i").itemsize))
        else:
            feed(materials.data, "value", 'i', 1)
        # Blender stores flat shading; use_smooth is its inverse.
        sharp = attrs.get("sharp_face")
        if sharp is None:
            h.update(b"\x01" * len(mesh.polygons))
        else:
            flags = array("b", [0]) * len(mesh.polygons)
            sharp.data.foreach_get("value", flags)
            h.update(flags.tobytes().translate(bytes.maketrans(b"\0\1", b"\1\0")))
    for attr in sorted(mesh.attributes, key=lambda a: a.name):
        if attr.name.startswith((".select", ".hide", "." + "uv_select")):
            continue
        if attr.name in ("position", ".edge_verts", ".corner_vert", ".corner_edge",
                         "material_index", "sharp_face", ".uv_vert", ".uv_edge"):
            continue
        h.update(pack((attr.name, attr.domain, attr.data_type, len(attr.data))).encode())
        spec = {"FLOAT": ("value", "f", 1), "FLOAT_VECTOR": ("vector", "f", 3),
                "FLOAT2": ("vector", "f", 2), "INT": ("value", "i", 1),
                "BOOLEAN": ("value", "b", 1), "FLOAT_COLOR": ("color", "f", 4),
                "BYTE_COLOR": ("color", "f", 4)}.get(attr.data_type)
        if spec:
            feed(attr.data, *spec)
    h.update(pack([layer.name for layer in mesh.uv_layers]).encode())
    h.update(pack([mesh.shape_keys is not None, mesh.has_custom_normals]).encode())
    return h.hexdigest()


def _material_stamp(mat):
    if mat is None:
        return None
    data = [mat.get("polaris_finish", ""), list(mat.diffuse_color), mat.metallic, mat.roughness]
    tree = mat.node_tree
    if tree:
        for node in tree.nodes:
            attrs = []
            for socket in node.inputs:
                if not hasattr(socket, "default_value"):
                    continue
                value = socket.default_value
                if isinstance(value, (int, float, bool, str)):
                    attrs.append(value)
                elif hasattr(value, "__len__"):
                    attrs.append(list(value))
            data.append([node.type, attrs, node.mute])
        data.append(sorted((link.from_node.name, link.from_socket.identifier,
                            link.to_node.name, link.to_socket.identifier) for link in tree.links))
    return digest(data)


def _object_stamp(obj, mesh_cache, mat_cache):
    if obj.data not in mesh_cache:
        mesh_cache[obj.data] = _mesh_stamp(obj.data)
    finishes = []
    for slot in obj.material_slots:
        mat = slot.material
        if mat not in mat_cache:
            mat_cache[mat] = _material_stamp(mat)
        finishes.append((slot.link, mat_cache[mat]))
    return digest([mesh_cache[obj.data], finishes,
                   list(obj.location), list(obj.rotation_euler), obj.rotation_mode, list(obj.scale),
                   list(obj.delta_location), list(obj.delta_rotation_euler), list(obj.delta_scale),
                   obj.parent is not None, len(obj.modifiers), len(obj.constraints),
                   len(obj.vertex_groups), obj.animation_data is not None])


def differences(group, state=None, objects=None):
    state = state or read(group)
    objects = objects if objects is not None else members(group, state)
    meshes, mats, by_data, by_name, changed = {}, {}, {}, {}, set()
    for key, obj in objects.items():
        saved = state["members"][key]
        if obj.mode != 'OBJECT':
            raise ValueError("Return to Object Mode before checking a design")
        if _object_stamp(obj, meshes, mats) != saved["actual"]:
            changed.add(key)
        name = saved["prototype"]
        by_data.setdefault(obj.data, {}).setdefault(name, []).append(key)
        by_name.setdefault(name, {}).setdefault(obj.data, []).append(key)
    for index in (by_data, by_name):
        for groups in index.values():
            if len(groups) > 1:
                changed.update(key for keys in groups.values() for key in keys)
    return sorted(changed)


def _geometry_key(geo, mesh):
    return digest([mesh, geo["materials"][mesh["material"]]])


def _specifications(geo, mesh_keys=None):
    if mesh_keys is None:
        mesh_keys = {key: _geometry_key(geo, mesh) for key, mesh in geo["meshes"].items()}
    return {key: {"prototype": pose["mesh"], "geometry": mesh_keys[pose["mesh"]],
                  "pose": digest(pose)} for key, pose in geo["instances"].items()}


def plan(geo, state=None):
    return _plan_members(_specifications(geo), state)


def _plan_members(after, state):
    before = state["members"] if state else {}
    shared = before.keys() & after.keys()
    changed = [k for k in shared if any(before[k][f] != after[k][f] for f in after[k])]
    return {"add": sorted(after.keys() - before.keys()), "remove": sorted(before.keys() - after.keys()),
            "update": sorted(changed), "keep": sorted(shared - set(changed))}


def _discard(pool, items):
    for block in items:
        if block and block.users == 0 and not block.library:
            pool.remove(block)


def _make_mesh(name, raw, mat, created, *, database=None):
    mesh = (bpy.data if database is None else database).meshes.new(name)
    created.append(mesh)
    mesh.from_pydata(raw["v"], [], raw["f"])
    if mesh.validate(verbose=False):
        raise ValueError("Blender had to repair " + name)
    mesh.materials.append(mat)
    mesh_support.uv_and_edges(mesh, raw["smooth"],
                              raw.get("uv", mesh_support._NO_EXPLICIT_UV))
    if "uv_offset" in raw:
        du, dv = raw["uv_offset"]
        from struct import pack
        import sys
        from .dispatch import UV_BATCH_CORNERS, uv_vectors

        layer = mesh.uv_layers.active.uv
        coords = array("f", [0.0]) * (2 * len(layer))
        if coords:
            layer.foreach_get("vector", coords)
            if sys.byteorder != "little":
                coords.byteswap()
            header = pack("<dd", du, dv)
            if len(layer) <= UV_BATCH_CORNERS:
                coords = uv_vectors("uv_offset 1", header + coords.tobytes(), len(layer))
            else:
                # Only the scratch buffer changes if a later request fails.
                for start in range(0, len(layer), UV_BATCH_CORNERS):
                    end = min(start + UV_BATCH_CORNERS, len(layer))
                    block = memoryview(coords)[2 * start:2 * end].tobytes()
                    coords[2 * start:2 * end] = uv_vectors("uv_offset 1", header + block, end - start)
            layer.foreach_set("vector", coords)
    return mesh


def referenced_part(obj):
    """Replacing this part would also affect users outside the assembly."""
    return bool(obj.library or obj.data.library or len(obj.users_collection) != 1 or obj.children)


def commit(context, group, geo, revisions, cursor, expected=None, *,
           storage=KEY, format_name=FORMAT, mesh_builder=None, geometry_keys=None,
           previous_keys=None):
    """Validate all replacements first, then change only affected objects."""
    if context.mode != 'OBJECT':
        raise ValueError("Return to Object Mode to update an assembly")
    if not context.scene or context.scene.library:
        raise ValueError("A local scene is required")
    if not math.isclose(context.scene.unit_settings.scale_length, 1.0, abs_tol=1e-7):
        raise ValueError("Designs use metres. Use a scene with unit scale 1.0")
    original = read(group, storage=storage, format_name=format_name) if group else None
    if group and (group.library or group.override_library or
                  group not in context.scene.collection.children_recursive):
        raise ValueError("Edit this assembly in its local source scene")
    if expected is not None and (not original or digest(original) != expected):
        raise ValueError("The assembly changed after the preview")
    existing = members(group, original) if original else {}
    manual = set(differences(group, original, existing)) if original else set()
    specs = _specifications(geo, geometry_keys)
    if previous_keys and original:
        # Update the in-memory key only after the saved representation matches.
        # The new key persists only when the whole edit succeeds.
        for name, spec in specs.items():
            prior = original["members"].get(name)
            if prior and prior["geometry"] == previous_keys.get(name):
                prior["geometry"] = spec["geometry"]
    changes = _plan_members(specs, original)
    touched = set(changes["update"] + changes["remove"])
    blocked = manual & touched
    if blocked:
        raise ValueError("Hand-edited part protected: " + min(blocked))
    for name in touched:
        obj = existing[name]
        if referenced_part(obj):
            raise ValueError("Externally referenced part protected: " + name)
    if mesh_builder is not None and group:
        if group.users != 1 or any(c.instance_collection == group for c in bpy.data.objects):
            raise ValueError("Shared recipe protected")
        for name in touched:
            obj = existing[name]
            if (obj.users != 1 or obj.data.users != 1 or obj.data.animation_data or
                    obj.data.shape_keys or obj.override_library or obj.data.override_library or
                    obj.data.keys() or set(obj.keys()) - {ID, PART, PROTOTYPE}):
                raise ValueError("Externally edited part protected: " + name)
    if not geo["instances"] and (mesh_builder is None or group is None):
        raise ValueError("The design did not place any parts")
    if len(geo["instances"]) > 32768:
        raise ValueError("Too many objects for one assembly")
    saved = original["members"] if original else {}
    state = {"id": original["id"] if original else uuid4().hex, "format": format_name,
             "cursor": cursor, "revisions": revisions, "members": specs}
    meshes, materials = {}, {}
    for key, obj in existing.items():
        prev = saved[key]
        tag = prev["prototype"]
        if key not in manual:
            meshes[(tag, prev["geometry"])] = obj.data
            for mat in obj.data.materials:
                if mat and "polaris_finish" in mat:
                    materials[(mat["polaris_finish"], mat.get("polaris_recipe"))] = mat
    new_meshes, new_mats, new_objects = [], [], []
    old_meshes, restored, removed = set(), [], []
    fresh = group is None
    if fresh:
        group = bpy.data.collections.new("Meldor · " + revisions[cursor]["label"][:45])
    prior = group.get(storage)
    linked = False
    try:
        prepared = {}
        for name in changes["update"] + changes["add"]:
            record = state["members"][name]
            key = record["prototype"], record["geometry"]
            if key not in meshes:
                tag = key[0]
                raw = geo["meshes"][tag]
                if mesh_builder is not None:
                    meshes[key] = mesh_builder(tag, raw, new_meshes, new_mats, materials)
                    prepared[name] = meshes[key]
                    continue
                finish = raw["material"]
                params = geo["materials"][finish]
                mat_key = finish, digest(params)
                if mat_key not in materials:
                    mat = mesh_support.build_material(finish, params)
                    new_mats.append(mat)
                    mat["polaris_finish"], mat["polaris_recipe"] = mat_key
                    materials[mat_key] = mat
                meshes[key] = _make_mesh(tag, raw, materials[mat_key], new_meshes)
            prepared[name] = meshes[key]

        # Unchanged objects keep their actual mesh, name, annotations and edits.
        for name in changes["keep"]:
            state["members"][name] = saved[name]
        mesh_cache, mat_cache = {}, {}
        for name, mesh in prepared.items():
            pose = geo["instances"][name]
            if name in existing:
                obj = existing[name]
                restored.append((obj, obj.data, list(obj.location), list(obj.rotation_euler),
                                 list(obj.scale), obj[PROTOTYPE]))
                old_meshes.add(obj.data)
                obj.data = mesh
            else:
                obj = bpy.data.objects.new(name, mesh)
                new_objects.append(obj)
                obj[ID], obj[PART] = state["id"], name
                group.objects.link(obj)
            obj[PROTOTYPE] = pose["mesh"]
            obj.location = pose["position"]
            obj.rotation_euler = (0.0, 0.0, pose["angle"])
            obj.scale = (1.0, pose["mirror"], 1.0)
            state["members"][name]["actual"] = _object_stamp(obj, mesh_cache, mat_cache)
        group[storage] = encode(state)
        for name in changes["remove"]:
            obj = existing[name]
            old_meshes.add(obj.data)
            group.objects.unlink(obj)
            removed.append(obj)
        if fresh:
            context.scene.collection.children.link(group)
            linked = True
        context.view_layer.update()
    except Exception:
        if linked:
            context.scene.collection.children.unlink(group)
        for obj in removed:
            group.objects.link(obj)
        for obj, mesh, pos, rot, scale, original_tag in restored:
            obj.data, obj.location, obj.rotation_euler, obj.scale = mesh, pos, rot, scale
            obj[PROTOTYPE] = original_tag
        for obj in new_objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        if fresh:
            bpy.data.collections.remove(group)
        elif prior is not None:
            group[storage] = prior
        _discard(bpy.data.meshes, new_meshes)
        _discard(bpy.data.materials, new_mats)
        raise
    _discard(bpy.data.objects, removed)
    old_mats = {m for mesh in old_meshes for m in mesh.materials if m and "polaris_finish" in m}
    _discard(bpy.data.meshes, old_meshes)
    _discard(bpy.data.materials, old_mats)
    return group, changes
