# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture review images from the 3D View menu or sidebar."""

import os
from pathlib import Path, PureWindowsPath

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

from meldor import parts
from meldor import shots

from .meldor_mesh_ui import _localized_error


_TRANSLATION = "Meldor Shots"
_TITLE = "Capture Review Views"
_TITLE_JA = "確認用の画像を撮影"
_DESCRIPTION = "Save transparent PNG images from a temporary camera and lighting setup"
_DESCRIPTION_JA = "一時的なカメラと照明を使い、背景が透過したPNG画像を保存します"
_SELECT = ("Select a mesh part in Object Mode.", "オブジェクトモードでメッシュ部品を選択してください。")
_ERRORS = (ValueError, RuntimeError, OSError, KeyError, TypeError, ReferenceError)
_JA = {}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _field(en, ja, help_en, help_ja):
    _JA[en] = ja
    _JA[help_en] = help_ja
    return dict(name=en, description=help_en, translation_context=_TRANSLATION)


def _items(*records):
    result = []
    for key, en, ja, help_en, help_ja in records:
        _JA[en] = ja
        _JA[help_en] = help_ja
        result.append((key, en, help_en))
    return tuple(result)


_BATCHES = _items(
    ("SIX", "Six Views", "6方向", "Capture front, back, left, right, top and bottom",
     "前後・左右・上下から撮影します"),
    ("SINGLE", "Single View", "1方向", "Capture one chosen direction", "指定した1方向から撮影します"),
)
_DIRECTIONS = _items(
    ("front", "Front", "正面", "Look from negative Y", "Y軸の負方向から見ます"),
    ("back", "Back", "背面", "Look from positive Y", "Y軸の正方向から見ます"),
    ("left", "Left", "左側面", "Look from negative X", "X軸の負方向から見ます"),
    ("right", "Right", "右側面", "Look from positive X", "X軸の正方向から見ます"),
    ("top", "Top", "上面", "Look from positive Z", "Z軸の正方向から見ます"),
    ("bottom", "Bottom", "下面", "Look from negative Z", "Z軸の負方向から見ます"),
    ("XYZ", "Custom XYZ", "XYZ指定", "Use a custom direction from the subject toward the camera",
     "注視点からカメラへ向かう方向をXYZで指定します"),
)
_TARGETS = _items(
    ("ASSEMBLY", "Whole Subject", "全体", "Frame all visible meshes in the shooting collection",
     "撮影対象のコレクション内にある表示中のメッシュ全体を収めます"),
    ("PART", "Part", "部位", "Frame one part of the subject", "選んだ部位を画面に収めます"),
    ("POINT", "World Point", "ワールド座標", "Aim at a world position with a specified frame width",
     "ワールド座標の注視点と画面の横幅を指定します"),
)
_WARNINGS = {
    "insufficient_opaque_pixels": ("too little opaque area to measure", "明るさを測れる不透明な領域が不足"),
    "clipped_highlights": ("clipped highlights", "白飛び"),
    "crushed_shadows": ("crushed shadows", "黒つぶれ"),
    "check_exposure": ("check exposure", "露出の確認が必要"),
}
_ERROR_JA = {
    "width_m must be finite and at least 0.000001": "撮影範囲の幅は0.000001 m以上の有限の値にしてください。",
    "resolution must have two integer sides from 16 to 4096": "画像の幅と高さは16〜4096ピクセルの整数で指定してください。",
    "too many meshes in the collection": "コレクション内のメッシュが多すぎます。撮影範囲を絞ってください。",
    "shoot from Object Mode in an open scene": "シーンを開き、オブジェクトモードで撮影してください。",
    "invalid evaluated mesh bounds": "評価後のメッシュの外接範囲を取得できません。",
    "an evaluated mesh became empty during capture": "撮影中に評価後のメッシュが空になりました。",
    "the output parent directory must exist": "保存先の親フォルダーが見つかりません。",
    "choose one target": "撮影対象を1つに絞ってください。",
    "invalid target name": "撮影対象の名前を確認してください。",
    "isolate requires a part or feature": "単独で撮影する部品か部位を指定してください。",
    "unknown feature": "指定した部位が見つかりません。",
    "center_m requires finite XYZ and width_m": "注視点のXYZと撮影範囲の幅に有限の値を指定してください。",
    "light_passes must be an integer from 1 to 8": "照明調整の回数は1〜8の整数で指定してください。",
    "view must be a side name or a nonzero XYZ direction": "撮影方向のXYZのうち、少なくとも一つを0以外にしてください。",
    "resolution exceeds the pixel or aspect-ratio limit": "画像の総画素数か縦横比が上限を超えています。",
    "batch resolution exceeds the pixel limit": "撮影全体の総画素数が上限を超えています。",
    "target part is absent or hidden": "指定した部位が見つからないか、非表示になっています。",
    "a render job is already running": "別のレンダーが実行中です。",
    "camera probe contains no visible subject": "試し撮りで被写体が画面内に見つかりませんでした。",
    "select a visible collection containing meshes in the current view layer":
        "現在のビューレイヤーに表示されている、メッシュを含むコレクションが必要です。",
    "the collection has no evaluated mesh faces": "撮影対象に、モディファイアー適用後のメッシュ面がありません。",
    "realize visible collection and object instances before shooting": "撮影前に、表示中のインスタンスを実体化してください。",
    "realize visible modifier instances before shooting": "撮影前に、モディファイアーで生成したインスタンスを実体化してください。",
    "render failed to write an image": "レンダー画像を保存できませんでした。",
}


def _selected_mesh(context):
    obj = context.active_object
    if context.mode == 'OBJECT' and obj is not None and obj.type == 'MESH':
        if obj.select_get(view_layer=context.view_layer):
            return obj
    return None


def _selected_group(context):
    """Resolve the shooting collection from the active selected object."""
    obj = _selected_mesh(context)
    if obj is None:
        raise ValueError(_text(*_SELECT))
    if obj.get(parts.ID):
        return parts.assembly(obj)
    active = context.collection
    if active is not None and active in obj.users_collection:
        return active
    root = context.scene.collection
    local = [c for c in obj.users_collection if c == root or c in root.children_recursive]
    if len(local) != 1:
        raise ValueError(_text("Make the mesh's collection active before capture.",
                               "撮影するメッシュが属するコレクションを選んでください。"))
    return local[0]


def _part_key(group, name):
    if not name.strip():
        raise ValueError(_text("Choose a part to frame.", "画面に収める部位を選択してください。"))
    obj = group.all_objects.get(name)
    if obj is not None and parts.KEY in group:
        key = obj.get(parts.PART)
        if key and parts.members(group).get(key) == obj:
            return key
    return name


def _request(operator, group):
    size = (operator.resolution_x, operator.resolution_y)
    if operator.batch == 'SIX':
        data = shots.standard_plan(size)
    else:
        side = operator.direction
        view = tuple(operator.direction_xyz) if side == 'XYZ' else side
        data = {"shots": [dict(name="custom" if side == 'XYZ' else side, view=view, resolution=size)]}
    if operator.target == 'PART':
        part = _part_key(group, operator.part_name)
        for shot in data["shots"]:
            shot.update(part=part, isolate=operator.isolate)
    elif operator.target == 'POINT':
        for shot in data["shots"]:
            shot.update(center_m=tuple(operator.center_m), width_m=operator.width_m)
    return data


def _destination(directory, folder):
    if not directory.strip():
        raise ValueError(_text("Choose an existing output parent folder.", "保存先の親フォルダーを選択してください。"))
    parent = Path(bpy.path.abspath(directory))
    if not parent.is_absolute() or not parent.is_dir():
        raise ValueError(_text("The output parent folder must exist.", "保存先の親フォルダーが見つかりません。"))
    name = folder.strip()
    if (not name or name.endswith(".") or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or PureWindowsPath(name).is_reserved()):
        raise ValueError(_text("Enter a valid name for the new folder.", "新規フォルダーに使える名前を入力してください。"))
    path = parent / name
    if os.path.lexists(path):
        raise FileExistsError(path)
    return path


def _error_text(exc):
    reason = str(exc)
    if bpy.app.translations.locale.startswith("ja"):
        if reason in _ERROR_JA:
            return _ERROR_JA[reason]
        label, _, detail = reason.partition(": ")
        if detail in _ERROR_JA:
            return f"{label} — {_ERROR_JA[detail]}"
        if reason.startswith("convert visible ") and reason.endswith(" objects to meshes before shooting"):
            return "表示中の非メッシュオブジェクトをメッシュに変換してから撮影してください。"
    return _localized_error(exc, (type(exc).__name__, "撮影対象、画像設定、保存先を確認してください。"))


class OBJECT_OT_meldor_shots(bpy.types.Operator):
    """Save a batch of semantically named review images."""

    bl_idname = "object.meldor_shots"
    bl_label = _TITLE
    bl_description = _DESCRIPTION

    batch: EnumProperty(
        **_field("Views", "撮影方向", "Choose a six-view set or a single view", "6方向か1方向を選びます"),
        items=_BATCHES, default='SIX',
    )
    direction: EnumProperty(
        **_field("View Direction", "カメラの方位", "Choose where to place the camera", "どの方位から撮影するかを選びます"),
        items=_DIRECTIONS, default='front',
    )
    direction_xyz: FloatVectorProperty(
        **_field("Camera Direction XYZ", "カメラ方向 XYZ", "Vector pointing from the subject toward the camera",
                 "注視点からカメラへ向かうベクトルです"),
        size=3, default=(1.0, -1.0, 1.0), subtype='XYZ', min=-1e12, max=1e12,
    )
    target: EnumProperty(
        **_field("Framing", "構図", "Choose what to frame", "画面に収める対象を選びます"),
        items=_TARGETS, default='ASSEMBLY',
    )
    part_name: StringProperty(
        **_field("Part to Frame", "対象の部位", "Choose a mesh object in the shooting collection",
                 "撮影対象のコレクションからメッシュを選びます"),
        maxlen=512,
    )
    isolate: BoolProperty(
        **_field("Show Only This Part", "この部位だけ写す", "Hide other parts in the output images",
                 "出力画像に他の部位を写しません"),
        default=False,
    )
    center_m: FloatVectorProperty(
        **_field("Focus XYZ (m)", "注視点 XYZ (m)", "World coordinates of the center of the image",
                 "画像の中心に置く点のワールド座標です"),
        size=3, subtype='XYZ', min=-1e12, max=1e12, precision=5,
    )
    width_m: FloatProperty(
        **_field("Frame Width (m)", "画面の横幅 (m)", "Horizontal width of the image in world coordinates",
                 "画像の左右の端に収まる実寸の幅です"),
        default=1.0, min=0.000001, max=1e12, precision=6,
    )
    resolution_x: IntProperty(
        **_field("Width (px)", "横 (px)", "Output image width in pixels", "出力画像の横の画素数です"),
        default=960, min=16, max=4096,
    )
    resolution_y: IntProperty(
        **_field("Height (px)", "縦 (px)", "Output image height in pixels", "出力画像の縦の画素数です"),
        default=960, min=16, max=4096,
    )
    light_passes: IntProperty(
        **_field("Lighting Passes", "照明の試行回数", "Maximum number of lighting previews; one uses the initial lighting",
                 "照明を試し撮りする上限です。1回にすると初期照明で撮影します"),
        default=5, min=1, max=8,
    )
    directory: StringProperty(
        **_field("Parent Folder", "保存先の親フォルダー", "Choose an existing folder in which to create the output folder",
                 "出力フォルダーを作る場所を選びます"),
        subtype='DIR_PATH',
    )
    folder_name: StringProperty(
        **_field("New Folder Name", "新規フォルダー名", "Choose a new name to avoid overwriting any existing output",
                 "既存の出力を上書きしないよう、まだ使われていない名前にします"),
        default="shots", maxlen=255,
    )

    @classmethod
    def poll(cls, context):
        if _selected_mesh(context) is not None:
            return True
        cls.poll_message_set(_text(*_SELECT))
        return False

    def _failed(self, exc):
        if isinstance(exc, FileExistsError):
            message = _text("That output already exists. Choose a new folder name.",
                            "同じ名前の保存先がすでにあります。新しいフォルダー名を指定してください。")
        else:
            message = _text("Capture failed: {reason}", "撮影できませんでした。{reason}").format(
                reason=_error_text(exc),
            )
        self.report({'ERROR'}, message)
        return {'CANCELLED'}

    def invoke(self, context, _event):
        try:
            _selected_group(context)
        except _ERRORS as exc:
            return self._failed(exc)
        if not context.active_object.get(parts.ID) and not self.properties.is_property_set("target"):
            self.target = 'PART'
            if not self.properties.is_property_set("isolate"):
                self.isolate = True
        if not self.properties.is_property_set("part_name"):
            self.part_name = context.active_object.name
        if not self.properties.is_property_set("center_m"):
            self.center_m = tuple(context.scene.cursor.location)
        return context.window_manager.invoke_props_dialog(
            self, width=460, title=_text(_TITLE, _TITLE_JA), confirm_text=_text("Capture", "撮影"),
        )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "batch")
        if self.batch == 'SINGLE':
            layout.prop(self, "direction")
            if self.direction == 'XYZ':
                layout.prop(self, "direction_xyz")
        layout.prop(self, "target")
        if self.target == 'PART':
            try:
                group = _selected_group(context)
            except _ERRORS as exc:
                layout.label(text=_error_text(exc), translate=False, icon='INFO')
            else:
                layout.prop_search(self, "part_name", group, "all_objects")
                layout.prop(self, "isolate")
        elif self.target == 'POINT':
            layout.prop(self, "center_m")
            layout.prop(self, "width_m")
        layout.separator()
        layout.prop(self, "resolution_x")
        layout.prop(self, "resolution_y")
        layout.prop(self, "light_passes")
        layout.separator()
        layout.prop(self, "directory")
        layout.prop(self, "folder_name")

    def execute(self, context):
        try:
            group = _selected_group(context)
            output = _destination(self.directory, self.folder_name)
            data = _request(self, group)
            results = shots.render(group, output, data, context=context, light_passes=self.light_passes)
        except _ERRORS as exc:
            return self._failed(exc)

        flags = dict.fromkeys(flag for item in results for flag in item["warnings"])
        count = len(results)
        if flags:
            detail = _text(", ", "、").join(_text(*_WARNINGS.get(flag, (flag, flag))) for flag in flags)
            self.report({'WARNING'}, _text("Saved {count} PNG images. Lighting: {detail}",
                                           "PNG画像を{count}枚保存しました。照明の確認事項は{detail}です。").format(
                count=count, detail=detail,
            ))
        else:
            self.report({'INFO'}, _text("Saved {count} PNG images.", "PNG画像を{count}枚保存しました。").format(count=count))
        return {'FINISHED'}


def _button(layout):
    layout.operator_context = 'INVOKE_REGION_WIN'
    layout.operator(OBJECT_OT_meldor_shots.bl_idname, text=_text(_TITLE, _TITLE_JA), translate=False, icon='RENDER_STILL')


class VIEW3D_MT_meldor_shots(bpy.types.Menu):
    bl_label = "Review Shots"
    bl_translation_context = _TRANSLATION

    def draw(self, _context):
        _button(self.layout)

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            (_TRANSLATION, "Review Shots"): "確認用撮影",
            (_TRANSLATION, "Shots"): "多方向撮影",
            ("Operator", _TITLE): _TITLE_JA,
            ("Operator", _DESCRIPTION): _DESCRIPTION_JA,
            ("*", _DESCRIPTION): _DESCRIPTION_JA,
            **{(_TRANSLATION, source): target for source, target in _JA.items()},
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


class VIEW3D_PT_meldor_shots(bpy.types.Panel):
    bl_label = "Shots"
    bl_translation_context = _TRANSLATION
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Meldor"

    def draw(self, context):
        if _selected_mesh(context) is None:
            self.layout.label(text=_text(*_SELECT), translate=False, icon='INFO')
            return
        _button(self.layout)


def draw_menu(self, context):
    """Expose the operator to the 3D View header and its F3 menu search."""
    if context.mode == 'OBJECT':
        self.layout.menu(VIEW3D_MT_meldor_shots.__name__)


classes = (
    OBJECT_OT_meldor_shots,
    VIEW3D_MT_meldor_shots,
    VIEW3D_PT_meldor_shots,
)
