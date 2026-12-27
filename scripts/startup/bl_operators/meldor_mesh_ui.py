# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared 3D View controls for available mesh operations."""

from errno import ENOSPC
import re

import bpy

import meldor as md

_MODES = {'OBJECT', 'EDIT_MESH'}
_ERRORS = (ValueError, RuntimeError, TypeError, ReferenceError, AttributeError,
           ArithmeticError, KeyError, IndexError, OSError)


_MESH_ERRORS = {
    "Reduce supports at most two UV maps": "減面で扱えるUVマップは2枚までです。",
    "UV maps give different reductions": "UVの境界が異なります。画像を貼る前に減面してください。",
    "Choose a mesh in Object or Edit Mode": "オブジェクトモードか編集モードでメッシュを選択してください。",
    "Choose an object in the current local scene": "現在のローカルシーンにあるオブジェクトを選択してください。",
    "Use a surface mesh without wire edges": "面に属さない辺を取り除いてから実行してください。",
    "Remove isolated vertices before changing the topology": "トポロジーを変える前に孤立頂点を取り除いてください。",
    "Use one UV map per mesh for this operation": "この操作ではメッシュごとにUVマップを1つだけ使ってください。",
    "Remove empty material slots": "空のマテリアルスロットを取り除いてください。",
    "Use an unrigged mesh without shape keys, groups or color attributes":
        "リグ、シェイプキー、頂点グループ、カラー属性のないメッシュを使ってください。",
    "Remove custom normals on a copy before changing topology":
        "コピーからカスタム法線を取り除いてから、トポロジーを変えてください。",
    "The mesh would need corrections after conversion": "変換後のメッシュに修正が必要なため、処理を中止しました。",
    "Corner order changed during conversion": "変換時に面の角の順序が変わりました。",
    "A material slot is missing": "必要なマテリアルスロットがありません。",
    "This operation cannot preserve crease weights": "この操作ではクリースの重みを保持できません。",
    "Choose a material slot on the source mesh": "元のメッシュのマテリアルスロットを選択してください。",
    "Select the elements to protect in Edit Mode": "編集モードで保護する要素を選択してください。",
    "Specify either vertex weights or one source vertex group":
        "頂点の重みか元の頂点グループ1つのどちらかを指定してください。",
}


def text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _localized_error(exc, fallback, messages=None):
    """Keep user-facing Japanese reasons independent of system error wording."""
    detail = str(exc)
    if not bpy.app.translations.locale.startswith("ja"):
        return detail or fallback[0]
    if messages is not None and detail in messages:
        return messages[detail]
    if isinstance(exc, FileExistsError):
        return "指定先にはすでにファイルかフォルダーがあります。別の名前を指定してください。"
    if isinstance(exc, FileNotFoundError):
        return "指定したファイルかフォルダーが見つかりません。パスを確認してください。"
    if isinstance(exc, PermissionError):
        return "ファイルを操作する権限がありません。アクセス権を確認してください。"
    if isinstance(exc, OSError):
        if exc.errno == ENOSPC:
            return "保存先の空き容量が不足しています。"
        return "ファイルを操作できませんでした。パスとアクセス権を確認してください。"
    if isinstance(exc, ReferenceError):
        return "対象が見つかりません。選択し直してください。"
    # Some operators and the editing API have already localized the reason.
    if re.match(r"^[\s「『（【]*(?:(?:[A-Z][A-Z0-9]*|\.[a-z]+|\d[\d.,]*|[%/])\s*)*[ぁ-ヿ一-龯]", detail):
        return detail
    return fallback[1]


def available(name):
    return md.available and md._has_operation(name)


def mesh_object(context):
    if context.mode not in _MODES or context.scene is None or context.scene.library:
        return None
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None
    if context.mode == 'EDIT_MESH':
        return obj if context.edit_object == obj else None
    return obj if obj.select_get(view_layer=context.view_layer) else None


def _select_result(context, result):
    layer = context.view_layer
    if layer.objects.get(result.name) != result:
        raise ValueError(text("The result is outside the active view layer.",
                              "結果のメッシュは現在のビューレイヤーに表示されていません。"))
    previous = tuple(context.selected_objects)
    result.select_set(True, view_layer=layer)
    if not result.select_get(view_layer=layer):
        raise ValueError(text("The result cannot be selected in the current view.",
                              "結果のメッシュは現在のビューで選択できません。"))
    layer.objects.active = result
    for obj in previous:
        if obj != result:
            obj.select_set(False, view_layer=layer)


def enum_items(entries):
    return tuple((key, en, "") for key, en, _ja in entries)


def draw_fields(layout, operator, fields):
    for name, en, ja in fields:
        layout.prop(operator, name, text=text(en, ja), translate=False)


class MeshAction:
    """The wrapper owns geometry and edit selections. The operator owns UI state."""

    @classmethod
    def register(cls):
        strings = {("*", en): ja for entries in cls.choices for _key, en, ja in entries}
        strings[("Operator", cls.bl_label)] = cls.caption[1]
        bpy.app.translations.register(cls.__module__, {"ja_JP": strings})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(cls.__module__)

    @classmethod
    def description(cls, _context, _properties):
        return text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not available(cls.function):
            cls.poll_message_set(text("This mesh tool is unavailable in this build.",
                                      "このビルドではこのメッシュ操作を利用できません。"))
            return False
        if mesh_object(context) is None:
            cls.poll_message_set(text("Select a mesh in Object Mode or Mesh Edit Mode.",
                                      "オブジェクトモードかメッシュの編集モードで、メッシュを選択してください。"))
            return False
        return True

    def invoke(self, context, _event):
        self._source = mesh_object(context)
        self._source_mode = context.mode
        return context.window_manager.invoke_props_dialog(
            self, width=420, title=text(*self.caption),
            confirm_text=text("Create Mesh", "メッシュを作成"), translate=False,
        )

    def check(self, _context):
        return True

    def execute(self, context):
        try:
            if not available(self.function):
                raise ValueError(text("This mesh tool is unavailable in this build.",
                                      "このビルドではこのメッシュ操作を利用できません。"))
            source = mesh_object(context)
            if source is None:
                raise ValueError(text("Select a mesh to process.", "処理するメッシュを選択してください。"))
            mode = context.mode
            if getattr(self, "_source", source) != source or getattr(self, "_source_mode", mode) != mode:
                raise ValueError(text("The source mesh or mode changed. Reopen the tool.",
                                      "元のメッシュかモードが変わりました。操作を開き直してください。"))
            result = getattr(md, self.function)(source, context=context, beside=True, **self._shape_options())
            if result is None or result == source or result.type != 'MESH':
                raise RuntimeError(text("The operation did not return a new mesh object.",
                                        "新しいメッシュオブジェクトが返されませんでした。"))
        except _ERRORS as exc:
            self.report({'ERROR'}, _localized_error(exc, (
                "Mesh operation failed.", "メッシュを処理できませんでした。形状と設定を確認してください。",
            ), _MESH_ERRORS))
            return {'CANCELLED'}

        stats = md.mesh_report(result)
        report = stats["report"]
        before, after = stats["triangles_before"], stats["triangles"]
        message = text(f"Triangles {before} → {after}", f"三角形 {before} → {after}")
        warning = report.get("status") == "partial"
        if report.get("clamp", 1) < 1:
            factor = report["clamp"]
            message += text(f" · width {factor:.1%}", f" ・幅を {factor:.1%} に調整")
            warning = True
        if warning and "stop" in report:
            descriptions = {
                "face_goal_unmet": ("Face target not reached", "目標の面数に未到達"),
                "blocked": ("No safe edge remains", "安全に減らせる辺なし"),
                "no_grid": ("No regular grid remains", "規則的な格子なし"),
                "safety": ("Stopped to protect the surface", "表面の保護のため停止"),
            }
            reason = report["stop"]
            if (reason == "face_goal_unmet" and report.get("max_faces") is not None
                    and report.get("faces_after") is not None):
                goal, actual = report["max_faces"], report["faces_after"]
                # Keep the missed target visible even when the status bar clips the end.
                details = message
                message = text(f"{actual:,} faces (target {goal:,})",
                               f"結果 {actual:,} 面（目標 {goal:,} 面）")
                stop = report.get("engine_stop")
                if stop in {"blocked", "no_grid"}:
                    message += text(" · ", " ・") + text(*descriptions[stop])
                message += text(" · ", " ・") + details
            else:
                message += " · " + text(*descriptions.get(reason, (reason, reason)))
        if isinstance(report.get("skipped"), list) and report["skipped"]:
            count = len(report["skipped"])
            message += text(f" · skipped {count}", f" ・未処理 {count} 箇所")
        self.report({'WARNING'} if warning else {'INFO'}, message)
        if mode == 'OBJECT':
            try:
                if context.mode != 'OBJECT':
                    raise ValueError(text("The mode changed while creating the result.",
                                          "結果を作成している間にモードが変わりました。"))
                _select_result(context, result)
            except _ERRORS as exc:
                self.report({'WARNING'}, _localized_error(exc, (
                    "The new mesh could not be selected.", "作成したメッシュを選択できませんでした。",
                )))
        return {'FINISHED'}


# Titles stay short in a menu. The search names keep the product prefix so
# the copy operation can still be found alongside the built-in command.
_COPY_ACTIONS = {
    "mirror": ("Mirror a Copy", "複製をミラー反転"),
    "array": ("Array on a Copy", "複製を配列"),
    "solidify": ("Solidify a Copy", "複製に厚みを付ける"),
    "wireframe": ("Wireframe a Copy", "複製をワイヤーフレーム化"),
    "skin": ("Skin from Edges", "辺から肉付け"),
    "displace": ("Displace a Copy", "複製に変位を適用"),
    "split_edges": ("Split Edges on a Copy", "複製の辺を分離"),
    "fillet": ("Bevel a Copy", "複製を面取り"),
    "subdivide": ("Subdivide a Copy", "複製を細分割"),
    "reduce": ("Reduce Mesh and Set Up LOD", "減面と距離別モデル"),
    "remesh": ("Remesh a Copy", "複製をリメッシュ"),
    "weighted": ("Weighted Normals on a Copy", "複製に重み付き法線を設定"),
    "basic_edit": ("Edit a Copy", "複製を編集"),
    "cleanup": ("Clean Up a Copy", "複製をクリーンアップ"),
}


def draw_actions(layout, *keys, separate=False):
    """Scope invocation to each item. Never change the host menu's context."""
    for key in keys:
        prefix = "MESH" if key == "basic_edit" else "OBJECT"
        cls = getattr(bpy.types, f"{prefix}_OT_meldor_{key}", None)
        if cls is None:
            continue
        if separate:
            layout.separator()
            separate = False
        row = layout.row()
        row.operator_context = 'INVOKE_REGION_WIN'
        if key in _COPY_ACTIONS:
            label = text(*_COPY_ACTIONS[key])
        else:
            label = bpy.app.translations.pgettext_iface(cls.bl_label, "Operator").removeprefix("Meldor ")
        row.operator(cls.bl_idname, text=label, translate=False)


def draw_object_surface(layout, context):
    if mesh_object(context) is not None:
        draw_actions(layout, "weighted")
        layout.menu(VIEW3D_MT_object_uv.__name__, text="UV", translate=False, icon='GROUP_UVS')
        layout.menu(VIEW3D_MT_object_bake.__name__, text=text("Bake", "ベイク"), translate=False, icon='RENDER_STILL')


class VIEW3D_MT_object_uv(bpy.types.Menu):
    bl_label = "UV"

    def draw(self, _context):
        draw_actions(self.layout, "uv_unwrap", "uv_review")


class VIEW3D_MT_object_bake(bpy.types.Menu):
    bl_label = "Bake"

    def draw(self, _context):
        draw_actions(self.layout, "bake_material", "bake_texture", "normals")


classes = (VIEW3D_MT_object_uv, VIEW3D_MT_object_bake)
