# SPDX-License-Identifier: GPL-3.0-or-later
"""Curve commands for the standard 3D View menus."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty

from meldor import curve_object
from .meldor_mesh_ui import _localized_error, text


_CONTEXT = "Curve Tools"
_TRANSLATIONS = {}

_OBJECT_MODE = ("Use Object Mode in a local scene.", "ローカルシーンのオブジェクトモードで実行してください。")
_CURVE = ("Select an active curve in Object Mode.", "オブジェクトモードで対象のカーブを選んでください。")
_CHANGED = ("The active object changed. Reopen the dialog.", "アクティブなオブジェクトが変わりました。ダイアログを開き直してください。")
_UNAVAILABLE = ("This curve operation is unavailable in this build.", "このビルドではこのカーブ操作を利用できません。")
_FAILED = ("Check the curve and the operation settings.", "カーブの形状と操作の設定を確認してください。")
_CREATE = ("Create Copy", "コピーを作成")


def _field(factory, label, help_text, **options):
    for pair in (label, help_text):
        _TRANSLATIONS[_CONTEXT, pair[0]] = pair[1]
    return factory(name=label[0], description=help_text[0], translation_context=_CONTEXT,
                   options={'SKIP_SAVE'}, **options)


def _choices(entries):
    items = []
    for identifier, (en, ja), (help_en, help_ja) in entries:
        _TRANSLATIONS[_CONTEXT, en] = _TRANSLATIONS["*", en] = ja
        _TRANSLATIONS[_CONTEXT, help_en] = _TRANSLATIONS["*", help_en] = help_ja
        items.append((identifier, en, help_en))
    return items


def _local(context):
    return context.mode == 'OBJECT' and context.scene is not None and context.scene.library is None


def _source(context):
    if not _local(context):
        return None
    obj = context.active_object
    if obj is not None and obj.type == 'CURVE' and obj.select_get(view_layer=context.view_layer):
        return obj
    return None


def _curve_in_view(context, obj, *, other_than=None):
    return (obj is not None and obj.type == 'CURVE' and obj != other_than
            and context.view_layer.objects.get(obj.name) == obj)


def _error_message(error):
    attribute = text("reason_en", "reason_ja")
    reason = getattr(error, attribute, None)
    if isinstance(reason, str) and reason.strip():
        return reason
    detail = str(error)
    if " / " in detail:
        en, ja = detail.split(" / ", 1)
        return text(en, ja)
    return _localized_error(error, _FAILED)


def _inspect_popup(context, title, rows):
    if bpy.app.background:
        return

    def draw(popup, _context):
        for row in rows:
            popup.layout.label(text=row, translate=False)

    context.window_manager.popup_menu(draw, title=text(*title), icon='INFO')


class _CurveAction:
    confirm = _CREATE

    @classmethod
    def description(cls, _context, _properties):
        return text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not cls.ready():
            cls.poll_message_set(text(*_UNAVAILABLE))
            return False
        if not _local(context):
            cls.poll_message_set(text(*_OBJECT_MODE))
            return False
        if _source(context) is None:
            cls.poll_message_set(text(*_CURVE))
            return False
        return True

    def invoke(self, context, _event):
        if not self.poll(context):
            return {'CANCELLED'}
        self._opened_with = _source(context)
        return context.window_manager.invoke_props_dialog(
            self, width=460, title=text(*self.caption), confirm_text=text(*self.confirm), translate=False,
        )

    def check(self, _context):
        return True

    def execute(self, context):
        if not self.ready():
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        source = _source(context)
        if source is None or source != getattr(self, "_opened_with", source):
            self.report({'ERROR'}, text(*_CHANGED))
            return {'CANCELLED'}
        try:
            self.apply(context, source)
        except (ValueError, RuntimeError, ReferenceError) as error:
            self.report({'ERROR'}, _error_message(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def _describe_copy(operator, result):
    heading = text("Created {name}", "「{name}」を作成しました").format(name=result.name)
    faces = text("{count:,} faces", "{count:,}面").format(count=len(result.data.polygons))
    operator.report({'INFO'}, f"{heading} · {faces}")



class OBJECT_OT_inspect_spline_evaluation(_CurveAction, bpy.types.Operator):
    bl_idname = "object.inspect_spline_evaluation"
    caption = ("Inspect Curve Evaluation", "カーブの評価結果を確認")
    hint = ("Measure evaluated points and lengths for each spline.",
            "スプラインごとに評価点の数と長さを確認します。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    confirm = ("Inspect", "確認")

    space: _field(
        EnumProperty, ("Coordinates", "座標系"), ("Choose the coordinates used to measure lengths.",
                                                     "長さを測る座標系を選びます。"),
        items=_choices((
            ("WORLD", ("World", "ワールド"), ("Apply the object's transform.", "オブジェクトの変換を反映します。")),
            ("LOCAL", ("Local", "ローカル"), ("Use the curve data coordinates.", "カーブデータの座標を使います。")),
        )), default="WORLD",
    )

    @staticmethod
    def ready():
        return callable(getattr(curve_object, "evaluate_curve_object", None))

    def draw(self, _context):
        self.layout.prop(self, "space", text=text("Coordinates", "座標系"), translate=False)

    def apply(self, context, source):
        splines = curve_object.evaluate_curve_object(source, space=self.space, context=context)["splines"]
        points = sum(len(spline["positions"]) for spline in splines)
        length = sum(spline["total_length"] for spline in splines)
        space = text("World", "ワールド") if self.space == "WORLD" else text("Local", "ローカル")
        heading = text("{count} splines · {points:,} points · Length {length:.6g} ({space})",
                       "{count}本のスプライン · {points:,}点 · 長さ {length:.6g}（{space}）").format(
                           count=len(splines), points=points, length=length, space=space)
        rows = [heading]
        for i, spline in enumerate(splines[:10], 1):
            shape = text("Closed", "閉じた曲線") if spline["cyclic"] else text("Open", "開いた曲線")
            rows.append(text("Spline {i} · {count:,} points · Length {length:.6g} · {shape}",
                             "スプライン {i} · {count:,}点 · 長さ {length:.6g} · {shape}").format(
                                 i=i, count=len(spline["positions"]), length=spline["total_length"], shape=shape))
        if len(splines) > 10:
            rows.append(text("{count} more splines included in the totals.",
                             "ほか{count}本のスプラインも合計に含めています。").format(count=len(splines) - 10))
        self.report({'INFO'}, heading)
        _inspect_popup(context, self.caption, rows)


_SWEEP_CHECKS = (
    ("tight_bends", "Tight bends", "きつい曲がり"),
    ("twist_jumps", "Sudden twists", "急なねじれ"),
    ("short_segments", "Short segments", "短い区間"),
    ("collapsed_segments", "Collapsed segments", "つぶれた区間"),
    ("inward_profiles", "Inward profiles", "内向きの断面"),
    ("flat_profiles", "Flat profiles", "面積のない断面"),
    ("open_ends", "Open ends", "開いた端"),
)


def _sweep_details(report):
    checks = report.get("splines", ()) if isinstance(report, dict) else ()
    rows = []
    for key, en, ja in _SWEEP_CHECKS:
        count = sum(item.get(key, 0) for item in checks if isinstance(item, dict))
        if count:
            rows.append(f"{text(en, ja)} {count:,}")
    return tuple(rows)


class OBJECT_OT_sweep_curve_profile(_CurveAction, bpy.types.Operator):
    bl_idname = "object.sweep_curve_profile"
    caption = ("Sweep Curve Profile", "断面をカーブに沿って掃引")
    hint = ("Sweep a profile along the active curve to create a separate mesh.",
            "アクティブなカーブに断面を沿わせて、新しいメッシュを作ります。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    bl_options = {'REGISTER', 'UNDO'}

    profile: _field(StringProperty, ("Profile Curve", "断面カーブ"),
                    ("Choose a separate curve with one spline.", "スプラインが1本の別のカーブを選びます。"),
                    maxlen=255)
    scale_mode: _field(
        EnumProperty, ("Width", "幅"), ("Choose how the width changes along the path.", "経路に沿った幅の変え方を選びます。"),
        items=_choices((
            ("one", ("Constant Width", "幅を一定にする"), ("Keep the profile size.", "断面の大きさを一定に保ちます。")),
            ("radius", ("Use Curve Radius", "カーブの半径を使う"),
             ("Scale the profile by the path radius.", "経路の半径に応じて断面の大きさを変えます。")),
        )), default="one",
    )
    caps: _field(BoolProperty, ("End Caps", "端面で閉じる"),
                 ("Cap the ends of an open path using a closed profile.",
                  "閉じた断面を使い、開いた経路の両端を面でふさぎます。"), default=False)
    miter: _field(BoolProperty, ("Miter Corners", "角を留め継ぎ"),
                  ("Join the profile at bends using a miter.", "曲がり角の断面を留め継ぎで接続します。"), default=False)
    miter_limit_angle: _field(FloatProperty, ("Miter Angle Limit", "留め継ぎの角度上限"),
                              ("Only miter bends within this angle.", "この角度以下の曲がりを留め継ぎにします。"),
                              default=2.356194490192345, min=0.0, max=3.141592653589793, subtype='ANGLE')

    @staticmethod
    def ready():
        return callable(getattr(curve_object, "sweep_curve_object", None))

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop_search(self, "profile", context.view_layer, "objects",
                           text=text("Profile Curve", "断面カーブ"), translate=False)
        layout.label(text=text("Active curve is the path. The profile uses its local shape.",
                              "アクティブなカーブが経路です。断面にはローカル形状を使います。"),
                     icon='INFO', translate=False)
        profile = context.view_layer.objects.get(self.profile)
        if self.profile and not _curve_in_view(context, profile, other_than=context.active_object):
            layout.label(text=text("Choose a different curve in the current view layer.",
                                  "現在のビューレイヤーから別のカーブを選んでください。"),
                         icon='ERROR', translate=False)
        layout.prop(self, "scale_mode", text=text("Width", "幅"), translate=False)
        layout.prop(self, "caps", text=text("End Caps", "端面で閉じる"), translate=False)
        layout.prop(self, "miter", text=text("Miter Corners", "角を留め継ぎ"), translate=False)
        if self.miter:
            layout.prop(self, "miter_limit_angle", text=text("Miter Angle Limit", "留め継ぎの角度上限"), translate=False)

    def apply(self, context, source):
        profile = context.view_layer.objects.get(self.profile)
        if not _curve_in_view(context, profile, other_than=source):
            raise ValueError(text("Choose a different profile curve in the current view layer.",
                                  "現在のビューレイヤーから経路とは別の断面カーブを選んでください。"))
        if len(profile.data.splines) != 1:
            raise ValueError(text("Use exactly one spline for the profile.", "断面にはスプライン1本を使ってください。"))
        try:
            result = curve_object.sweep_curve_object(
                source, profile, caps=self.caps, scale_mode=self.scale_mode, miter=self.miter,
                miter_limit_angle=self.miter_limit_angle, require_passed=True, context=context,
            )
        except ValueError as error:
            if getattr(error, "code", None) == "sweep_checks":
                rows = _sweep_details(getattr(error, "report", None))
                if rows:
                    reason = _error_message(error)
                    _inspect_popup(context, self.caption, (reason, *rows))
                    raise ValueError(" · ".join((reason, *rows))) from error
            raise
        obj = result["object"]
        _describe_copy(self, obj)


class OBJECT_OT_create_curve_bevel_mesh(_CurveAction, bpy.types.Operator):
    bl_idname = "object.create_curve_bevel_mesh"
    caption = ("Create Mesh from Curve Bevel", "カーブのベベルからメッシュを作成")
    hint = ("Copy a supported 3D curve's round bevel or extrusion into a new mesh.",
            "対応する3Dカーブの丸型ベベルや押し出しを新しいメッシュにします。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    bl_options = {'REGISTER', 'UNDO'}

    @staticmethod
    def ready():
        return callable(getattr(curve_object, "bevel_curve_object", None))

    def draw(self, _context):
        for en, ja in (
            ("Uses the active curve's bevel and extrusion settings.", "アクティブなカーブのベベルと押し出しの設定を使います。"),
            ("Supports 3D poly and Bézier curves.", "3Dのポリカーブとベジェカーブに対応します。"),
            ("For a custom profile or end caps, use Sweep Curve Profile.",
             "任意の断面や端面が必要な場合は「断面をカーブに沿って掃引」を使ってください。"),
        ):
            self.layout.label(text=text(en, ja), translate=False)

    def apply(self, context, source):
        obj = curve_object.bevel_curve_object(source, context=context)["object"]
        _describe_copy(self, obj)


def draw_object_menu(menu, context):
    cls = OBJECT_OT_inspect_spline_evaluation
    if _source(context) is not None and cls.ready():
        menu.layout.operator_context = 'INVOKE_DEFAULT'
        menu.layout.operator(cls.bl_idname, text=text(*cls.caption), translate=False)


def draw_convert_menu(menu, context):
    if _source(context) is None:
        return
    classes = [cls for cls in (OBJECT_OT_sweep_curve_profile, OBJECT_OT_create_curve_bevel_mesh) if cls.ready()]
    if classes:
        layout = menu.layout
        layout.separator()
        layout.operator_context = 'INVOKE_DEFAULT'
        for cls in classes:
            layout.operator(cls.bl_idname, text=text(*cls.caption), translate=False)


_CLASSES = (OBJECT_OT_inspect_spline_evaluation, OBJECT_OT_sweep_curve_profile, OBJECT_OT_create_curve_bevel_mesh)
_MENUS = (("VIEW3D_MT_object", draw_object_menu), ("VIEW3D_MT_object_convert", draw_convert_menu))


def register():
    strings = dict(_TRANSLATIONS)
    strings.update({("Operator", cls.bl_label): cls.caption[1] for cls in _CLASSES})
    bpy.app.translations.register(__name__, {"ja_JP": strings})
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    for name, callback in _MENUS:
        getattr(bpy.types, name).append(callback)


def unregister():
    for name, callback in reversed(_MENUS):
        getattr(bpy.types, name).remove(callback)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    bpy.app.translations.unregister(__name__)
