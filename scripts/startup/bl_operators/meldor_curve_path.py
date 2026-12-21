# SPDX-License-Identifier: GPL-3.0-or-later
"""Curve path commands for the standard 3D View menus."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty

from meldor import object_curve_path as curve_path


_CONTEXT = "Curve Path Tools"
_TRANSLATIONS = {}
_CONFIRM = ("Create Copy", "コピーを作成")
_MODE = ("Use Object Mode in a local scene.", "ローカルシーンのオブジェクトモードで実行してください。")
_UNAVAILABLE = ("This operation is unavailable in this build.", "この操作は現在のビルドでは利用できません。")
_SOURCE_CHANGED = ("The active object or its data changed. Reopen the dialog.",
                   "アクティブなオブジェクトかそのデータが変わりました。ダイアログを開き直してください。")
_REFERENCE_CHANGED = ("The reference curve or its data changed. Reopen the dialog.",
                      "参照カーブかそのデータが変わりました。ダイアログを開き直してください。")
_PATH = ("Path Curve", "経路カーブ")
_TAPER = ("Taper Curve", "テーパーカーブ")
_AXIS = ("Axis", "軸")
_STRETCH = ("Stretch to Path", "経路の長さに伸縮")
_BOUNDS = ("Use Mesh Bounds", "メッシュの端を基準にする")
_RADIUS = ("Use Curve Radius", "カーブの半径を使う")
_PREVIEW = ("Keep a Copy with Warnings", "警告があっても確認用コピーを残す")
_UNITS = ("Distance Units", "距離の単位")
_STEP = ("Copy Spacing", "複製間隔")
_AUTO_EXTENT = ("Measure Piece Width", "部品の幅を計測")
_EXTENT = ("Piece Width", "部品の幅")
_INSIDE = ("Whole Pieces Only", "全体が収まる部品だけ")
_TAPER_MODE = ("Combine with Path Radius", "経路の半径との組み合わせ")
_MESH_SOURCE = ("Select an active mesh.", "元にするメッシュを選んでください。")
_CURVE_SOURCE = ("Select an active curve.", "経路として使うカーブを選んでください。")


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _property(factory, label, hint, **kwargs):
    for en, ja in (label, hint):
        _TRANSLATIONS[_CONTEXT, en] = ja
    return factory(name=label[0], description=hint[0], translation_context=_CONTEXT,
                   options={'SKIP_SAVE'}, **kwargs)


def _items(entries):
    for identifier, label, hint in entries:
        for en, ja in (label, hint):
            _TRANSLATIONS[_CONTEXT, en] = ja
            _TRANSLATIONS["*", en] = ja
        yield identifier, label[0], hint[0]


_AXES = tuple(_items(
    (axis, (axis.upper(), axis.upper()), ("Use the {0} axis.".format(axis.upper()),
                                        "{0}軸を使います。".format(axis.upper())))
    for axis in ("x", "y", "z", "-x", "-y", "-z")
))
_SWITCHES = tuple(_items((
    ("CURVE", ("Follow Curve", "カーブの設定に従う"), ("Read the path setting.", "経路の設定を読み取ります。")),
    ("ON", ("Force On", "常に有効"), ("Enable this option.", "この設定を有効にします。")),
    ("OFF", ("Force Off", "常に無効"), ("Disable this option.", "この設定を無効にします。")),
)))
_SWITCH_VALUE = {"CURVE": None, "ON": True, "OFF": False}
_TAPER_MODES = (
    ("CURVE", ("Follow Curve", "カーブの設定に従う"), ("Read the path setting.", "経路の設定を読み取ります。")),
    ("override", ("Replace", "置換"), ("Use the taper width alone.", "テーパーの幅を使います。")),
    ("multiply", ("Multiply", "乗算"), ("Multiply the width by the path radius.", "テーパーの幅に経路の半径を掛けます。")),
    ("add", ("Add", "加算"), ("Add the path radius to the width.", "テーパーの幅に経路の半径を足します。")),
)
_TAPER_LABELS = {identifier: label for identifier, label, _ in _TAPER_MODES}
_DISTANCE_UNITS = (
    ("SCENE", ("Scene Units", "シーン単位"), ("Use scene coordinates.", "シーン座標の単位を使います。")),
    ("METERS", ("Meters", "メートル"), ("Convert using the scene scale.", "シーンの単位倍率で換算します。")),
)


def _local(context):
    return (context.mode == 'OBJECT' and context.scene is not None
            and context.scene.library is None and context.view_layer is not None)


def _source(context, kind):
    if not _local(context):
        return None
    obj = context.active_object
    if (obj is not None and obj.type == kind and obj.data is not None
            and context.view_layer.objects.get(obj.name) == obj
            and obj.select_get(view_layer=context.view_layer)):
        return obj
    return None


def _identity(obj):
    return None if obj is None else (obj.session_uid, obj.data.session_uid)


def _scope(context, source):
    return context.scene.session_uid, context.view_layer.as_pointer(), _identity(source)


def _reference(context, source, name, *, taper):
    obj = context.view_layer.objects.get(name) if name else (source.data.taper_object if taper else None)
    if (obj is not None and obj != source and obj.type == 'CURVE' and obj.data is not None
            and context.view_layer.objects.get(obj.name) == obj):
        return obj
    return None


def _prop(layout, op, key, label):
    layout.prop(op, key, text=_text(*label), translate=False)


def _label(layout, pair, *, icon='NONE'):
    layout.label(text=_text(*pair), translate=False, icon=icon)


def _reference_issue(obj, *, taper):
    if obj is None:
        return (("Choose a separate taper curve in the current view layer.",
                 "現在のビューレイヤーから経路とは別のテーパーカーブを選んでください。")
                if taper else ("Choose a path curve in the current view layer.",
                               "現在のビューレイヤーから経路カーブを選んでください。"))
    splines = obj.data.splines
    if taper and (len(splines) != 1 or splines[0].use_cyclic_u):
        return "Use one open taper spline.", "テーパーには開いたスプラインを1本使ってください。"
    if not taper and (obj.data.dimensions != '3D' or not splines or splines[0].type not in {'POLY', 'BEZIER'}):
        return ("Use a 3D path starting with a poly or Bézier spline.",
                "最初のスプラインがポリまたはベジェの3Dカーブを使ってください。")
    return None


def _deform_details(checks):
    return _text(
        "{moved:,} vertices moved · {folds:,} folds · {before_start:,} before start · "
        "{past_end:,} past end · {wrapped:,} wrapped · {ignored_splines:,} splines skipped",
        "移動 {moved:,}頂点 · 折れ {folds:,}件 · 始点より前 {before_start:,}点 · "
        "終点より後 {past_end:,}点 · 周回 {wrapped:,}点 · 未使用 {ignored_splines:,}本",
    ).format(**checks)


def _fit_details(report):
    unit = "m" if report["units"] == "METERS" else _text("scene units", "シーン単位")
    return _text(
        "Length {total_length:.6g} · Spacing {step:.6g} · Width {extent:.6g} ({unit}) · "
        "{used_count:,} used / {count:,} possible · {inside:,} whole · {ignored_splines:,} splines skipped",
        "長さ {total_length:.6g} · 間隔 {step:.6g} · 幅 {extent:.6g}（{unit}）· "
        "採用 {used_count:,} / 通常 {count:,}個 · 全体が収まるもの {inside:,}個 · 未使用 {ignored_splines:,}本",
    ).format(unit=unit, **report)


def _diagnostic(report):
    if isinstance(report, dict):
        checks = report.get("checks")
        if isinstance(checks, dict):
            return _deform_details(checks)
        if "used_count" in report:
            return _fit_details(report)
    return ""


class _PathAction:
    bl_options = {'UNDO'}

    @classmethod
    def description(cls, _context, _properties):
        return _text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not callable(getattr(curve_path, cls.action, None)):
            cls.poll_message_set(_text(*_UNAVAILABLE))
            return False
        if not _local(context):
            cls.poll_message_set(_text(*_MODE))
            return False
        if _source(context, cls.source_kind) is None:
            cls.poll_message_set(_text(*(_CURVE_SOURCE if cls.taper else _MESH_SOURCE)))
            return False
        return True

    def invoke(self, context, _event):
        if not self.poll(context):
            return {'CANCELLED'}
        source = _source(context, self.source_kind)
        self._opened = _scope(context, source)
        self._picked = self.reference, _identity(_reference(context, source, self.reference, taper=self.taper))
        return context.window_manager.invoke_props_dialog(
            self, width=460, title=_text(*self.caption), confirm_text=_text(*_CONFIRM), translate=False,
        )

    def check(self, context):
        # Capture deliberate picker edits without accepting replacement of a same-name datablock.
        opened = getattr(self, "_opened", None)
        source = _source(context, self.source_kind)
        if opened is not None and source is not None and opened == _scope(context, source):
            if self.reference != self._picked[0]:
                ref = _reference(context, source, self.reference, taper=self.taper)
                self._picked = self.reference, _identity(ref)
        return True

    def _target(self, context):
        source = _source(context, self.source_kind)
        opened = getattr(self, "_opened", None)
        if source is None or (opened is not None and opened != _scope(context, source)):
            if opened is not None:
                return None, None, _SOURCE_CHANGED
            return None, None, ((_CURVE_SOURCE if self.taper else _MESH_SOURCE) if _local(context) else _MODE)
        ref = _reference(context, source, self.reference, taper=self.taper)
        if opened is not None and self._picked != (self.reference, _identity(ref)):
            return source, None, _REFERENCE_CHANGED
        return source, ref, _reference_issue(ref, taper=self.taper)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        source, ref, issue = self._target(context)
        if source is None:
            _label(layout, issue, icon='ERROR')
            return
        _label(layout, (f"Source {source.name}", f"元のオブジェクト {source.name}"))
        layout.prop_search(self, "reference", context.view_layer, "objects", text=_text(*(_TAPER if self.taper else _PATH)),
                           translate=False)
        if self.taper and not self.reference:
            _label(layout, (f"Assigned taper {ref.name}" if ref else "Leave blank to use the assigned taper.",
                            f"設定済みのテーパー {ref.name}" if ref else "空欄なら設定済みのテーパーを使います。"))
        if issue:
            _label(layout, issue, icon='ERROR')
        self.draw_settings(layout, source)

    def execute(self, context):
        handler = getattr(curve_path, self.action, None)
        if not callable(handler):
            self.report({'ERROR'}, _text(*_UNAVAILABLE))
            return {'CANCELLED'}
        source, ref, issue = self._target(context)
        if issue:
            self.report({'ERROR'}, _text(*issue))
            return {'CANCELLED'}
        try:
            report = handler(source, ref, context=context, **self.settings())
        except (ValueError, RuntimeError, ReferenceError) as error:
            reason = getattr(error, _text("reason_en", "reason_ja"), None) or _text(
                "The operation failed. Check the curves and settings.",
                "操作に失敗しました。カーブの形状と設定を確認してください。",
            )
            detail = _diagnostic(getattr(error, "report", None))
            self.report({'ERROR'}, f"{reason} · {detail}" if detail else reason)
            return {'CANCELLED'}
        result = report["object"]
        detail = self.result_detail(report)
        message = _text("Created {name} · {faces:,} mesh faces", "「{name}」を作成しました · メッシュ {faces:,}面")
        severity = {'WARNING'} if not report.get("checks", {}).get("passed", True) else {'INFO'}
        faces = len(result.data.polygons) * report.get("used_count", 1)
        self.report(severity, f'{message.format(name=result.name, faces=faces)} · {detail}')
        return {'FINISHED'}


class OBJECT_OT_deform_mesh_along_curve(_PathAction, bpy.types.Operator):
    bl_idname = "object.deform_mesh_along_curve"
    caption = ("Deform Mesh Along Curve", "メッシュをカーブに沿って変形")
    hint = ("Bend an independent copy of the active mesh along a path.",
            "アクティブなメッシュの独立したコピーを経路に沿って曲げます。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    action = "deform_curve_object"
    source_kind = "MESH"
    taper = False

    reference: _property(StringProperty, _PATH, ("Choose the path for deformation.", "変形に使う経路を選びます。"), maxlen=255)
    axis: _property(EnumProperty, _AXIS, ("Choose the longitudinal axis in path coordinates.", "経路座標での長手方向を選びます。"),
                    items=_AXES, default="x")
    stretch: _property(EnumProperty, _STRETCH, ("Fit the mesh to the full path length.", "メッシュを経路全体の長さに合わせます。"),
                       items=_SWITCHES, default="CURVE")
    bounds: _property(EnumProperty, _BOUNDS, ("Start from the mesh bounds along the axis.", "指定した軸に沿うメッシュの端から配置します。"),
                      items=_SWITCHES, default="CURVE")
    use_radius: _property(BoolProperty, _RADIUS, ("Change width using the path radius.", "経路の半径に合わせて幅を変えます。"),
                          default=True)
    keep_warning_copy: _property(BoolProperty, _PREVIEW,
                                ("Keep failed geometry for inspection.", "検査に落ちた形状を確認用として残します。"),
                                default=False)

    def draw_settings(self, layout, _source_obj):
        for key, label in (("axis", _AXIS), ("stretch", _STRETCH), ("bounds", _BOUNDS),
                           ("use_radius", _RADIUS), ("keep_warning_copy", _PREVIEW)):
            _prop(layout, self, key, label)

    def settings(self):
        return dict(axis=self.axis, stretch=_SWITCH_VALUE[self.stretch], bounds_clamp=_SWITCH_VALUE[self.bounds],
                    use_radius=self.use_radius, require_passed=not self.keep_warning_copy)

    def result_detail(self, report):
        return _deform_details(report["checks"])


class OBJECT_OT_fit_array_to_curve_length(_PathAction, bpy.types.Operator):
    bl_idname = "object.fit_array_to_curve_length"
    caption = ("Fit Array to Curve Length", "経路長に合わせて配列")
    hint = ("Make an editable straight array using the measured path length.",
            "測定した経路長を使い、編集可能な直線配列を作ります。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    action = "fit_curve_object"
    source_kind = "MESH"
    taper = False

    reference: _property(StringProperty, _PATH, ("Choose a curve to measure.", "長さを測る経路を選びます。"), maxlen=255)
    axis: _property(EnumProperty, _AXIS, ("Choose the mesh axis for the array.", "配列する方向を元メッシュの軸で選びます。"),
                    items=_AXES, default="x")
    units: _property(EnumProperty, _UNITS, ("Choose the units for spacing and width.", "間隔と幅の単位を選びます。"),
                     items=tuple(_items(_DISTANCE_UNITS)), default="SCENE")
    step: _property(FloatProperty, _STEP, ("Set the distance between copies.", "隣り合うコピーの間隔を設定します。"),
                    default=1.0, min=0.0, soft_max=1000.0, max=9_999_999.0, precision=6)
    measure_extent: _property(BoolProperty, _AUTO_EXTENT, ("Measure mesh width along the array direction.", "配列方向のメッシュ幅を計測します。"),
                              default=True)
    extent: _property(FloatProperty, _EXTENT, ("Set the width of one piece in the selected units.", "選んだ単位で部品1個の幅を指定します。"),
                      default=1.0, min=0.0, soft_max=1000.0, max=9_999_999.0, precision=6)
    inside_only: _property(BoolProperty, _INSIDE, ("Use only pieces that fit on the open path.", "開いた経路に全体が収まる個数を使います。"),
                           default=False)

    def draw_settings(self, layout, _source_obj):
        for key, label in (("axis", _AXIS), ("units", _UNITS), ("step", _STEP), ("measure_extent", _AUTO_EXTENT)):
            _prop(layout, self, key, label)
        if not self.measure_extent:
            _prop(layout, self, "extent", _EXTENT)
        _prop(layout, self, "inside_only", _INSIDE)
        if self.step <= 0:
            _label(layout, ("Enter a positive spacing.", "間隔には正の値を入力してください。"), icon='ERROR')

    def settings(self):
        if self.step <= 0:
            error = ValueError("Copy spacing must be positive.")
            error.reason_en, error.reason_ja = ("Copy spacing must be positive.", "複製間隔には正の値を指定してください。")
            raise error
        return dict(axis=self.axis, units=self.units, step=self.step, extent=None if self.measure_extent else self.extent,
                    inside_only=self.inside_only)

    def result_detail(self, report):
        return _fit_details(report)


class OBJECT_OT_create_mesh_with_curve_taper(_PathAction, bpy.types.Operator):
    bl_idname = "object.create_mesh_with_curve_taper"
    caption = ("Create Mesh with Curve Taper", "テーパーカーブで幅を変えたメッシュを作成")
    hint = ("Use a separate taper curve and the active curve's round bevel or extrusion.",
            "別のテーパーカーブとアクティブなカーブの丸型ベベルまたは押し出しを使います。")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    action = "taper_curve_object"
    source_kind = "CURVE"
    taper = True

    reference: _property(StringProperty, _TAPER, ("Choose an open curve, or use the assigned taper if blank.",
                                                  "開いたカーブを選びます。空欄なら設定済みのテーパーを使います。"), maxlen=255)
    taper_mode: _property(EnumProperty, _TAPER_MODE, ("Choose how taper combines with the path radius.",
                                                     "テーパーと経路の半径の組み合わせ方を選びます。"),
                          items=tuple(_items(_TAPER_MODES)), default="CURVE")

    def draw_settings(self, layout, source_obj):
        _prop(layout, self, "taper_mode", _TAPER_MODE)
        _label(layout, ("Local X controls progress. Local Y controls width.",
                        "テーパーのローカルXが進行、ローカルYが幅を決めます。"))
        data = source_obj.data
        _label(layout, (f"Bevel {data.bevel_depth:.6g} · Extrusion {data.extrude:.6g}",
                        f"ベベルの深さ {data.bevel_depth:.6g} · 押し出し {data.extrude:.6g}"))
        if data.bevel_depth == 0 and data.extrude == 0:
            _label(layout, ("Set a bevel depth or extrusion on the source curve.",
                            "元のカーブにベベルの深さか押し出し量を設定してください。"), icon='ERROR')

    def settings(self):
        return dict(taper_mode=None if self.taper_mode == "CURVE" else self.taper_mode)

    def result_detail(self, report):
        count = sum(ring["ring_count"] for ring in report["rings"])
        mode = _text(*_TAPER_LABELS[report["taper_mode"]])
        return _text("{count:,} rings · {mode}", "{count:,}リング · {mode}").format(count=count, mode=mode)


def _draw(menu, context, cls):
    if _source(context, cls.source_kind) is not None and callable(getattr(curve_path, cls.action, None)):
        menu.layout.operator_context = 'INVOKE_DEFAULT'
        menu.layout.operator(cls.bl_idname, text=_text(*cls.caption), translate=False)


def draw_transform_menu(menu, context):
    _draw(menu, context, OBJECT_OT_deform_mesh_along_curve)


def draw_object_menu(menu, context):
    _draw(menu, context, OBJECT_OT_fit_array_to_curve_length)


def draw_convert_menu(menu, context):
    _draw(menu, context, OBJECT_OT_create_mesh_with_curve_taper)


_CLASSES = (OBJECT_OT_deform_mesh_along_curve, OBJECT_OT_fit_array_to_curve_length,
            OBJECT_OT_create_mesh_with_curve_taper)
_MENUS = (("VIEW3D_MT_transform_object", draw_transform_menu),
          ("VIEW3D_MT_object", draw_object_menu), ("VIEW3D_MT_object_convert", draw_convert_menu))


def register():
    strings = dict(_TRANSLATIONS)
    strings.update({("Operator", cls.bl_label): cls.caption[1] for cls in _CLASSES})
    bpy.app.translations.register(__name__, {"ja_JP": strings})
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    for menu, draw in _MENUS:
        getattr(bpy.types, menu).append(draw)


def unregister():
    for menu, draw in reversed(_MENUS):
        getattr(bpy.types, menu).remove(draw)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    bpy.app.translations.unregister(__name__)
