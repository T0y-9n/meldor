# SPDX-License-Identifier: GPL-3.0-or-later
"""Expose UV review in the 3D View sidebar and Object-mode menu search.

Register the classes after the assembly menu when installing in startup scripts.
If menus are composed separately, use draw_menu once after registering them.
"""

import os
from pathlib import Path, PureWindowsPath

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty

from meldor import uv_review


_CONTEXT = "Meldor UV Review"
_TITLE = ("Meldor UV Review", "Meldor UV検品")
_PANEL = ("UV Review", "UV検品")
_DESCRIPTION = (
    "Save UV layout and grid images, with an optional normal-map preview",
    "UV配置図と格子画像を保存し、指定した法線画像の適用結果も確認します",
)
_SELECT = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選択してください。")
_ERRORS = (ValueError, RuntimeError, OSError, TypeError, KeyError, ReferenceError)
_JA = {}
_menu_owner = None


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _field(en, ja, description, hint):
    _JA[en] = ja
    _JA[description] = hint
    return dict(name=en, description=description, translation_context=_CONTEXT)


_DIRECTIONS = (
    ("angled", "Angled", "斜め"),
    ("front", "Front", "正面"),
    ("back", "Back", "背面"),
    ("left", "Left", "左側面"),
    ("right", "Right", "右側面"),
    ("top", "Top", "上面"),
    ("bottom", "Bottom", "下面"),
)
_JA.update({en: ja for _key, en, ja in _DIRECTIONS})
_ERROR_JA = {
    "a render job is already running": "別のレンダーが実行中です。",
    "obj must be a mesh object": "メッシュオブジェクトを選択してください。",
    "review UVs in Object Mode": "オブジェクトモードでUVを検品してください。",
    "obj must belong to the current view layer": "現在のビューレイヤーにあるメッシュを選択してください。",
    "the evaluated mesh has no requested UV layer": "評価済みメッシュに指定のUVマップがありません。",
    "the evaluated mesh has no faces": "評価済みメッシュに面がありません。",
    "realize object instances before reviewing UVs": "検品前にオブジェクトのインスタンスを実体化してください。",
    "realize modifier instances before reviewing UVs": "検品前にモディファイアーのインスタンスを実体化してください。",
    "normal_image must contain one loaded RGB or RGBA image": "読み込み済みのRGBまたはRGBA画像を選んでください。",
    "use a Non-Color image or pass its PNG path": "色空間がNon-Colorの画像を選んでください。",
    "normal image exceeds the size limit": "法線画像のサイズが上限を超えています。",
    "normal image review requires UVs within the 0 to 1 tile": "法線の検品には0〜1に収まるUVが必要です。",
    "empty mesh or too many UV corners": "メッシュが空か、UVの角数が上限を超えています。",
    "UV coordinates must be finite and within magnitude 1000000": "UV座標が有限でないか、許容範囲を超えています。",
    "UV layout exceeds the drawing work limit": "UV配置図の描画量が上限を超えています。",
    "UV layout was not saved": "UV配置図を保存できませんでした。",
    "resolution exceeds the pixel or aspect-ratio limit": "総画素数か縦横比が上限を超えています。",
    "render failed to write an image": "レンダー画像を保存できませんでした。",
}


def _selected_mesh(context):
    obj = context.active_object
    if (context.mode == 'OBJECT' and context.scene is not None
            and obj is not None and obj.type == 'MESH'
            and obj.select_get(view_layer=context.view_layer)):
        return obj
    return None


def _destination(directory, folder_name):
    if not directory.strip():
        raise ValueError(_text("Choose an existing parent folder.", "既存の親フォルダーを選んでください。"))
    parent = Path(bpy.path.abspath(directory))
    if not parent.is_absolute() or not parent.is_dir():
        raise ValueError(_text("The output parent folder must exist.", "保存先の親フォルダーが見つかりません。"))
    name = folder_name.strip()
    if (not name or name.endswith(".") or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or PureWindowsPath(name).is_reserved()):
        raise ValueError(_text("Enter a valid name for the new folder.", "新規フォルダーに使える名前を入力してください。"))
    output = parent / name
    if os.path.lexists(output):
        raise FileExistsError(output)
    return output


def _image(name):
    if not name:
        return None
    image = bpy.data.images.get(name)
    if image is None:
        raise ValueError(_text("The selected normal image is no longer available.",
                               "指定した法線画像が見つかりません。選び直してください。"))
    return image


class OBJECT_OT_meldor_uv_review(bpy.types.Operator):
    bl_idname = "object.meldor_uv_review"
    bl_label = _TITLE[0]
    bl_description = _DESCRIPTION[0]
    bl_translation_context = "Operator"

    uv_map: StringProperty(
        **_field("UV Map", "UVマップ", "Leave empty to use the active UV map",
                 "空欄の場合はアクティブなUVマップを使います"),
    )
    normal_image: StringProperty(
        **_field("Normal Image", "法線画像", "Choose a loaded Non-Color image, or leave empty",
                 "読み込み済みのNon-Color画像を選びます。法線を確認しない場合は空欄にします"),
    )
    normal_strength: FloatProperty(
        **_field("Normal Strength", "法線の強さ", "Strength of the normal map in the preview",
                 "確認画像に適用する法線の強さです"),
        default=1.0, min=0.0, max=10.0,
    )
    view: EnumProperty(
        **_field("View Direction", "撮影方向", "Choose the camera direction for both mesh previews",
                 "格子と法線の確認画像を同じ方向から撮影します"),
        items=tuple((key, en, "") for key, en, _ja in _DIRECTIONS), default="angled",
    )
    width: IntProperty(
        **_field("Width (px)", "幅 (px)", "Width of the mesh preview images",
                 "メッシュを写す確認画像の幅です"),
        default=960, min=16, max=4096,
    )
    height: IntProperty(
        **_field("Height (px)", "高さ (px)", "Height of the mesh preview images",
                 "メッシュを写す確認画像の高さです"),
        default=960, min=16, max=4096,
    )
    layout_size: IntProperty(
        **_field("UV Layout Size (px)", "UV配置図の一辺 (px)", "Side length of the square UV layout",
                 "正方形のUV配置図の一辺です"),
        default=1024, min=64, max=2048,
    )
    directory: StringProperty(
        **_field("Parent Folder", "保存先の親フォルダー", "Existing folder for the new review folder",
                 "検品画像用のフォルダーを作る場所です"),
        subtype='DIR_PATH',
    )
    folder_name: StringProperty(
        **_field("New Folder Name", "新規フォルダー名", "Use a name that does not already exist",
                 "まだ使われていない名前を指定してください"),
        default="uv-review", maxlen=255,
    )

    @classmethod
    def poll(cls, context):
        if _selected_mesh(context) is not None:
            return True
        cls.poll_message_set(_text(*_SELECT))
        return False

    def invoke(self, context, _event):
        source = _selected_mesh(context)
        if source is None:
            self.report({'ERROR'}, _text(*_SELECT))
            return {'CANCELLED'}
        self._source = source
        if not self.directory and bpy.data.filepath and not self.properties.is_property_set("directory"):
            self.directory = str(Path(bpy.data.filepath).parent)
        return context.window_manager.invoke_props_dialog(
            self, width=450, title=_text(*_TITLE),
            confirm_text=_text("Save Review Images", "検品画像を保存"), translate=False,
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        source = _selected_mesh(context)
        if source is not None:
            layout.prop_search(self, "uv_map", source.data, "uv_layers")
        layout.prop_search(self, "normal_image", bpy.data, "images")
        if self.normal_image:
            layout.prop(self, "normal_strength")
        layout.prop(self, "view")
        row = layout.row(align=True)
        row.prop(self, "width")
        row.prop(self, "height")
        layout.prop(self, "layout_size")
        layout.separator()
        layout.prop(self, "directory")
        layout.prop(self, "folder_name")

    def execute(self, context):
        try:
            source = _selected_mesh(context)
            if source is None:
                raise ValueError(_text(*_SELECT))
            if getattr(self, "_source", source) != source:
                raise ValueError(_text("The selected mesh changed. Reopen UV Review.",
                                       "選択中のメッシュが変わりました。UV検品を開き直してください。"))
            output = _destination(self.directory, self.folder_name)
            result = uv_review(
                source, output, context=context, uv_map=self.uv_map or None,
                normal_image=_image(self.normal_image), normal_strength=self.normal_strength,
                view=(1, -2, 1) if self.view == "angled" else self.view,
                resolution=(self.width, self.height), layout_size=self.layout_size,
            )
        except FileExistsError:
            self.report({'ERROR'}, _text("That output already exists. Choose a new folder name.",
                                         "同じ名前の保存先がすでにあります。新しいフォルダー名を指定してください。"))
            return {'CANCELLED'}
        except _ERRORS as exc:
            reason = str(exc) or type(exc).__name__
            reason = _text(reason, _ERROR_JA.get(reason, reason))
            self.report({'ERROR'}, _text("UV review failed: {reason}", "UV検品を実行できませんでした（{reason}）。")
                        .format(reason=reason))
            return {'CANCELLED'}

        count = 3 if result.get("normal_preview") is not None else 2
        outside = result.get("outside_unit_corners", 0)
        if outside:
            self.report({'WARNING'}, _text(
                "Saved {count} images. UV corners outside the 0–1 tile: {outside}.",
                "検品画像を{count}枚保存しました。0〜1のタイル外にUVの角が{outside}個あります。",
            ).format(count=count, outside=outside))
        else:
            self.report({'INFO'}, _text("Saved {count} UV review images.",
                                        "UV検品画像を{count}枚保存しました。").format(count=count))
        return {'FINISHED'}


def _button(layout):
    layout.operator_context = 'INVOKE_REGION_WIN'
    layout.operator(OBJECT_OT_meldor_uv_review.bl_idname, text=_text(*_TITLE),
                    translate=False, icon='IMAGE_DATA')


def draw_menu(menu, context):
    """Add the command to a 3D View menu, making it visible to F3 search."""
    if _selected_mesh(context) is not None:
        _button(menu.layout)


class VIEW3D_PT_meldor_uv(bpy.types.Panel):
    bl_label = _PANEL[0]
    bl_translation_context = _CONTEXT
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Meldor"

    def draw(self, context):
        if _selected_mesh(context) is None:
            self.layout.label(text=_text(*_SELECT), translate=False, icon='INFO')
        else:
            _button(self.layout)

    @classmethod
    def register(cls):
        global _menu_owner
        bpy.app.translations.register(__name__, {"ja_JP": {
            (_CONTEXT, _PANEL[0]): _PANEL[1],
            ("Operator", _TITLE[0]): _TITLE[1],
            ("Operator", _DESCRIPTION[0]): _DESCRIPTION[1],
            ("*", _DESCRIPTION[0]): _DESCRIPTION[1],
            **{(_CONTEXT, en): ja for en, ja in _JA.items()},
        }})
        # The assembly menu is already part of the Object-mode header.
        menu = getattr(bpy.types, "VIEW3D_MT_meldor_assembly", None)
        if menu is None:
            menu = getattr(bpy.types, "VIEW3D_MT_object", None)
        if menu is not None:
            menu.append(draw_menu)
            _menu_owner = menu

    @classmethod
    def unregister(cls):
        global _menu_owner
        if _menu_owner is not None:
            _menu_owner.remove(draw_menu)
            _menu_owner = None
        bpy.app.translations.unregister(__name__)


classes = (OBJECT_OT_meldor_uv_review, VIEW3D_PT_meldor_uv)
