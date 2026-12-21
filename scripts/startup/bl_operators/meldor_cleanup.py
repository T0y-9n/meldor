# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect the active mesh or create a separate cleaned mesh."""

from math import pi, radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

import meldor as m

from .meldor_mesh_ui import MeshAction, _select_result, available, draw_fields, enum_items, mesh_object, text


_CONTEXT = "Meldor Mesh Cleanup"
_OPERATIONS = (
    ("merge_by_distance", "Merge by Distance", "距離でマージ"),
    ("delete_loose", "Delete Unused Vertices", "未使用の頂点を削除"),
    ("dissolve_degenerate", "Dissolve Degenerate Geometry", "退化形状を溶解"),
    ("fill_holes", "Fill Holes", "穴を埋める"),
    ("recalc_normals", "Recalculate Face Orientation", "面の向きを再計算"),
    ("split_nonplanar", "Split Non-planar Faces", "非平面を分割"),
    ("split_concave", "Split Concave Faces", "凹面を分割"),
)
_OPTIONS = {
    "check": ("tol",),
    "merge_by_distance": ("dist", "centroid"),
    "delete_loose": (),
    "dissolve_degenerate": ("dist",),
    "fill_holes": ("sides", "fill_material"),
    "recalc_normals": ("inside",),
    "split_nonplanar": ("limit",),
    "split_concave": (),
}
_FIELDS = {
    "operation": ("Operation", "操作", "Choose a cleanup operation for the new mesh",
                  "新しいメッシュに適用する掃除操作を選びます。"),
    "tol": ("Check Tolerance", "検査の許容差", "Length tolerance in source-local coordinates",
            "元のメッシュのローカル座標で指定する長さの許容差です。"),
    "dist": ("Distance", "距離", "Length threshold in source-local coordinates",
             "元のメッシュのローカル座標で指定する長さのしきい値です。"),
    "centroid": ("Move to Centroid", "重心に移す", "Move merged vertices to the centroid. Otherwise keep the retained vertex position",
                 "結合した頂点を重心に移します。無効なら採用された頂点の位置を保持します。"),
    "sides": ("Maximum Hole Sides", "穴の最大辺数", "Only fill boundary loops up to this size. Zero considers all loops",
              "この辺数までの境界ループを埋めます。0ではすべてのループを候補にします。"),
    "fill_material": ("New Face Material Slot", "穴埋め面の材質枠",
                      "Material slot index starting at zero. With no material slots, use zero",
                      "0から始まる材質枠の番号です。材質枠がない場合は0を使います。"),
    "inside": ("Point Inward", "内向きに揃える", "Orient face normals inward", "面の法線を内向きに揃えます。"),
    "limit": ("Bend Angle", "曲がり角度", "Split faces above this bend angle", "この角度を超えて曲がった面を分割します。"),
}
_CHANGES = (
    ("merged", "Merged vertices", "結合頂点"), ("removed_vertices", "Removed vertices", "削除頂点"),
    ("removed_faces", "Removed faces", "削除面"), ("added_faces", "Added faces", "追加面"),
    ("flipped_faces", "Reversed faces", "反転面"), ("split_faces", "Split faces", "分割面"),
    ("inserted_corners", "Inserted corners", "挿入した角"),
)
_COUNTS = (("vertices", "Vertices", "頂点"), ("faces", "Faces", "面"), ("parts", "Connected parts", "部品"))
_ISSUES = (
    ("repeated_faces", "Repeated faces", "重複面"), ("zero_area_faces", "Zero-area faces", "面積ゼロの面"),
    ("short_edges", "Short edges", "短い辺"), ("loose_vertices", "Unused vertices", "未使用頂点"),
    ("holes", "Boundary loops", "境界ループ"), ("boundary_edges", "Boundary edges", "境界辺"),
    ("nonmanifold_edges", "Non-manifold edges", "非多様体辺"), ("flipped_edges", "Orientation conflicts", "向きが不一致の辺"),
)
_UV_NOTE = ("New hole faces use zero UVs. Unwrap or adjust their UVs before use.",
            "穴埋め面のUVはすべてゼロです。使う前にUVを展開または調整してください。")
_LARGE_FACE_NOTE = ("Faces with 65 or more corners are outside this split check.",
                    "65角以上の面は、この分割の対象外です。")
_FAILED = ("Mesh cleanup failed. Check the mesh and settings.", "メッシュを処理できませんでした。形状と設定を確認してください。")


def _field(key, prop, **options):
    en, _ja, hint, _hint_ja = _FIELDS[key]
    return prop(name=en, description=hint, translation_context=_CONTEXT, **options)


def _measurement(rows, values, *, nonzero=False):
    return [f"{text(en, ja)} {values[key]:,}" for key, en, ja in rows if not nonzero or values[key]]


def _result_details(operation, obj, result):
    check, changes = result["check"], result["changes"]
    issues = _measurement(_ISSUES, check, nonzero=True)
    state = (text("Closed by topology check", "接続の検査では閉鎖") if check["closed"]
             else text("Open or empty by topology check", "接続の検査では開放または空"))
    notes = []
    change_rows = []
    if obj is None:
        heading = text("Mesh inspection complete", "メッシュの点検が完了しました")
    else:
        heading = text("Created {name}", "「{name}」を作成しました").format(name=obj.name)
        change_rows = _measurement(_CHANGES, changes, nonzero=True) or [text("No changes", "変更なし")]
        if operation == "fill_holes" and changes["added_faces"]:
            notes.append(text(*_UV_NOTE))
        if operation == "split_nonplanar":
            notes.append(text(*_LARGE_FACE_NOTE))
    scope = text("Self-intersections were not checked.", "自己交差は検査対象外です。")
    all_checks = [state, *_measurement(_COUNTS, check), *_measurement(_ISSUES, check), scope]
    summary = " · ".join([heading, *change_rows, state, *issues, *notes])
    return summary, bool(issues or not check["closed"] or notes), change_rows, all_checks, notes


class _CleanupAction(MeshAction):
    function = "cleanup_object"

    @classmethod
    def register(cls):
        strings = {("Operator", cls.bl_label): cls.caption[1]}
        for key in cls.__annotations__:
            en, ja, hint, hint_ja = _FIELDS[key]
            strings[_CONTEXT, en] = ja
            strings[_CONTEXT, hint] = hint_ja
        for entries in cls.choices:
            for _key, en, ja in entries:
                strings["*", en] = strings[_CONTEXT, en] = ja
        bpy.app.translations.register(f"{cls.__module__}.{cls.__name__}", {"ja_JP": strings})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(f"{cls.__module__}.{cls.__name__}")

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            cls.poll_message_set(text("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選んでください。"))
            return False
        return super().poll(context)

    def invoke(self, context, _event):
        self._source = mesh_object(context)
        self._show_result = True
        confirm = text("Inspect", "点検") if self.operation == "check" else text("Create Copy", "コピーを作成")
        return context.window_manager.invoke_props_dialog(
            self, width=450, title=text(*self.caption), confirm_text=confirm, translate=False,
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        keys = _OPTIONS[self.operation]
        if self.operation != "check":
            keys = ("operation", *keys)
        draw_fields(layout, self, ((key, *_FIELDS[key][:2]) for key in keys))
        if self.operation == "fill_holes":
            obj = mesh_object(context)
            if obj is not None:
                slots = obj.material_slots
                if self.fill_material < len(slots):
                    material = slots[self.fill_material].material
                    label = text("Material {name}", "材質 {name}").format(
                        name=material.name if material is not None else text("Empty slot", "空の材質枠"))
                else:
                    label = text("Available slots 0–{end}", "指定できる材質枠 0〜{end}").format(end=max(0, len(slots) - 1))
                layout.label(text=label, translate=False)
            layout.label(text=text(*_UV_NOTE), icon='INFO', translate=False)
        elif self.operation == "split_nonplanar":
            layout.label(text=text(*_LARGE_FACE_NOTE), icon='INFO', translate=False)
        elif self.operation == "recalc_normals":
            layout.label(text=text("For open meshes, outward orientation is estimated.",
                                   "開いたメッシュでは外向きは推定です。"), icon='INFO', translate=False)

    def execute(self, context):
        if not available(self.function):
            self.report({'ERROR'}, text("Mesh cleanup is unavailable in this build.", "このビルドではメッシュの掃除を利用できません。"))
            return {'CANCELLED'}
        source = mesh_object(context) if context.mode == 'OBJECT' else None
        if source is None or getattr(self, "_source", source) != source:
            self.report({'ERROR'}, text("Select the source mesh in Object Mode and reopen the tool.",
                                        "オブジェクトモードで元のメッシュを選んで開き直してください。"))
            return {'CANCELLED'}
        operation = self.operation
        if operation == "fill_holes" and not 0 <= self.fill_material < max(1, len(source.material_slots)):
            self.report({'ERROR'}, text("Choose an existing material slot, or zero if there are no slots.",
                                        "既存の材質枠を指定してください。材質枠がない場合は0を指定します。"))
            return {'CANCELLED'}
        try:
            options = {key: getattr(self, key) for key in _OPTIONS[operation]}
            obj, result = m.cleanup_object(source, operation=operation, **options)
            if result["status"] != "done":
                raise RuntimeError
            if operation == "check":
                if obj is not None:
                    raise RuntimeError
            elif obj is None or obj == source or obj.type != 'MESH' or obj.data == source.data:
                raise RuntimeError
            summary, warning, changes, checks, notes = _result_details(operation, obj, result)
        except (ValueError, RuntimeError, TypeError, KeyError, AttributeError, ReferenceError) as exc:
            fallback = str(exc) if isinstance(exc, ValueError) else ""
            reason = text(getattr(exc, "reason_en", ""), getattr(exc, "reason_ja", ""))
            self.report({'ERROR'}, reason or fallback or text(*_FAILED))
            return {'CANCELLED'}

        if obj is not None:
            try:
                _select_result(context, obj)
            except (ValueError, RuntimeError, ReferenceError):
                self.report({'WARNING'}, text("The copy was created but could not be selected.",
                                              "コピーは作成されましたが、選択できませんでした。"))
        self.report({'WARNING'} if warning else {'INFO'}, summary)
        if not bpy.app.background and getattr(self, "_show_result", False) and context.window is not None:
            def draw(popup, _context):
                layout = popup.layout
                if changes:
                    layout.label(text=text("Changes", "変更"), translate=False)
                    for line in changes:
                        layout.label(text=line, translate=False)
                    layout.separator()
                layout.label(text=text("Mesh Inspection", "メッシュの点検"), translate=False)
                for line in checks:
                    layout.label(text=line, translate=False)
                for line in notes:
                    layout.label(text=line, icon='INFO', translate=False)

            context.window_manager.popup_menu(draw, title=text(*self.caption))
        return {'FINISHED'}


class OBJECT_OT_meldor_inspect_mesh(_CleanupAction, bpy.types.Operator):
    bl_idname = "object.meldor_inspect_mesh"
    caption = ("Meldor Inspect Mesh", "Meldor メッシュを点検")
    bl_label = caption[0]
    hint = ("Inspect the active mesh without changing the scene.", "シーンを変更せずに選択中のメッシュを点検します。")
    choices = ()
    operation = "check"

    tol: _field("tol", FloatProperty, default=0.0001, min=0.0, max=1_000_000.0, precision=6, subtype='DISTANCE')


class OBJECT_OT_meldor_cleanup(_CleanupAction, bpy.types.Operator):
    bl_idname = "object.meldor_cleanup"
    caption = ("Meldor Clean Up Mesh", "Meldor メッシュを掃除")
    bl_label = caption[0]
    hint = ("Clean up the active mesh and create a separate copy.", "選択中のメッシュを掃除し、別のコピーを作成します。")
    bl_options = {'REGISTER', 'UNDO'}
    choices = (_OPERATIONS,)

    operation: _field("operation", EnumProperty, items=enum_items(_OPERATIONS), default='merge_by_distance')
    dist: _field("dist", FloatProperty, default=0.0001, min=0.0, max=1_000_000.0, precision=6, subtype='DISTANCE')
    centroid: _field("centroid", BoolProperty, default=True)
    sides: _field("sides", IntProperty, default=0, min=0, max=256)
    fill_material: _field("fill_material", IntProperty, default=0, min=0)
    inside: _field("inside", BoolProperty, default=False)
    limit: _field("limit", FloatProperty, default=radians(5), min=0.0, max=pi, subtype='ANGLE')


classes = (OBJECT_OT_meldor_inspect_mesh, OBJECT_OT_meldor_cleanup)
# Append to meldor_mesh_ui._OPERATORS from the composition module.
_OPERATORS = tuple((cls.__name__, cls.function) for cls in classes)
