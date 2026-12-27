# SPDX-License-Identifier: GPL-3.0-or-later
"""Assign packed base-color images to individual mesh faces in Edit Mode."""

from array import array
import hashlib
from pathlib import Path

import bmesh
import bpy
from bpy.props import EnumProperty, StringProperty
from mathutils import Vector

_UV_KEY = "meldor_face_uv"
_UV_STAMP = "meldor_face_uv_stamp"
_IMAGE_KEY = "meldor_face_image_sha256"
_TITLE = "Apply Image to Faces"
_JA = {
    _TITLE: "選択面に画像を貼る",
    "Fit an image to each selected face, leaving the other faces unchanged": "選択した面だけに画像を貼ります",
    "Mapping": "貼り方", "Fit Each Face": "各面に合わせる", "Active UV": "現在のUVを使う",
    "Rotation": "回転", "Image": "画像", "Apply": "適用",
    "Also apply to the other objects using this mesh?": "同じメッシュを使うほかの物体にも貼りますか？",
    "Only This Object": "この物体だけ",
    "All Objects Sharing This Mesh": "共有するすべての物体",
    "Make a separate copy of the mesh": "この物体のメッシュを複製して共有を解除します",
    "Keep the mesh shared": "メッシュの共有を維持します",
    "Choose which objects to change": "変更する物体を選んでください",
    "Choose an image with the folder button": "フォルダーのボタンから画像を選んでください",
    "Map the image separately on each face": "1面ごとに画像を配置します",
    "Use the current UV layout without changing it": "現在のUV配置を保ちます",
    "Select at least one visible face": "表示中の面を1つ以上選択してください",
    "Edit one mesh at a time": "1つのメッシュだけを編集してください",
    "Image will be packed into the project": "画像は作品に埋め込まれます",
    "Select an existing UV map or choose Fit Each Face": "UVマップを選ぶか「各面に合わせる」を使ってください",
    "A selected face has no usable area": "選択した面に面積のないものがあります",
    "Choose a readable image file": "読み込める画像ファイルを選んでください",
    "Fit Each Face adds a second UV map.": "「各面に合わせる」でUVが2枚になります。",
    "Edited UVs may need a second map.": "UVを手で編集した場合は2枚目が必要です。",
    "Reduce supports up to two UV maps.": "減面で扱えるUVは2枚までです。",
    "Reduction must match across both maps.": "2枚のUVで減面結果が違うと処理を止めます。",
    "To keep two maps, choose Active UV.": "UVを2枚に保つには「現在のUVを使う」を選択。",
    "Edits may add a third map and block reduction.": "手編集後にUVが3枚になると減面できません。",
    "No free UV map slot": "UVマップの空きがありません",
    "Image applied to %d face(s)": "%d面に画像を貼りました",
}


def _tr(message):
    return bpy.app.translations.pgettext_iface(message)


def _project(face, turns):
    # Align the top of side faces with local Z. Use local Y for caps.
    n = face.normal.normalized()
    up = Vector((0, 1, 0)) if abs(n.z) > 0.999 else Vector((0, 0, 1))
    u = up.cross(n).normalized()
    v = n.cross(u)
    points = [(p.co.dot(u), p.co.dot(v)) for p in face.verts]
    xs, ys = zip(*points)
    x, y = min(xs), min(ys)
    w, h = max(xs) - x, max(ys) - y
    if not (w > 0 and h > 0 and face.calc_area() > 0):
        raise ValueError("A selected face has no usable area")
    coords = [((a - x) / w, (b - y) / h) for a, b in points]
    for _ in range(turns):
        coords = [(1 - b, a) for a, b in coords]
    return coords


def _stamp(bm, layer, faces=(), snapshot=None):
    # Keep all checks local to one operator invocation. Read every UV before
    # reusing a layer, including unselected faces and hidden faces.
    if snapshot is None:
        coords = bytearray()
        append = coords.extend
        offsets = array('Q')
        targets = iter(faces)
        target = next(targets, None)
        for face in bm.faces:
            if face == target:
                offsets.append(len(coords))
                target = next(targets, None)
            for loop in face.loops:
                # A UV is a contiguous mathutils.Vector of two native floats.
                append(loop[layer].uv)
    else:
        # Painting does not change topology. Read back just the written UVs
        # into the original buffer, preserving the full-map file format.
        coords, offsets = snapshot
        for face, start in zip(faces, offsets, strict=True):
            for loop in face.loops:
                coords[start:start + 8] = loop[layer].uv
                start += 8
    return hashlib.sha256(coords).hexdigest(), (coords, offsets)


# Edit-mode undo restores the BMesh, but not the ID properties on the Mesh.
# Remember only known stamps at actual undo steps. Never adopt UV coordinates
# from an undo callback: they might belong to a hand-edited replacement map.
_steps = {}


@bpy.app.handlers.persistent
def _clear_steps(*_):
    _steps.clear()


def _step_key(me, step):
    return (me.session_uid, step.as_pointer(), step.name)


def _remember(me):
    stack = bpy.context.window_manager.undo_stack
    if not stack or not stack.active or stack.active.type != 'EDIT_MESH':
        return
    name, stamp = me.get(_UV_KEY), me.get(_UV_STAMP)
    if not isinstance(name, str) or not isinstance(stamp, str):
        return
    live = {step.as_pointer() for step in stack.steps}
    for key in tuple(_steps):
        if key[1] not in live:
            del _steps[key]
    _steps[_step_key(me, stack.active)] = name, stamp


@bpy.app.handlers.persistent
def _before_history(*_):
    obj = bpy.context.edit_object
    if _steps and obj and obj.type == 'MESH' and any(k[0] == obj.data.session_uid for k in _steps):
        _remember(obj.data)


@bpy.app.handlers.persistent
def _after_history(*_):
    obj = bpy.context.edit_object
    stack = bpy.context.window_manager.undo_stack
    if not (_steps and obj and obj.type == 'MESH' and stack and stack.active):
        return
    me = obj.data
    saved = _steps.get(_step_key(me, stack.active))
    if saved and me.get(_UV_KEY) == saved[0] and me.get(_UV_STAMP) != saved[1]:
        me[_UV_STAMP] = saved[1]


_handlers = (
    (bpy.app.handlers.load_post, _clear_steps),
    (bpy.app.handlers.undo_pre, _before_history),
    (bpy.app.handlers.undo_post, _after_history),
    (bpy.app.handlers.redo_pre, _before_history),
    (bpy.app.handlers.redo_post, _after_history),
)


def _free_name(mesh, bm):
    names = {a.name for a in mesh.attributes}
    for domain in (bm.verts, bm.edges, bm.faces, bm.loops):
        for kind in dir(domain.layers):
            if not kind.startswith('_'):
                layers = getattr(domain.layers, kind)
                if hasattr(layers, "keys"):
                    names.update(layers.keys())
    base = "Meldor Face UV"
    if base not in names:
        return base
    i = 1
    while f"{base}.{i:03d}" in names:
        i += 1
    return f"{base}.{i:03d}"


def _source(socket):
    return next((l.from_node for l in socket.links if l.is_valid and not l.is_muted and not l.from_node.mute), None)


def _existing(obj, digest, uv_name):
    for i, slot in enumerate(obj.material_slots):
        mat = slot.material
        if not mat or mat.get(_IMAGE_KEY) != digest or not mat.node_tree:
            continue
        nodes = mat.node_tree.nodes
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output and not n.mute), None)
        shader = _source(out.inputs['Surface']) if out else None
        if not shader or shader.type != 'BSDF_PRINCIPLED':
            continue
        color = shader.inputs['Base Color']
        tex = _source(color)
        if not tex or tex.type != 'TEX_IMAGE' or color.links[0].from_socket != tex.outputs['Color']:
            continue
        if not tex.image or tex.image.is_dirty or not tex.image.packed_file:
            continue
        uv = _source(tex.inputs['Vector'])
        if uv and uv.type == 'UVMAP' and uv.uv_map == uv_name:
            if hashlib.sha256(tex.image.packed_file.data).hexdigest() == digest:
                # Object-level slot overrides may hide the image on a linked copy.
                if any(i >= len(o.material_slots) or o.material_slots[i].material != mat
                       for o in bpy.data.objects if o.data == obj.data):
                    continue
                return i
    return None


def _material(image, uv_name, digest):
    mat = bpy.data.materials.new("Face · " + Path(image.name).stem)
    try:
        mat[_IMAGE_KEY] = digest
        tree = mat.node_tree
        shader = next(node for node in tree.nodes if node.type == 'BSDF_PRINCIPLED')
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        tex.location = shader.location + Vector((-360, 0))
        uv = tree.nodes.new("ShaderNodeUVMap")
        uv.uv_map = uv_name
        uv.location = tex.location + Vector((-220, 0))
        tree.links.new(uv.outputs['UV'], tex.inputs['Vector'])
        tree.links.new(tex.outputs['Color'], shader.inputs['Base Color'])
        tree.nodes.active = tex
        return mat
    except Exception:
        bpy.data.materials.remove(mat)
        raise


def _uv_hint(mesh, mapping):
    # Use live edit layers. Never scan UV coordinates on a dialog redraw.
    layers = bmesh.from_edit_mesh(mesh).loops.layers.uv
    if len(layers) > 2:
        return ("Reduce supports up to two UV maps.",)
    prior = mesh.get(_UV_KEY)
    owned = isinstance(prior, str) and layers.get(prior) is not None
    if len(layers) == 2:
        if mapping == 'FIT' and owned:
            return "Edits may add a third map and block reduction.", "To keep two maps, choose Active UV."
        if mapping == 'FIT':
            return "Reduce supports up to two UV maps.", "To keep two maps, choose Active UV."
        return ("Reduction must match across both maps.",)
    if not layers or mapping != 'FIT':
        return ()
    if owned:
        reason = "Edited UVs may need a second map."
    else:
        reason = "Fit Each Face adds a second UV map."
    return reason, "Reduction must match across both maps."


def _shared(obj):
    return obj.data.users > 1 and any(o != obj and o.data == obj.data for o in bpy.data.objects)


def assign(context, path, mapping, rotation, scope):
    obj = context.edit_object
    if len(context.objects_in_mode) != 1:
        raise ValueError("Edit one mesh at a time")
    if not _shared(obj) or scope == 'ALL':
        return _paint(obj, path, mapping, rotation)
    if scope != 'ONE':
        raise ValueError("Choose which objects to change")
    original = obj.data
    duplicate = None
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
        duplicate = original.copy()
        obj.data = duplicate
        bpy.ops.object.mode_set(mode='EDIT')
        return _paint(obj, path, mapping, rotation)
    except Exception:
        if obj.mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
        obj.data = original
        if duplicate is not None and not duplicate.users:
            bpy.data.meshes.remove(duplicate)
        bpy.ops.object.mode_set(mode='EDIT')
        raise


def _paint(obj, path, mapping, rotation):
    me = obj.data
    bm = bmesh.from_edit_mesh(me)
    faces = [face for face in bm.faces if face.select and not face.hide]
    if not faces:
        raise ValueError("Select at least one visible face")
    uv = bm.loops.layers.uv
    fit = mapping == 'FIT'
    old_name = me.get(_UV_KEY)
    layer = uv.get(old_name) if fit and isinstance(old_name, str) else None
    snapshot = None
    if layer is not None:
        stamp, snapshot = _stamp(bm, layer, faces)
        if me.get(_UV_STAMP) != stamp:
            layer = snapshot = None
        else:
            _remember(me)
    if not fit:
        layer = uv.active
        if layer is None:
            raise ValueError("Select an existing UV map or choose Fit Each Face")
    if layer is None and len(uv) >= 8:
        raise ValueError("No free UV map slot")
    coords = [_project(f, int(rotation) // 90) for f in faces] if fit else None
    if not path.is_file():
        raise ValueError("Choose a readable image file")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    index = _existing(obj, digest, layer.name) if layer is not None else None
    slots = len(me.materials)
    old_indices = [f.material_index for f in faces]
    old_uv = [[tuple(l[layer].uv) for l in f.loops] for f in faces] if fit and layer is not None else None
    made_layer = False
    img = mat = None
    try:
        if index is None:
            img = bpy.data.images.load(str(path), check_existing=False)
            if img.source != 'FILE' or min(img.size) < 1:
                raise ValueError("Choose a readable image file")
            img.pack()
            if not img.packed_file or hashlib.sha256(img.packed_file.data).hexdigest() != digest:
                raise ValueError("Choose a readable image file")
            if layer is None:
                layer = uv.new(_free_name(me, bm))
                made_layer = True
                me[_UV_KEY] = layer.name
            mat = _material(img, layer.name, digest)
            if not slots and len(faces) < len(bm.faces):
                # A new material in slot zero would also color every untouched face.
                me.materials.append(None)
            me.materials.append(mat)
            index = len(me.materials) - 1
        for i, face in enumerate(faces):
            face.material_index = index
            if fit:
                for loop, point in zip(face.loops, coords[i]):
                    loop[layer].uv = point
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
        if fit:
            me[_UV_STAMP] = _stamp(bm, layer, faces, snapshot)[0]
    except Exception:
        for i, face in enumerate(faces):
            face.material_index = old_indices[i]
            if old_uv:
                for loop, point in zip(face.loops, old_uv[i]):
                    loop[layer].uv = point
        if made_layer:
            uv.remove(layer)
            if old_name is None:
                del me[_UV_KEY]
            else:
                me[_UV_KEY] = old_name
        while len(me.materials) > slots:
            me.materials.pop(index=len(me.materials) - 1)
        if mat is not None and not mat.users:
            bpy.data.materials.remove(mat)
        if img is not None and not img.users:
            bpy.data.images.remove(img)
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
        raise
    return len(faces)


def _extension_active():
    return hasattr(bpy.types, "MESH_OT_meldor_face_texture")


class MESH_OT_meldor_apply_face_image(bpy.types.Operator):
    bl_idname = "mesh.meldor_apply_face_image"
    bl_label = _TITLE
    bl_description = "Fit an image to each selected face, leaving the other faces unchanged"
    bl_options = {'REGISTER', 'UNDO'}
    filepath: StringProperty(name="Image", subtype='FILE_PATH', options={'SKIP_SAVE'})
    scope: EnumProperty(name="Scope", options={'SKIP_SAVE'}, items=[
        ('ONE', "Only This Object", "Make a separate copy of the mesh"),
        ('ALL', "All Objects Sharing This Mesh", "Keep the mesh shared")])
    mapping: EnumProperty(name="Mapping", items=[
        ('FIT', "Fit Each Face", "Map the image separately on each face"),
        ('ACTIVE', "Active UV", "Use the current UV layout without changing it")])
    rotation: EnumProperty(name="Rotation", items=[(str(a), str(a) + "°", "") for a in (0, 90, 180, 270)])

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.edit_object is not None and not _extension_active()

    def invoke(self, context, event):
        if _shared(context.edit_object):
            self.scope = 'ONE'
        return context.window_manager.invoke_props_dialog(
            self, width=398, title=_tr(_TITLE), confirm_text=_tr("Apply"), translate=False)

    def draw(self, context):
        layout = self.layout
        if _shared(context.edit_object):
            box = layout.box()
            box.label(text=_tr("Also apply to the other objects using this mesh?"), translate=False, icon='LINKED')
            box.column(align=True).prop(self, "scope", expand=True)
        layout.prop(self, "filepath")
        layout.prop(self, "mapping")
        if self.mapping == 'FIT':
            layout.prop(self, "rotation")
        hints = _uv_hint(context.edit_object.data, self.mapping)
        if hints:
            info = layout.column(align=True)
            for i, text in enumerate(hints):
                info.label(text=_tr(text), translate=False, icon='INFO' if i == 0 else 'BLANK1')
        layout.label(text=_tr("Image will be packed into the project"), translate=False, icon='PACKAGE')

    def execute(self, context):
        try:
            if not self.filepath:
                raise ValueError("Choose an image with the folder button")
            scope = self.scope if self.properties.is_property_set("scope") else None
            count = assign(context, Path(bpy.path.abspath(self.filepath)), self.mapping, self.rotation, scope)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, _tr(str(exc)))
            return {'CANCELLED'}
        self.report({'INFO'}, _tr("Image applied to %d face(s)") % count)
        return {'FINISHED'}


def _menu(self, context):
    if _extension_active():
        return
    self.layout.separator()
    self.layout.operator(MESH_OT_meldor_apply_face_image.bl_idname, icon='IMAGE_DATA')


def register():
    bpy.app.translations.register(__name__, {'ja_JP': {(ctx, text): ja for text, ja in _JA.items()
                                                     for ctx in ('*', 'Operator')}})
    bpy.utils.register_class(MESH_OT_meldor_apply_face_image)
    bpy.types.VIEW3D_MT_edit_mesh_faces.append(_menu)
    for callbacks, func in _handlers:
        callbacks.append(func)


def unregister():
    for callbacks, func in _handlers:
        callbacks.remove(func)
    _clear_steps()
    bpy.types.VIEW3D_MT_edit_mesh_faces.remove(_menu)
    bpy.utils.unregister_class(MESH_OT_meldor_apply_face_image)
    bpy.app.translations.unregister(__name__)
