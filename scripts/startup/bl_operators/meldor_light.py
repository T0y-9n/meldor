# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-point lighting and image bloom in the standard menus."""

from array import array
from math import pi, radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

import meldor as m

from .meldor_mesh_ui import available, draw_fields, mesh_object, text


_TITLE = ("Three-Point Lighting", "三灯照明")
_DESCRIPTION = ("Check three lights from the camera view and optionally add them if the check passes",
                "カメラから見た三灯の当たり方を調べ、合格した場合だけ追加できます。")
_CONTEXT = "Three-Point Lighting"
_SELECT = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選択してください。")
_UNAVAILABLE = ("The lighting check is unavailable in this build.", "このビルドでは照明を検査できません。")
_APPLY_UNAVAILABLE = ("Adding lights is unavailable in this build.", "このビルドでは灯りを追加できません。")
_FAILED = ("Could not check the lighting. Review the mesh, camera, and lighting settings.",
           "照明を検査できませんでした。メッシュ、カメラ、照明設定を確認してください。")
_LIMIT = ("Use at most 65,536 sample pixels. Reduce the width or height.",
          "検査は65,536画素までです。幅か高さを小さくしてください。")
_ROLES = {"key": ("Key", "主光"), "fill": ("Fill", "補助光"), "back": ("Back", "背面光")}
_FIELDS = {
    "add_lights": ("Add Three Lights if Passed", "合格した場合だけ三灯を追加",
                   "Leave off to inspect the lighting without making any changes.",
                   "オフのまま実行すると、シーンを変更せず照明を検査します。"),
    "key_irradiance": ("Key Irradiance (W/m²)", "主光の照度（W/m²）",
                       "Set the key light's irradiance at the center. The other two lights scale with it.",
                       "対象の中心での主光の照度です。補助光と背面光も連動して変わります。"),
    "fill_ratio": ("Fill Intensity (%)", "補助光の強さ（％）",
                   "Set the fill irradiance at the center as a percentage of the key.",
                   "対象の中心での補助光の照度を、主光に対する割合で指定します。"),
    "back_ratio": ("Back Intensity (%)", "背面光の強さ（％）",
                   "Set the back irradiance at the center as a percentage of the key.",
                   "対象の中心での背面光の照度を、主光に対する割合で指定します。"),
    "show_placement": ("Light Placement", "灯りの配置",
                       "Show the position and size controls for the area lights.",
                       "面光源の向き、距離、大きさの調整項目を表示します。"),
    "key_azimuth": ("Key Azimuth", "主光の方位角",
                    "Turn the key around the subject. Zero is the camera side and positive turns left.",
                    "対象の周りで主光を回します。カメラ側が0°で、正の値は左へ回します。"),
    "key_elevation": ("Key Elevation", "主光の仰角",
                      "Raise or lower the key relative to the subject's center.",
                      "対象の中心に対する主光の高さを調整します。"),
    "fill_azimuth": ("Fill Azimuth", "補助光の方位角",
                     "Turn the fill around the subject. Zero is the camera side and positive turns left.",
                     "対象の周りで補助光を回します。カメラ側が0°で、正の値は左へ回します。"),
    "fill_elevation": ("Fill Elevation", "補助光の仰角",
                       "Lower the fill if the underside is too dark.",
                       "下面が暗すぎるときは、補助光の仰角を下げます。"),
    "back_azimuth": ("Back Azimuth", "背面光の方位角",
                     "Move the back light around the subject until it reaches the silhouette.",
                     "対象の周りで背面光を回し、輪郭に届く位置を探します。"),
    "back_elevation": ("Back Elevation", "背面光の仰角",
                       "Raise or lower the back light relative to the subject's center.",
                       "対象の中心に対する背面光の高さを調整します。"),
    "distance": ("Distance (× Radius)", "距離（半径の倍数）",
                 "Move all three lights in or out from the center.",
                 "対象の中心から三灯までの距離を、対象の半径の倍数で指定します。"),
    "size": ("Light Size (× Radius)", "光源の一辺（半径の倍数）",
             "Set the side length of the square area lights relative to the subject radius.",
             "正方形の面光源の一辺を、対象の半径の倍数で指定します。"),
    "white": ("White Threshold", "白の判定値",
              "Set the scene-linear value counted as white. Use 1.0 for the Standard view.",
              "白と判定するシーンリニア値です。標準の表示変換では1.0を使います。"),
    "show_sampling": ("Sampling and Pass Limits", "検査の画素と合格条件",
                      "Show sample dimensions and lighting limits.",
                      "検査の画素数と合格条件を表示します。"),
    "width": ("Sample Width (px)", "検査の幅（画素）",
              "Set the sample width. Both sides may be up to 512, with at most 65,536 pixels total.",
              "検査の幅です。各辺は512まで、全体で65,536画素までです。"),
    "height": ("Sample Height (px)", "検査の高さ（画素）",
               "Set the sample height. Keep the width-to-height ratio of the camera framing you want to check.",
               "検査の高さです。確認したいカメラ構図と同じ縦横比を指定します。"),
    "outline_share": ("Minimum Backlit Outline (%)", "背面光が届く輪郭の下限（％）",
                      "Require the back light to reach at least this share of the silhouette.",
                      "背面光が届く輪郭の割合に下限を指定します。"),
    "max_black": ("Maximum Black in Key Shadow (%)", "主光の影に占める黒つぶれの上限（％）",
                  "Limit how much of the key light's shadow may remain nearly unlit.",
                  "主光が届かない部分のうち、ほとんど光が当たらない割合に上限を指定します。"),
    "max_fill_over_key": ("Maximum Mean Fill/Key (%)", "補助光と主光の平均照度比の上限（％）",
                          "Limit the fill's mean irradiance on visible points relative to the key's mean.",
                          "見えている点での補助光の平均照度を、主光の平均照度に対する割合で制限します。"),
}
_ANGLES = ("key_azimuth", "key_elevation", "fill_azimuth", "fill_elevation", "back_azimuth", "back_elevation")
_PLACEMENT = (*_ANGLES, "distance", "size")
_LIMITS = ("outline_share", "max_black", "max_fill_over_key")


def _field(key, prop, **options):
    en, _ja, hint, _hint_ja = _FIELDS[key]
    return prop(name=en, description=hint, translation_context=_CONTEXT, **options)


def _angle(key, degrees, limit):
    return _field(key, FloatProperty, default=radians(degrees), subtype='ANGLE',
                  min=-radians(limit), max=radians(limit))


def _draw(layout, operator, *keys):
    draw_fields(layout, operator, ((key, *_FIELDS[key][:2]) for key in keys))


def _source(context):
    return mesh_object(context) if context.mode == 'OBJECT' else None


def _diagnostics(report, settings, lights=()):
    visible = report.get("visible")
    if type(visible) is not int:
        return [], []
    if not visible:
        return [text("Visible samples 0", "対象が写った検査点 0")], [
            text("Set or aim the scene camera so the mesh is in view.",
                 "シーンカメラを設定し、対象のメッシュが画角に入るようにしてください。")
        ]

    shadow, black = report.get("key_shadow", 0), report.get("black", 0)
    outline, backlit = report.get("outline", 0), report.get("outline_back", 0)
    white = report.get("over_white", 0)
    fill = report.get("fill_over_key", 0)
    metrics = [
        text("{n:,} visible samples", "対象が写った検査点 {n:,}").format(n=visible),
        text("Black in key shadow  {black:,} / {shadow:,}", "主光の影に占める黒つぶれ  {black:,} / {shadow:,}")
        .format(black=black, shadow=shadow),
        text("Backlit outline  {back:,} / {outline:,}", "背面光が届く輪郭  {back:,} / {outline:,}")
        .format(back=backlit, outline=outline),
        text("Mean fill / key  {fill:.1%}", "補助光と主光の平均照度比  {fill:.1%}").format(fill=fill),
        text("Samples at or above white  {white:,}", "白の判定値に達した検査点  {white:,}").format(white=white),
    ]
    for light, share in zip(lights, report.get("lights", ())):
        role = _ROLES.get(light.get("role"))
        if role is not None:
            metrics.append(text("{role}  {mean:.3g} W/m² on average  ({share:.1%} of total)",
                                "{role}  平均 {mean:.3g} W/m²（全体の {share:.1%}）")
                           .format(role=text(*role), mean=share["mean"], share=share["share"]))

    advice = []
    if report.get("inside"):
        advice.append(text("{n} lights are inside the mesh. Increase their distance from the center.",
                           "メッシュの内部に灯りが{n}灯あります。中心からの距離を増やしてください。")
                      .format(n=len(report["inside"])))
    if white:
        advice.append(text("Reduce the key irradiance to dim all three lights.",
                           "白飛びを抑えるには、主光の照度を下げて三灯をまとめて暗くしてください。"))
    if report.get("key_not_strongest") or fill > settings["max_fill_over_key"]:
        advice.append(text("Reduce the fill intensity or turn the key toward more of the visible surface.",
                           "補助光を弱めるか、主光が見えている面により広く当たるよう方位角を変えてください。"))
    if shadow and black > settings["max_black"] * shadow:
        orient = report.get("black_facing", (0, 0, 0))
        advice.append(text("Aim the fill toward the unlit side. Mean world normal ({x:+.2f}, {y:+.2f}, {z:+.2f}).",
                           "暗い側に補助光が当たるよう配置してください。暗い面の平均法線（{x:+.2f}, {y:+.2f}, {z:+.2f}）。")
                      .format(x=orient[0], y=orient[1], z=orient[2]))
    if outline and backlit < settings["outline_share"] * outline:
        advice.append(text("Adjust the back light's azimuth or elevation to reach more of the outline.",
                           "輪郭のより広い範囲に当たるよう、背面光の方位角か仰角を変えてください。"))
    return metrics, advice


def _reason(error, fallback=_FAILED):
    language = text("reason_en", "reason_ja")
    details = getattr(error, "report", None)
    message = getattr(error, language, None)
    if not message and isinstance(details, dict):
        message = details.get(language)
    return message or text(*fallback)


def _present(operator, context, title, level, metrics, advice, *, reason=None):
    summary = [title]
    if reason:
        summary.append(reason)
    if metrics:
        summary.append(metrics[0])
    if advice:
        summary.append(advice[0])
    elif len(metrics) > 2:
        summary.extend(metrics[1:3])
    operator.report({level}, " · ".join(summary))

    if bpy.app.background or context.window is None or context.area is None:
        return

    def draw(menu, _context):
        layout = menu.layout
        if reason:
            layout.label(text=reason, translate=False, icon='ERROR')
        for line in metrics:
            layout.label(text=line, translate=False)
        if advice:
            layout.separator()
            for line in advice:
                layout.label(text=line, translate=False, icon='INFO')

    try:
        context.window_manager.popup_menu(draw, title=title, icon='CHECKMARK' if level == 'INFO' else 'ERROR')
    except (RuntimeError, ReferenceError):
        # The report above remains available if the dialog's area was closed.
        pass


class OBJECT_OT_meldor_lights(bpy.types.Operator):
    bl_idname = "object.meldor_lights"
    bl_label = _TITLE[0]
    bl_description = _DESCRIPTION[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}
    caption = _TITLE

    add_lights: _field("add_lights", BoolProperty, default=False, options={'SKIP_SAVE'})
    key_irradiance: _field("key_irradiance", FloatProperty, default=pi, min=0.000001, soft_max=30.0)
    fill_ratio: _field("fill_ratio", FloatProperty, default=100 * 265 / 540, min=0.0,
                       soft_max=200.0, subtype='PERCENTAGE')
    back_ratio: _field("back_ratio", FloatProperty, default=100 * 690 / 540, min=0.0,
                       soft_max=300.0, subtype='PERCENTAGE')
    show_placement: _field("show_placement", BoolProperty, default=False, options={'SKIP_SAVE'})
    key_azimuth: _angle("key_azimuth", 45, 180)
    key_elevation: _angle("key_elevation", 35, 90)
    fill_azimuth: _angle("fill_azimuth", -60, 180)
    fill_elevation: _angle("fill_elevation", 0, 90)
    back_azimuth: _angle("back_azimuth", 160, 180)
    back_elevation: _angle("back_elevation", 45, 90)
    distance: _field("distance", FloatProperty, default=3.0, min=0.001, soft_max=20.0)
    size: _field("size", FloatProperty, default=1.0, min=0.001, soft_max=10.0)
    white: _field("white", FloatProperty, default=16.3, min=0.000001, soft_max=32.0, precision=4)
    show_sampling: _field("show_sampling", BoolProperty, default=False, options={'SKIP_SAVE'})
    width: _field("width", IntProperty, default=96, min=1, max=512)
    height: _field("height", IntProperty, default=72, min=1, max=512)
    outline_share: _field("outline_share", FloatProperty, default=30.0, min=0.0, max=100.0,
                          subtype='PERCENTAGE')
    max_black: _field("max_black", FloatProperty, default=10.0, min=0.0, max=100.0, subtype='PERCENTAGE')
    max_fill_over_key: _field("max_fill_over_key", FloatProperty, default=100.0, min=0.0,
                              soft_max=200.0, subtype='PERCENTAGE')

    @classmethod
    def poll(cls, context):
        if not available("plan_object_lights"):
            cls.poll_message_set(text(*_UNAVAILABLE))
            return False
        if _source(context) is None:
            cls.poll_message_set(text(*_SELECT))
            return False
        return True

    def invoke(self, context, _event):
        self._source = _source(context)
        self._scene = context.scene
        self._camera = context.scene.camera
        return context.window_manager.invoke_props_dialog(
            self, width=480, title=text(*_TITLE), confirm_text=text("Run", "実行"), translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, context):
        layout = self.layout
        if context.scene.camera is None:
            camera = text("Camera  Automatic framing of the mesh", "カメラ  メッシュを自動で画角に収めます")
        else:
            camera = text("Scene Camera  {name}", "シーンカメラ  {name}").format(name=context.scene.camera.name)
        layout.label(text=camera, icon='CAMERA_DATA', translate=False)
        layout.label(text=text("Measures the proposed lights on the selected mesh.",
                               "選択したメッシュに三灯を配置した場合の光を測ります。"), translate=False)
        row = layout.row()
        row.enabled = available("apply_object_lights")
        _draw(row, self, "add_lights")
        if not row.enabled:
            layout.label(text=text(*_APPLY_UNAVAILABLE), icon='INFO', translate=False)

        layout.use_property_split = True
        layout.use_property_decorate = False
        _draw(layout, self, "key_irradiance", "fill_ratio", "back_ratio", "white")
        layout.separator()
        _draw(layout, self, "show_placement")
        if self.show_placement:
            _draw(layout, self, *_PLACEMENT)
        _draw(layout, self, "show_sampling")
        if self.show_sampling:
            _draw(layout, self, "width", "height", *_LIMITS)
        if self.width * self.height > 65_536:
            layout.label(text=text(*_LIMIT), icon='ERROR', translate=False)

    def execute(self, context):
        source = _source(context)
        if source is None:
            self.report({'ERROR'}, text(*_SELECT))
            return {'CANCELLED'}
        if (getattr(self, "_scene", context.scene) != context.scene
                or getattr(self, "_camera", context.scene.camera) != context.scene.camera):
            self.report({'ERROR'}, text("The scene or camera changed. Reopen Three-Point Lighting.",
                                        "シーンかカメラが変わりました。三灯照明を開き直してください。"))
            return {'CANCELLED'}
        if getattr(self, "_source", source) != source:
            self.report({'ERROR'}, text("The active mesh changed. Reopen Three-Point Lighting.",
                                        "アクティブなメッシュが変わりました。三灯照明を開き直してください。"))
            return {'CANCELLED'}
        if self.width * self.height > 65_536:
            self.report({'ERROR'}, text(*_LIMIT))
            return {'CANCELLED'}
        if not available("plan_object_lights"):
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        if self.add_lights and not available("apply_object_lights"):
            self.report({'ERROR'}, text(*_APPLY_UNAVAILABLE))
            return {'CANCELLED'}

        rig = {key: getattr(self, key) for key in _PLACEMENT}
        rig.update(key_irradiance=self.key_irradiance, fill_ratio=self.fill_ratio / 100,
                   back_ratio=self.back_ratio / 100)
        settings = {key: getattr(self, key) / 100 for key in _LIMITS}
        settings["white"] = self.white
        run = m.apply_object_lights if self.add_lights else m.plan_object_lights
        try:
            result = run(source, context=context, width=self.width, height=self.height, rig=rig, settings=settings)
        except ValueError as error:
            report = getattr(error, "report", None)
            rejected = isinstance(report, dict) and report.get("status") == "done" and report.get("passed") is False
            title = text("No Lights Added", "灯りを追加できませんでした") if self.add_lights else text(
                "Lighting Check Could Not Finish", "照明検査を完了できませんでした")
            metrics, advice = _diagnostics(report, settings) if isinstance(report, dict) else ([], [])
            _present(self, context, title, 'WARNING' if rejected else 'ERROR', metrics, advice, reason=_reason(error))
            return {'CANCELLED'}
        except (RuntimeError, ReferenceError):
            self.report({'ERROR'}, text(*_FAILED))
            return {'CANCELLED'}

        report = result["report"]
        passed = report["status"] == "done" and report["passed"] is True
        metrics, advice = _diagnostics(report, settings, result["lights"])
        if self.add_lights and passed:
            title = text("Added Three Lights", "三灯を追加しました")
            collection = result.get("collection")
            if collection is not None:
                metrics.append(text("New collection  {name}", "新しいコレクション  {name}")
                               .format(name=collection.name))
        elif passed:
            title = text("Lighting Check Passed", "照明検査に合格しました")
        else:
            title = text("Lighting Check Did Not Pass", "照明検査に合格しませんでした")
            if not advice:
                advice = [text("Review the lighting settings and check again.",
                               "照明設定を調整して、もう一度検査してください。")]
        _present(self, context, title, 'INFO' if passed else 'WARNING', metrics, advice)
        return {'FINISHED'} if passed or not self.add_lights else {'CANCELLED'}

    @classmethod
    def register(cls):
        strings = {("Operator", cls.bl_label): _TITLE[1], ("Operator", cls.bl_description): _DESCRIPTION[1]}
        for en, ja, hint, hint_ja in _FIELDS.values():
            strings[_CONTEXT, en] = ja
            strings[_CONTEXT, hint] = hint_ja
        strings["Operator", _BLOOM_TITLE[0]] = _BLOOM_TITLE[1]
        strings["Operator", _BLOOM_DESCRIPTION[0]] = _BLOOM_DESCRIPTION[1]
        for en, ja, hint, hint_ja in _IMAGE_FIELDS.values():
            strings[_BLOOM_CONTEXT, en] = ja
            strings[_BLOOM_CONTEXT, hint] = hint_ja
        for _key, en, ja, hint, hint_ja in _QUALITY_ITEMS:
            strings[_BLOOM_CONTEXT, en] = ja
            strings[_BLOOM_CONTEXT, hint] = hint_ja
        bpy.app.translations.register(__name__, {"ja_JP": strings})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


_BLOOM_TITLE = ("Bloom on Image", "画像にブルームを適用")
_BLOOM_DESCRIPTION = ("Create a combined image and a separate bloom image from a linear RGBA source",
                      "リニアRGBA画像から、にじみを合成した画像とにじみだけの画像を作ります。")
_BLOOM_CONTEXT = "Bloom on Image"
_BLOOM_FAILED = ("Could not create the bloom images. Check the source and settings.",
                 "ブルーム画像を作れませんでした。元画像と設定を確認してください。")
_IMAGE_FIELDS = {
    "source_image": ("Source Image", "元画像",
                     "Choose a loaded scene-linear, floating-point RGBA image.",
                     "読み込み済みのシーンリニア浮動小数点RGBA画像を選びます。"),
    "mask_image": ("Light Mask (Optional)", "灯具マスク（任意）",
                   "Use a float RGBA image of the same size with red 1 for lights and 0 elsewhere.",
                   "同じ大きさの浮動小数点RGBA画像を使い、灯具の赤を1、ほかを0にします。"),
    "threshold": ("Threshold", "しきい値", "Set the scene-linear brightness that starts the bloom.",
                  "にじみが出始めるシーンリニアの明るさを指定します。"),
    "smoothness": ("Smoothness", "滑らかさ", "Soften the transition at the threshold.",
                   "しきい値の境目をなだらかにします。"),
    "clamp": ("Limit Highlights", "明部に上限を設定", "Limit the brightness used to generate bloom.",
              "にじみの生成に使う明るさに上限を設けます。"),
    "maximum": ("Maximum Above Threshold", "しきい値を超える明るさの上限",
                "Cap the amount above the threshold that contributes to bloom.",
                "しきい値を超えてにじみに寄与する明るさの上限です。"),
    "strength": ("Strength", "強さ", "Scale the brightness of the bloom.", "にじみの明るさを調整します。"),
    "saturation": ("Saturation", "彩度", "Adjust how colorful the bloom is.", "にじみの色の鮮やかさを調整します。"),
    "tint": ("Tint", "色合い", "Tint the bloom with these linear RGB values.", "リニアRGBでにじみに色を付けます。"),
    "size": ("Size", "広がり", "Set how far the bloom spreads.", "にじみの広がりを指定します。"),
    "quality": ("Quality", "品質", "Set the processing resolution.", "処理の解像度を選びます。"),
}
_QUALITY_ITEMS = (
    ('high', "High", "高", "Process at full size.", "元の解像度で処理します。"),
    ('medium', "Medium", "中", "Process at half size.", "各辺を約半分にして処理します。"),
    ('low', "Low", "低", "Process at quarter size.", "各辺を約4分の1にして処理します。"),
)
_BLOOM_SETTINGS = ("threshold", "smoothness", "clamp", "maximum", "strength",
                   "saturation", "tint", "size", "quality")
_BLOOM_IMAGE_LIMIT = 1_048_576


def _image_field(key, prop, **options):
    en, _ja, hint, _hint_ja = _IMAGE_FIELDS[key]
    return prop(name=en, description=hint, translation_context=_BLOOM_CONTEXT, **options)


def _float_image(image, size=None):
    if (image is None or image.source not in {'FILE', 'GENERATED'}
            or not image.has_data or not image.is_float or image.channels != 4
            or image.is_multiview or image.is_stereo_3d):
        raise ValueError(text("Choose a loaded, single-view float RGBA image.",
                              "読み込み済みの単一ビューの浮動小数点RGBA画像を選んでください。"))
    width, height = image.size
    if not (1 <= width <= 2048 and 1 <= height <= 2048 and width * height <= _BLOOM_IMAGE_LIMIT):
        raise ValueError(text("Use sides of 1–2048 px and at most 1,048,576 pixels.",
                              "各辺を1～2048画素、全体を1,048,576画素以下にしてください。"))
    if size is not None and (width, height) != size:
        raise ValueError(text("The light mask must match the source dimensions.",
                              "灯具マスクを元画像と同じ寸法にしてください。"))
    count = width * height * 4
    if len(image.pixels) != count:
        raise ValueError(text("The image does not contain four channels per pixel.",
                              "画像に画素あたり4成分がそろっていません。"))
    pixels = array('f', [0]) * count
    image.pixels.foreach_get(pixels)
    return width, height, pixels


def _make_bloom_images(result, width, height, alpha_mode):
    names = (("Image with Bloom", "ブルーム合成画像"), ("Bloom Only", "ブルームのみ"))
    keys = ("image", "glare")
    if (result.get("status") != "done" or (result.get("width"), result.get("height")) != (width, height)
            or any(type(result.get(key)) is not int for key in ("highlight_pixels", "spill"))
            or any(len(result.get(key, ())) != 4 * width * height for key in keys)):
        raise RuntimeError("Incomplete bloom result")
    created = []
    try:
        for key, name in zip(keys, names):
            output = bpy.data.images.new(text(*name), width=width, height=height, alpha=True, float_buffer=True)
            created.append(output)
            output.file_format = 'OPEN_EXR'
            output.alpha_mode = alpha_mode if key == 'image' else 'STRAIGHT'
            output.pixels.foreach_set(result[key])
            output.update()
    except (ValueError, RuntimeError, ReferenceError):
        for output in created:
            bpy.data.images.remove(output)
        raise
    return created


def _compositor(context):
    space = context.space_data
    return space is not None and space.type == 'NODE_EDITOR' and space.tree_type == 'CompositorNodeTree'


class NODE_OT_meldor_bloom_image(bpy.types.Operator):
    bl_idname = "node.meldor_bloom_image"
    bl_label = _BLOOM_TITLE[0]
    bl_description = _BLOOM_DESCRIPTION[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}

    source_image: _image_field("source_image", StringProperty, options={'SKIP_SAVE'})
    mask_image: _image_field("mask_image", StringProperty, options={'SKIP_SAVE'})
    threshold: _image_field("threshold", FloatProperty, default=1.0, min=0.0)
    smoothness: _image_field("smoothness", FloatProperty, default=0.1, min=0.0)
    clamp: _image_field("clamp", BoolProperty, default=False)
    maximum: _image_field("maximum", FloatProperty, default=10.0, min=0.0)
    strength: _image_field("strength", FloatProperty, default=1.0, min=0.0)
    saturation: _image_field("saturation", FloatProperty, default=1.0, min=0.0)
    tint: _image_field("tint", FloatVectorProperty, default=(1.0, 1.0, 1.0),
                       size=3, min=0.0, soft_max=1.0, subtype='COLOR')
    size: _image_field("size", FloatProperty, default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    quality: _image_field("quality", EnumProperty, default='medium',
                          items=tuple((key, en, hint) for key, en, _ja, hint, _hint_ja in _QUALITY_ITEMS))

    @classmethod
    def poll(cls, context):
        if not _compositor(context):
            cls.poll_message_set(text("Open the Compositor.", "コンポジターを開いてください。"))
            return False
        if not available("bloom_image"):
            cls.poll_message_set(text("Bloom is unavailable in this build.", "このビルドではブルームを使えません。"))
            return False
        return True

    def invoke(self, context, _event):
        if not self.source_image:
            node = getattr(context, 'active_node', None)
            if node is not None and node.bl_idname == 'CompositorNodeImage' and node.image is not None:
                self.source_image = node.image.name
        return context.window_manager.invoke_props_dialog(
            self, width=460, title=text(*_BLOOM_TITLE), confirm_text=text("Create Images", "画像を作成"),
            translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        for key in ("source_image", "mask_image"):
            layout.prop_search(self, key, bpy.data, "images", text=text(*_IMAGE_FIELDS[key][:2]), translate=False)
        for key in _BLOOM_SETTINGS:
            row = layout.row()
            if key == "maximum":
                row.enabled = self.clamp
            row.prop(self, key, text=text(*_IMAGE_FIELDS[key][:2]), translate=False)
        layout.label(text=text("Creates two float images. Save as OpenEXR to keep HDR values.",
                               "浮動小数点画像を2枚作ります。HDR値を保つにはOpenEXRで保存してください。"),
                     translate=False)

    def execute(self, context):
        if not available("bloom_image"):
            self.report({'ERROR'}, text("Bloom is unavailable in this build.", "このビルドではブルームを使えません。"))
            return {'CANCELLED'}
        try:
            source = bpy.data.images.get(self.source_image)
            width, height, pixels = _float_image(source)
            alpha_mode = source.alpha_mode
            lights = None
            if self.mask_image:
                _, _, mask = _float_image(bpy.data.images.get(self.mask_image), (width, height))
                red = mask[::4]
                if any(value not in (0.0, 1.0) for value in red):
                    raise ValueError(text("Use only 0 or 1 in the red channel of the light mask.",
                                          "灯具マスクの赤チャンネルは0か1にしてください。"))
                lights = [value == 1.0 for value in red]
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        except (RuntimeError, ReferenceError):
            self.report({'ERROR'}, text(*_BLOOM_FAILED))
            return {'CANCELLED'}

        settings = {key: getattr(self, key) for key in _BLOOM_SETTINGS}
        settings["tint"] = tuple(settings["tint"])
        try:
            result = m.bloom_image(pixels, width, height, lights=lights, **settings)
            combined, glare = _make_bloom_images(result, width, height, alpha_mode)
        except (ValueError, RuntimeError, ReferenceError) as error:
            self.report({'ERROR'}, _reason(error, _BLOOM_FAILED))
            return {'CANCELLED'}

        metrics = [text("{n:,} highlight samples", "明部の画素数 {n:,}").format(n=result["highlight_pixels"])]
        if lights is not None:
            metrics.append(text("Bloom outside the light mask  {n:,} pixels", "灯具マスク外に広がった画素数 {n:,}")
                           .format(n=result["spill"]))
        else:
            metrics.append(text("Spill was not measured. No light mask was supplied.",
                                "灯具マスクが指定されていないため、マスク外のにじみは未計測です。"))
        title = text("Created Bloom Images", "ブルーム画像を作成しました")
        advice = [text("Combined  {name}", "合成画像  {name}").format(name=combined.name),
                  text("Bloom only  {name}", "にじみのみ  {name}").format(name=glare.name)]
        _present(self, context, title, 'INFO', metrics, advice)
        return {'FINISHED'}


def _draw_action(menu, cls, label, **properties):
    if getattr(bpy.types, cls.__name__, None) is None:
        return
    row = menu.layout.row()
    row.operator_context = 'INVOKE_REGION_WIN'
    options = row.operator(cls.bl_idname, text=text(*label), translate=False)
    for key, value in properties.items():
        setattr(options, key, value)


def draw_add_lights(menu, context):
    if available("apply_object_lights") and OBJECT_OT_meldor_lights.poll(context):
        _draw_action(menu, OBJECT_OT_meldor_lights, ("Add Three-Point Lighting", "三灯照明を追加"),
                     add_lights=True)


def draw_check_lights(menu, context):
    if OBJECT_OT_meldor_lights.poll(context):
        _draw_action(menu, OBJECT_OT_meldor_lights, ("Check Three-Point Lighting", "三灯照明を検査"),
                     add_lights=False)


def draw_bloom(menu, context):
    if NODE_OT_meldor_bloom_image.poll(context):
        _draw_action(menu, NODE_OT_meldor_bloom_image, _BLOOM_TITLE)


classes = (OBJECT_OT_meldor_lights, NODE_OT_meldor_bloom_image)
