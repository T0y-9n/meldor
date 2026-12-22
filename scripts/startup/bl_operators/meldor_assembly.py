# SPDX-License-Identifier: GPL-3.0-or-later
"""Assembly actions for the 3D View menu and sidebar."""

import math
from pathlib import Path
from zipfile import BadZipFile

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

import meldor as pd

from .meldor_mesh_ui import _localized_error

_ERRORS = (ValueError, RuntimeError, OSError, KeyError, IndexError, TypeError,
           AttributeError, ReferenceError, ArithmeticError, BadZipFile)
_BUILTINS = (
    ('HULL', "@hull", "Hull", "船体"),
    ('STATION', "@station", "Station", "ステーション"),
    ('CARGO_POD', "@cargo_pod", "Cargo Pod", "貨物ポッド"),
)
_BUILTIN_IDS = {kind: asset for kind, asset, _, _ in _BUILTINS}
_EXAMPLES = None
_HISTORY_PAGE = 10


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _note(layout, text, icon='NONE'):
    layout.label(text=text, icon=icon, translate=False)


def _require_kernel():
    if not pd.available:
        raise RuntimeError(_text("This build does not include the assembly calculation engine.",
                                 "このビルドには組み立ての計算機能が入っていません。"))


def _selected_group(context):
    obj = context.active_object
    if obj is None or not obj.select_get(view_layer=context.view_layer) or not obj.get(pd.parts.ID):
        raise ValueError(_text("Select a part from an assembly.", "組み立ての部品を選択してください。"))
    return pd.parts.assembly(obj)


def _select_first(context, group):
    first = next(iter(pd.objects(group).values()), None)
    layer = context.view_layer
    if first is None or layer.objects.get(first.name) != first:
        raise ValueError(_text("The first part is unavailable in this view layer.",
                               "先頭の部品はこのビューレイヤーで選択できません。"))
    previous = tuple(context.selected_objects)
    first.select_set(True, view_layer=layer)
    if not first.select_get(view_layer=layer):
        raise ValueError(_text("The first part cannot be selected in the current view.",
                               "先頭の部品は現在のビューで選択できません。"))
    layer.objects.active = first
    for obj in previous:
        if obj != first:
            obj.select_set(False, view_layer=layer)


def _path(filepath, suffix, *, saving=False):
    if not filepath.strip():
        raise ValueError(_text("Choose a file.", "ファイルを指定してください。"))
    path = Path(bpy.path.abspath(filepath))
    if saving and not path.suffix and path.name:
        path = path.with_suffix(suffix)
    if path.suffix.lower() != suffix:
        raise ValueError(_text("Choose a {ext} file.", "{ext} ファイルを指定してください。").format(ext=suffix))
    if saving and (path.exists() or path.is_symlink()):
        raise FileExistsError()
    if not saving and not path.is_file():
        raise ValueError(_text("The selected file could not be found.", "指定されたファイルが見つかりません。"))
    return path


def _example_items(_operator, _context):
    # Keep dynamic enum strings alive after the callback returns.
    global _EXAMPLES
    if _EXAMPLES is None:
        _EXAMPLES = [(key, key, "") for key in pd.examples()]
    return _EXAMPLES


def _preview_edit(group, **options):
    _require_kernel()
    return pd.preview(group, **options)


def _blocked_reason(plan):
    if plan["blocked"]:
        return _text("This change would affect hand-edited parts.",
                     "この変更は手編集した部品に影響するため、適用できません。")
    return None


def _apply_edit(context, group, plan):
    if _selected_group(context) != group:
        raise ValueError(_text("The selected assembly changed. Preview the change again.",
                               "選択中の組み立てが変わりました。もう一度予告を確認してください。"))
    reason = _blocked_reason(plan)
    if reason:
        raise ValueError(reason)
    return pd.apply(group, plan, context=context)


def _preview_lines(plan):
    changes = plan["changes"]
    add, update, remove, keep = (len(changes[key]) for key in ("add", "update", "remove", "keep"))
    return (
        _text("Parts affected: {total}  (+{add} added, {update} updated, {remove} removed)",
              "影響する部品 {total} 件（追加 {add}、更新 {update}、削除 {remove}）"
              ).format(total=add + update + remove, add=add, update=update, remove=remove),
        _text("Unchanged: {keep}   Hand-edited: {modified}   Protected from this change: {blocked}",
              "変更なし {keep} 件、手編集済み {modified} 件、この変更から保護 {blocked} 件"
              ).format(keep=keep, modified=len(plan["modified"]), blocked=len(plan["blocked"])),
    )


def _inspection_lines(result):
    design, actual = result["design"], result["actual"]
    repairs = sum(len(entry["corrections"]) for entry in design["repairs"])
    missing = actual["missing_joints_upper_bound_m"]
    interferences = actual["interference"]
    return (
        _text("Design repairs: {n}   Hand-edited parts: {edited}", "設計の手直し {n} 件、手編集済み {edited} 件"
              ).format(n=repairs, edited=len(result["modified"])),
        _text("Joints: {found}/{declared} confirmed   Unconnected: {loose}",
              "接合 {found}/{declared} 件を確認、孤立部品 {loose} 件"
              ).format(found=actual["contacts"], declared=actual["declared"], loose=len(actual["disconnected"])),
        _text("Interferences: {n}   Self-intersections: {self_hits}   Non-manifold meshes: {manifold}",
              "干渉 {n} 件、自己交差のあるメッシュ {self_hits} 件、非多様体メッシュ {manifold} 件"
              ).format(n=len(interferences), self_hits=len(actual["self_intersections"]),
                       manifold=len(actual["non_manifold"])),
        _text("Polygons (triangles): {actual:,} evaluated, {design:,} in the design",
              "ポリゴン（三角形換算） 実形状 {actual:,}、設計 {design:,}"
              ).format(actual=actual["triangles"], design=design["triangles"]),
        *(_text("Open joint: {a} / {b}", "外れている接合 {a} / {b}").format(a=a, b=b)
          for a, b, *_ in missing[:4]),
        *(_text("Interference: {a} / {b}", "干渉している部品 {a} / {b}").format(a=a, b=b)
          for a, b, *_ in interferences[:4]),
    )


_DIMENSION_CONTEXT = "Assembly Dimensions"
_DIMENSION_TEXT = {
    "Hull Length": "船体の全長",
    "Uniform Scale": "一様倍率",
    "Design Dimension": "設計の寸法項目",
    "Change the hull length in metres": "船体の全長をメートル単位で指定します。",
    "Multiply the current size uniformly": "現在の大きさに全方向で同じ倍率を掛けます。",
    "Change a numeric field in the design": "設計内の寸法項目を指定し、数値を変更します。",
    "Length": "全長",
    "Scale": "倍率",
    "Field Path": "項目のパス",
    "New Value": "変更後の値",
    "Overall hull length": "船体の端から端までの長さです。",
    "Multiplier relative to the current size": "現在の大きさに対する倍率です。1で元の大きさを保ちます。",
    "Path to a numeric field in the design": "変更する設計項目のパスです。例は station.scale です。",
    "New numeric value for the selected field": "指定した設計項目に設定する数値です。",
}
_ASSEMBLY_ERRORS = {
    "Assembly history is full. Save a design and start a new assembly":
        "履歴が上限に達しました。設計を保存し、新しい組み立てを始めてください。",
    "Incorrect assembly state": "組み立ての状態を読み取れません。元の設計を確認してください。",
    "A part was duplicated or replaced outside the design": "設計の外で複製または置換された部品があります。",
    "A part must refer to exactly one assembly": "部品は1つの組み立てにだけ属する必要があります。",
    "Return to Object Mode before checking a design": "設計を確認するにはオブジェクトモードへ戻ってください。",
    "Return to Object Mode to update an assembly": "組み立てを更新するにはオブジェクトモードへ戻ってください。",
    "A local scene is required": "ローカルのシーンで実行してください。",
    "Designs use metres. Use a scene with unit scale 1.0":
        "設計の長さはメートル単位です。単位の倍率が1.0のシーンを使ってください。",
    "Edit this assembly in its local source scene": "この組み立ては元のローカルシーンで編集してください。",
    "The assembly changed after the preview": "予告の後で組み立てが変わりました。予告をやり直してください。",
    "The design did not place any parts": "この設計から配置できる部品がありませんでした。",
    "Too many objects for one assembly": "1つの組み立てで扱えるオブジェクト数を超えています。",
}
_ASSEMBLY_PART_ERRORS = {
    "Missing assembly part: ": "組み立てに含まれる部品が見つかりません",
    "Hand-edited part protected: ": "手編集した部品を保護しました",
    "Externally referenced part protected: ": "外部から参照されている部品を保護しました",
}


def _assembly_error(exc, fallback):
    detail = str(exc)
    if detail.startswith("Select a ") and detail.endswith(" assembly"):
        return _text("Select an assembly.", "組み立てを選択してください。")
    if detail.startswith("Damaged or unsupported ") and detail.endswith(" assembly. The original was kept"):
        return _text("The assembly is damaged or unsupported. The original was kept.",
                     "組み立てが破損しているか、対応していない形式です。元の組み立ては保持しました。")
    _subject, repair, name = detail.partition(" had to repair ")
    if repair:
        return _text("Part geometry needed repair ({name}).",
                     "形状の修正が必要な部品があります（{name}）。").format(name=name)
    if bpy.app.translations.locale.startswith("ja"):
        if isinstance(exc, BadZipFile):
            return "プロジェクトのファイルを読み取れません。保存形式とファイルの状態を確認してください。"
        for prefix, message in _ASSEMBLY_PART_ERRORS.items():
            if detail.startswith(prefix):
                return f"{message}（{detail[len(prefix):]}）。"
    return _localized_error(exc, fallback, _ASSEMBLY_ERRORS)


class _Action:
    @classmethod
    def description(cls, _context, _properties):
        return _text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if context.mode == 'OBJECT' and context.scene and not context.scene.library:
            return True
        cls.poll_message_set(_text("Use Object Mode in a local scene.",
                                   "ローカルのシーンでオブジェクトモードに切り替えてください。"))
        return False

    def _failed(self, exc):
        if isinstance(exc, FileExistsError):
            message = _text("A file already exists there. Choose a new name.",
                            "同じ名前のファイルがあります。別の名前を指定してください。")
        elif isinstance(exc, OSError):
            message = _text("File access failed: " + str(exc.strerror or exc),
                            _localized_error(exc, ("", "ファイルを操作できませんでした。")))
        else:
            message = _assembly_error(exc, ("The operation could not be completed.",
                                            "操作を完了できませんでした。選択中の組み立てと設定を確認してください。"))
        self.report({'ERROR'}, message)
        return {'CANCELLED'}

    def _added(self, context, group):
        try:
            _select_first(context, group)
        except _ERRORS as exc:
            self.report({'WARNING'}, _assembly_error(exc, (
                "The created assembly could not be selected.", "作成した組み立てを選択できませんでした。",
            )))
        return {'FINISHED'}


class OBJECT_OT_meldor_assembly_add(_Action, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_add"
    caption = ("Add Built-in Assembly", "組み込みの組み立てを追加")
    bl_label = caption[0]
    hint = ("Add a new assembly from a built-in design.", "組み込みの設計から組み立てを追加します。")
    bl_options = {'UNDO'}

    asset: EnumProperty(name="Design", items=tuple((kind, key, "") for kind, key, _, _ in _BUILTINS),
                        default='HULL')

    def execute(self, context):
        try:
            _require_kernel()
            group = pd.create(_BUILTIN_IDS[self.asset], context=context)
        except _ERRORS as exc:
            return self._failed(exc)
        return self._added(context, group)


class OBJECT_OT_meldor_assembly_example(_Action, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_example"
    caption = ("Add Assembly Example", "組み立ての作例を追加")
    bl_label = caption[0]
    hint = ("Search the bundled examples by design name.", "収録作例を設計名で検索して追加します。")
    bl_property = "example"
    bl_options = {'UNDO'}

    example: EnumProperty(name="Example", items=_example_items)

    def invoke(self, context, _event):
        try:
            _require_kernel()
            if not _example_items(self, context):
                raise ValueError(_text("No examples are available.", "収録作例が見つかりません。"))
        except _ERRORS as exc:
            return self._failed(exc)
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            _require_kernel()
            if self.example not in {entry[0] for entry in _example_items(self, context)}:
                raise ValueError(_text("Choose a bundled example.", "収録作例を指定してください。"))
            group = pd.create(self.example, context=context)
        except _ERRORS as exc:
            return self._failed(exc)
        return self._added(context, group)


class OBJECT_OT_meldor_assembly_import(_Action, bpy.types.Operator, ImportHelper):
    bl_idname = "object.meldor_assembly_import"
    caption = ("Add Assembly from .pma", ".pma から組み立てを追加")
    bl_label = caption[0]
    hint = ("Generate an assembly from a saved design.", "保存された設計から組み立てを生成します。")
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default="*.pma", options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            _require_kernel()
            group = pd.create(_path(self.filepath, ".pma"), context=context)
        except _ERRORS as exc:
            return self._failed(exc)
        return self._added(context, group)


class OBJECT_OT_meldor_assembly_resize(_Action, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_resize"
    caption = ("Resize Assembly", "組み立ての寸法を変更")
    bl_label = caption[0]
    hint = ("Preview affected and protected parts before applying a dimension change.",
            "寸法を変える前に、影響する部品と保護される部品を確認します。")
    bl_options = {'UNDO'}

    dimension: EnumProperty(items=(
        ('LENGTH', "Hull Length", "Change the hull length in metres"),
        ('SCALE', "Uniform Scale", "Multiply the current size uniformly"),
        ('FIELD', "Design Dimension", "Change a numeric field in the design"),
    ), translation_context=_DIMENSION_CONTEXT, default='SCALE', options={'SKIP_SAVE'})
    length: FloatProperty(name="Length", description="Overall hull length",
                          translation_context=_DIMENSION_CONTEXT, subtype='DISTANCE',
                          default=1.0, min=0.000001, precision=5, options={'SKIP_SAVE'})
    scale: FloatProperty(name="Scale", description="Multiplier relative to the current size",
                         translation_context=_DIMENSION_CONTEXT, default=1.0, min=0.000001,
                         precision=5, options={'SKIP_SAVE'})
    field: StringProperty(name="Field Path", description="Path to a numeric field in the design",
                          translation_context=_DIMENSION_CONTEXT, maxlen=200, options={'SKIP_SAVE'})
    value: FloatProperty(name="New Value", description="New numeric value for the selected field",
                         translation_context=_DIMENSION_CONTEXT, precision=6, options={'SKIP_SAVE'})

    def _options(self):
        if self.dimension == 'LENGTH':
            return {"length": self.length}
        if self.dimension == 'SCALE':
            return {"scale": self.scale}
        field = self.field.strip()
        if not field or not math.isfinite(self.value):
            raise ValueError(_text("Enter a design field path and a finite value.",
                                   "設計項目のパスと有限の数値を入力してください。"))
        return {"dimensions": {field: self.value}}

    def _refresh(self):
        self._preview_error = None
        try:
            options = self._options()
            if options != self._requested:
                self._proposal = None
                self._requested = options
                self._proposal = _preview_edit(self._group, **options)
        except _ERRORS as exc:
            self._requested = None
            self._proposal = None
            self._preview_error = _assembly_error(exc, (
                "Preview unavailable.", "寸法変更の予告を計算できません。元の設計と入力値を確認してください。",
            ))

    def invoke(self, context, _event):
        try:
            _require_kernel()
            self._group = _selected_group(context)
            design = pd.design(self._group)
            hulls = design.get("hulls", ())
            if len(hulls) == 1 and len(hulls[0]["sections"]) >= 2:
                sections = hulls[0]["sections"]
                if not self.properties.is_property_set("length"):
                    self.length = sections[-1]["x"] - sections[0]["x"]
                if not self.properties.is_property_set("dimension"):
                    self.dimension = 'LENGTH'
        except _ERRORS as exc:
            return self._failed(exc)
        self._requested = self._proposal = None
        self._refresh()
        return context.window_manager.invoke_props_dialog(
            self, width=560, title=_text(*self.caption), confirm_text=_text("Apply", "適用"), translate=False)

    def check(self, _context):
        self._refresh()
        return True

    def draw(self, _context):
        layout = self.layout
        row = layout.row(align=True)
        for kind, en, ja in (('LENGTH', "Hull Length", "船体の全長"),
                             ('SCALE', "Uniform Scale", "一様倍率"),
                             ('FIELD', "Design Dimension", "設計の寸法項目")):
            row.prop_enum(self, "dimension", kind, text=_text(en, ja), translate=False)
        if self.dimension == 'LENGTH':
            layout.prop(self, "length", text=_text("Length", "全長"), translate=False)
        elif self.dimension == 'SCALE':
            layout.prop(self, "scale", text=_text("Multiplier", "倍率"), translate=False)
        else:
            layout.prop(self, "field", text=_text("Field Path", "項目のパス"), translate=False)
            layout.prop(self, "value", text=_text("New Value", "変更後の値"), translate=False)
            _note(layout, _text("Example: station.scale", "入力例 station.scale"))
        box = layout.box()
        if self._preview_error:
            _note(box, _text("Preview unavailable", "変更の予告を計算できません"), 'ERROR')
            _note(box, self._preview_error)
        elif self._proposal is not None:
            for line in _preview_lines(self._proposal):
                _note(box, line)
            reason = _blocked_reason(self._proposal)
            if reason:
                _note(box, reason, 'ERROR')

    def execute(self, context):
        try:
            if getattr(self, "_proposal", None) is None or self._options() != self._requested:
                raise ValueError(getattr(self, "_preview_error", None) or _text(
                    "Preview the dimension change first.", "先に寸法変更の予告を確認してください。"))
            _apply_edit(context, self._group, self._proposal)
        except _ERRORS as exc:
            return self._failed(exc)
        return {'FINISHED'}


class OBJECT_OT_meldor_assembly_inspect(_Action, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_inspect"
    caption = ("Inspect Assembly", "組み立てを検査")
    bl_label = caption[0]
    hint = ("Check design repairs, joints, interferences and evaluated polygon counts.",
            "設計の手直し、接合、干渉、実形状のポリゴン数を確認します。")

    def _measure(self, context):
        try:
            _require_kernel()
            result = pd.inspect(_selected_group(context), context=context)
            self._lines = _inspection_lines(result)
            self._valid = result["actual"]["valid"] and result["design"]["valid"]
        except _ERRORS as exc:
            self._lines = (_assembly_error(exc, ("The calculation did not return a result.",
                                                "計算結果を取得できませんでした。元の設計を確認してください。")),)
            self._valid = False
            return False
        return True

    def invoke(self, context, _event):
        self._measured = self._measure(context)
        return context.window_manager.invoke_props_dialog(
            self, width=560, title=_text(*self.caption), confirm_text=_text("Close", "閉じる"), translate=False)

    def draw(self, _context):
        if not self._measured:
            _note(self.layout, _text("Inspection unavailable", "検査できませんでした"), 'ERROR')
        elif not self._valid:
            _note(self.layout, _text("The inspection found issues.", "検査で問題が見つかりました。"), 'ERROR')
        for line in self._lines:
            _note(self.layout, line)

    def execute(self, context):
        measured = getattr(self, "_measured", None)
        if measured is False:
            return {'CANCELLED'}
        if measured is None:
            if not self._measure(context):
                return self._failed(ValueError(self._lines[0]))
            self.report({'INFO'} if self._valid else {'WARNING'}, "  |  ".join(self._lines[:4]))
        return {'FINISHED'}


def _step_line(step):
    action = step["action"]
    kind = action.get("type")
    labels = {
        "create": ("Created", "作成"),
        "resize": ("Dimensions changed", "寸法変更"),
        "edit": ("Edited", "編集"),
        "replace": ("Design replaced", "設計差し替え"),
        "fit": ("Joint adjusted", "接合調整"),
    }
    triangles = step.get("triangles")
    line = f'{step["step"] + 1}. {_text(*labels.get(kind, ("Revision", "改訂")))}'
    if kind == "resize":
        options = action["options"]
        if "length" in options:
            line += _text("  length {n:g} m", "  全長 {n:g} m").format(n=options["length"])
        elif "scale" in options:
            line += _text("  ×{n:g}", "  倍率 {n:g}").format(n=options["scale"])
        elif options.get("dimensions"):
            field, value = next(iter(options["dimensions"].items()))
            line += f"  {field} = {value:g}"
    if triangles is not None:
        line += "  " + _text("{n:,} triangles", "三角形 {n:,}").format(n=triangles)
    return line


class OBJECT_OT_meldor_assembly_history(_Action, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_history"
    caption = ("Show Assembly History", "組み立ての履歴を表示")
    bl_label = caption[0]
    hint = ("See saved revisions and the current position in this assembly.",
            "この組み立ての履歴と現在の位置を表示します。")

    page: IntProperty(default=1, min=1, options={'SKIP_SAVE'})

    def invoke(self, context, _event):
        try:
            self._history = pd.history(_selected_group(context))
        except _ERRORS as exc:
            return self._failed(exc)
        self.page = self._history["current"] // _HISTORY_PAGE + 1
        return context.window_manager.invoke_props_dialog(
            self, width=430, title=_text(*self.caption), confirm_text=_text("Close", "閉じる"), translate=False)

    def check(self, _context):
        maximum = (len(self._history["steps"]) - 1) // _HISTORY_PAGE + 1
        self.page = min(self.page, maximum)
        return True

    def draw(self, _context):
        history = self._history
        steps = history["steps"]
        _note(self.layout, _text("Current revision: {i} of {total}", "現在の版 {i} / 全 {total} 版"
                                ).format(i=history["current"] + 1, total=len(steps)))
        if len(steps) > _HISTORY_PAGE:
            self.layout.prop(self, "page", text=_text("Page", "ページ"), translate=False)
        start = (self.page - 1) * _HISTORY_PAGE
        for step in steps[start:start + _HISTORY_PAGE]:
            _note(self.layout, _step_line(step), 'CHECKMARK' if step["step"] == history["current"] else 'NONE')

    def execute(self, context):
        if not hasattr(self, "_history"):
            try:
                history = pd.history(_selected_group(context))
            except _ERRORS as exc:
                return self._failed(exc)
            self.report({'INFO'}, _step_line(history["steps"][history["current"]]))
        return {'FINISHED'}


class _MoveHistory(_Action):
    def execute(self, context):
        try:
            group = _selected_group(context)
            history = pd.history(group)
            target = history["current"] + self.offset
            if not 0 <= target < len(history["steps"]):
                raise ValueError(_text("There is no revision in that direction.",
                                       "その方向に移動できる履歴はありません。"))
            _apply_edit(context, group, _preview_edit(group, step=target))
        except _ERRORS as exc:
            return self._failed(exc)
        return {'FINISHED'}


class OBJECT_OT_meldor_assembly_back(_MoveHistory, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_back"
    caption = ("Previous Assembly Revision", "組み立ての履歴を戻す")
    bl_label = caption[0]
    hint = ("Restore the previous revision of the selected assembly.",
            "選択中の組み立てを一つ前の履歴に戻します。")
    bl_options = {'UNDO'}
    offset = -1


class OBJECT_OT_meldor_assembly_forward(_MoveHistory, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_forward"
    caption = ("Next Assembly Revision", "組み立ての履歴を一つ進める")
    bl_label = caption[0]
    hint = ("Restore the next revision after moving back in the assembly history.",
            "履歴を戻した組み立てを一つ先の履歴に進めます。")
    bl_options = {'UNDO'}
    offset = 1


class _SaveFile(_Action, ImportHelper):
    def invoke(self, context, event):
        try:
            self._group = _selected_group(context)
            if not self.filepath:
                self.filepath = "Assembly" + self.filename_ext
        except _ERRORS as exc:
            return self._failed(exc)
        return ImportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            group = _selected_group(context)
            if getattr(self, "_group", group) != group:
                raise ValueError(_text("The selected assembly changed. Choose the save command again.",
                                       "選択中の組み立てが変わりました。保存をやり直してください。"))
            path = _path(self.filepath, self.filename_ext, saving=True)
            if self.filename_ext == ".pma":
                pd.save_design(group, path)
            else:
                pd.save(group, path, context=context)
        except _ERRORS as exc:
            return self._failed(exc)
        self.report({'INFO'}, _text("Assembly saved.", "組み立てを保存しました。"))
        return {'FINISHED'}


class OBJECT_OT_meldor_assembly_save_design(_SaveFile, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_save_design"
    caption = ("Save Assembly Design (.pma)", "組み立ての設計を保存 (.pma)")
    bl_label = caption[0]
    hint = ("Save the current design to a new .pma file.", "現在の設計を新しい .pma ファイルに保存します。")
    filename_ext = ".pma"

    filter_glob: StringProperty(default="*.pma", options={'HIDDEN', 'SKIP_SAVE'})


class OBJECT_OT_meldor_assembly_save_project(_SaveFile, bpy.types.Operator):
    bl_idname = "object.meldor_assembly_save_project"
    caption = ("Save Assembly Project (.pmz)", "組み立てのプロジェクトを保存 (.pmz)")
    bl_label = caption[0]
    hint = ("Save the assembly project to a new .pmz file.", "組み立てのプロジェクトを新しい .pmz ファイルに保存します。")
    filename_ext = ".pmz"

    filter_glob: StringProperty(default="*.pmz", options={'HIDDEN', 'SKIP_SAVE'})


class OBJECT_OT_meldor_assembly_open_project(_Action, bpy.types.Operator, ImportHelper):
    bl_idname = "object.meldor_assembly_open_project"
    caption = ("Open Assembly Project (.pmz)", "組み立てのプロジェクトを開く (.pmz)")
    bl_label = caption[0]
    hint = ("Open a project as an additional assembly in the current scene.",
            "プロジェクトを現在のシーンに別の組み立てとして開きます。")
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default="*.pmz", options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            _require_kernel()
            group = pd.open_project(_path(self.filepath, ".pmz"), context=context)
        except _ERRORS as exc:
            return self._failed(exc)
        return self._added(context, group)


def _button(layout, operator, icon='NONE'):
    return layout.operator(operator.bl_idname, text=_text(*operator.caption), translate=False, icon=icon)


def _draw_add(layout):
    for kind, _key, en, ja in _BUILTINS:
        layout.operator(OBJECT_OT_meldor_assembly_add.bl_idname,
                        text=_text(en, ja), translate=False).asset = kind
    _button(layout, OBJECT_OT_meldor_assembly_example)
    _button(layout, OBJECT_OT_meldor_assembly_import)
    _button(layout, OBJECT_OT_meldor_assembly_open_project)


def _draw_actions(layout):
    if hasattr(bpy.types, "VIEW3D_OT_meldor_review"):
        layout.operator("view3d.meldor_review", text=_text("Compare Assembly", "組み立てを比較"),
                        translate=False, icon='MOD_MIRROR')
    _button(layout, OBJECT_OT_meldor_assembly_resize)
    _button(layout, OBJECT_OT_meldor_assembly_inspect)
    _button(layout, OBJECT_OT_meldor_assembly_history)
    _button(layout, OBJECT_OT_meldor_assembly_back)
    _button(layout, OBJECT_OT_meldor_assembly_forward)
    _button(layout, OBJECT_OT_meldor_assembly_save_design)
    _button(layout, OBJECT_OT_meldor_assembly_save_project)


class VIEW3D_MT_meldor_assembly_add(bpy.types.Menu):
    bl_label = "Assembly"

    def draw(self, _context):
        self.layout.operator_context = 'INVOKE_REGION_WIN'
        _draw_add(self.layout)


class VIEW3D_MT_meldor_assembly(bpy.types.Menu):
    bl_label = "Assembly"

    def draw(self, _context):
        self.layout.operator_context = 'INVOKE_REGION_WIN'
        _draw_actions(self.layout)

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("*", "Assembly"): "組み立て",
            **{(_DIMENSION_CONTEXT, en): ja for en, ja in _DIMENSION_TEXT.items()},
            **{("Operator", op.bl_label): op.caption[1] for op in classes if hasattr(op, "caption")},
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


def _has_selected_assembly(context):
    if context.mode != 'OBJECT' or not context.scene or context.scene.library:
        return False
    obj = context.active_object
    return bool(obj is not None and obj.type == 'MESH' and obj.select_get(view_layer=context.view_layer)
                and obj.get(pd.parts.ID) and any(pd.parts.KEY in group for group in obj.users_collection))


def draw_add_menu(self, context):
    """Draw the assembly entry from the standard Add menu."""
    if context.mode == 'OBJECT' and context.scene and not context.scene.library:
        self.layout.menu(VIEW3D_MT_meldor_assembly_add.__name__)


def draw_menu(self, context):
    """Draw the assembly actions entry from the standard Object menu."""
    if _has_selected_assembly(context):
        self.layout.menu(VIEW3D_MT_meldor_assembly.__name__)


class VIEW3D_PT_meldor_assembly(bpy.types.Panel):
    bl_label = "Assembly"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Item"

    @classmethod
    def poll(cls, context):
        return _has_selected_assembly(context)

    def draw(self, context):
        layout = self.layout
        try:
            group = _selected_group(context)
        except _ERRORS as exc:
            _note(layout, _assembly_error(exc, ("Select an assembly part.",
                                               "組み立ての部品を選択してください。")), 'INFO')
            return
        _note(layout, group.name, 'OUTLINER_COLLECTION')
        layout.menu(VIEW3D_MT_meldor_assembly.__name__)


classes = (
    OBJECT_OT_meldor_assembly_add,
    OBJECT_OT_meldor_assembly_example,
    OBJECT_OT_meldor_assembly_import,
    OBJECT_OT_meldor_assembly_resize,
    OBJECT_OT_meldor_assembly_inspect,
    OBJECT_OT_meldor_assembly_history,
    OBJECT_OT_meldor_assembly_back,
    OBJECT_OT_meldor_assembly_forward,
    OBJECT_OT_meldor_assembly_save_design,
    OBJECT_OT_meldor_assembly_save_project,
    OBJECT_OT_meldor_assembly_open_project,
    VIEW3D_MT_meldor_assembly_add,
    VIEW3D_MT_meldor_assembly,
    VIEW3D_PT_meldor_assembly,
)
