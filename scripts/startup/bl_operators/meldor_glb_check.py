# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only GLB validation and a paged report in the current window."""

from itertools import chain, islice
import json
import os
from pathlib import Path
import stat

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

import meldor as m

from .meldor_mesh_ui import available, text


_CONTEXT = "Meldor GLB Check"
_TITLE = ("Meldor Check GLB", "Meldor GLBを読み戻して検査")
_DETAILS = ("Meldor GLB Check Results", "Meldor GLB検査結果")
_UNAVAILABLE = ("The GLB validator is unavailable in this build.", "このビルドではGLB検査を利用できません。")
_SCOPE = (
    ("Images are checked by header.", "画像はヘッダーを検査します。"),
    ("External resources, animation and runtime rendering are outside this check.",
     "外部資源の内容、アニメーション、実行時の描画は対象外です。"),
)
_SCOPES = (
    ('PARTS', "Inspect Each Part", "部品別に検査", "Inspect every mesh node independently",
     "すべてのメッシュノードを個別に検査します。"),
    ('NAMED', "Named Nodes", "ノード名を指定", "Inspect one mesh or compare an explicit LOD list",
     "1つのメッシュを検査するか、明示したLODの一覧を比較します。"),
    ('FILE_ORDER', "LOD in File Order", "ファイル順をLODとして比較",
     "Treat every mesh node as a level of one LOD model",
     "ファイル内のすべてのメッシュノードを1つのモデルのLODとして扱います。"),
)
_TABS = (
    ('ISSUES', "Diagnostics", "診断", "Show issues and checks that did not complete", "問題と未確認の項目を表示します。"),
    ('NODES', "Geometry", "形状", "Show metrics grouped by node", "ノードごとに形状の計測値を表示します。"),
    ('MATERIALS', "Materials", "材質", "Show material names by node", "ノードごとに材質名を表示します。"),
)
_FIELDS = {
    "scope": ("Inspection Mode", "検査方法", "Choose part inspection or how to specify LOD levels",
              "部品別の検査か、距離別モデル（LOD）の指定方法を選びます。"),
    "level_names": ("Node Names", "ノード名", "Enter one exact name or a JSON array ordered from the original",
                    "正確なノード名を1つ入力するか、原形を先頭にした名前のJSON配列を入力します。"),
    "max_mib": ("File Limit (MiB)", "ファイル上限（MiB）", "Reject files above this limit before reading",
                "この大きさを超えるファイルは読み取る前に拒否します。"),
    "tolerance": ("Bounds Tolerance (m)", "箱と中心の許容差（m）", "Tolerance for bounds and centres in metres",
                  "箱と中心の比較に使うメートル単位の許容差です。"),
    "use_design": ("Compare Design Bounds", "設計の箱と比較", "Supply the original Z-up bounds in metres",
                   "設計の箱をZが上の座標系で、メートル単位で指定します。"),
    "design_min": ("Design Minimum XYZ", "設計の最小XYZ", "Minimum design coordinates in metres",
                   "設計の最小座標をメートル単位で指定します。"),
    "design_max": ("Design Maximum XYZ", "設計の最大XYZ", "Maximum design coordinates in metres",
                   "設計の最大座標をメートル単位で指定します。"),
    "check_tangents": ("Compare Tangents", "接線を比較", "Compare tangent space with MikkTSpace",
                       "接線空間をMikkTSpaceと比較します。"),
    "unit_tolerance": ("Normal and Tangent Length Tolerance", "法線・接線の長さの許容差",
                       "Maximum difference from unit length", "長さ1からのずれの許容差です。"),
    "tangent_limit_deg": ("Tangent Angle Limit (°)", "接線角度の上限（度）", "Maximum tangent angle difference in degrees",
                          "接線方向の差を度単位で制限します。"),
    "outline_px": ("Outline Resolution", "輪郭の解像度", "Pixels per side of each orthogonal view",
                   "正投影の各ビューの1辺の画素数です。"),
    "outline_limit": ("Outline Difference Limit", "輪郭差の上限", "Maximum ratio to original pixels. Zero reports values only",
                      "基準の画素数に対する輪郭差の上限です。0では数値の報告だけを行います。"),
    "outline_work": ("Outline Work Limit", "輪郭の作業上限", "Maximum outline raster work",
                     "輪郭の画素走査に使う作業量の上限です。"),
    "max_json_values": ("JSON Value Limit", "JSONの値の上限", "Maximum number of JSON values", "JSONの値の最大数です。"),
    "max_vertices": ("Expanded Vertex Limit", "展開後の頂点上限", "Maximum vertex count after node expansion",
                     "ノード展開後の頂点の最大数です。"),
    "max_triangles": ("Expanded Triangle Limit", "展開後の三角形上限", "Maximum triangle count after node expansion",
                      "ノード展開後の三角形の最大数です。"),
    "advanced": ("Advanced Checks", "検査の詳細設定", "Show design bounds and check limits", "設計の箱と検査の上限を表示します。"),
    "tab": ("Report Section", "結果の表示項目", "Choose a result section", "表示する結果の項目を選びます。"),
    "page": ("Page", "ページ", "Select a page of the report", "結果のページを選びます。"),
}
_OPTION_NAMES = ("outline_px", "outline_limit", "unit_tolerance", "tangent_limit_deg",
                 "check_tangents", "outline_work", "max_json_values", "max_vertices", "max_triangles")
_STATES = {
    "done": ("Passed Requested Checks", "指定した検査に合格"),
    "problems": ("Problems Found", "問題あり"),
    "unchecked": ("Checks Incomplete", "未確認あり"),
    "invalid": ("Unable to Read GLB", "GLB読み取り不成立"),
}
_MIB = 1024 * 1024
_PAGE_SIZE = 10
_last_report = None


class _InputError(ValueError):
    pass


def _prop(key, factory, **options):
    en, _ja, tip, _tip_ja = _FIELDS[key]
    return factory(name=en, description=tip, translation_context=_CONTEXT, **options)


def _items(entries):
    return [(key, en, hint) for key, en, _ja, hint, _hint_ja in entries]


def _label(layout, operator, key):
    layout.prop(operator, key, text=text(*_FIELDS[key][:2]), translate=False)


def _names(scope, value):
    if scope == 'FILE_ORDER':
        return ()
    message = text("Enter one node name or a JSON array of 1–128 distinct node names.",
                   "ノード名を1つ、または異なる1〜128件のノード名をJSON配列で入力してください。")
    if not value.strip() or len(value) > 800_000:
        raise _InputError(message)
    try:
        names = json.loads(value) if value.lstrip().startswith("[") else [value]
        if (type(names) is not list or not 1 <= len(names) <= 128
                or any(type(name) is not str or not 1 <= len(name.encode("utf-8")) <= 1024
                       for name in names) or len(set(names)) != len(names)):
            raise _InputError(message)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise _InputError(message) from exc
    return tuple(names)


def _check_file(metadata, limit):
    if not stat.S_ISREG(metadata.st_mode):
        raise _InputError(text("Choose a regular GLB file.", "通常のGLBファイルを選んでください。"))
    if metadata.st_size > limit:
        raise _InputError(text("The file exceeds the {limit:,}-byte limit.",
                               "ファイルが読み取り上限の{limit:,}バイトを超えています。").format(limit=limit))


def _read_file(path, limit):
    if path.suffix.lower() != ".glb":
        raise _InputError(text("Choose a .glb file.", ".glbファイルを選んでください。"))
    _check_file(path.stat(), limit)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        _check_file(before, limit)
        data = stream.read(min(before.st_size + 1, limit + 1))
        after = os.fstat(stream.fileno())
    _check_file(after, limit)
    if len(data) != before.st_size or after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns:
        raise _InputError(text("The file changed while reading. Select it again.",
                               "読み取り中にファイルが変わりました。選び直してください。"))
    return data


def _safe_name(value):
    cleaned = "".join(ch if ch.isprintable() else " " for ch in value)
    return cleaned if len(cleaned) <= 72 else cleaned[:71] + "…"


def _node(level):
    name = _safe_name(level["name"]) or text("Unnamed", "名前なし")
    index = level["node"]
    return f"{name}  #{index}" if index is not None else name


def _reason(record):
    return text(record["en"], record["ja"])


def _summary(result):
    complete = result["complete"]
    problems, unread = len(result["problems"]), len(result["unread"])
    label = text(*_STATES[result["status"]])
    if not complete and result["status"] == "problems":
        label += text(" · Checks Incomplete", " · 未確認あり")
    return text("{label} · {problems} problem entries · {unread} unread categories",
                "{label} · 問題 {problems} 件 · 未読 {unread} 種").format(
                    label=label, problems=problems, unread=unread)


def _issues(result, compare, used_design):
    if result["read_reason"] is not None:
        yield (_reason(result["read_reason"]),
               text("Read code {code}, location {at}", "読取番号 {code}、位置 {at}").format(
                   code=result["read_error"], at=result["read_at"]))
        return
    for item in result["problems"]:
        index = item["level"]
        where = text("File", "ファイル全体") if index is None else _node(result["levels"][index])
        yield (text("Problem · {where} · {count:,}", "問題 · {where} · {count:,}件").format(
               where=where, count=item["count"]), _reason(item["reason"]))
    for level in result["levels"]:
        for group in level["collapsed_uv"]:
            name = _safe_name(group["material_name"]) or text("Unnamed material", "材質名なし")
            yield (_node(level) + " · " + name,
                   text("UV {uv} · Primitive {primitive} · First triangle {first_triangle} · {count:,} collapsed",
                        "UV {uv} · プリミティブ {primitive} · 最初の三角形 {first_triangle} · つぶれ {count:,}面"
                        ).format(**group))
    for item in result["unread"]:
        yield (text("Unchecked · {count:,}", "未確認 · {count:,}件").format(count=item["count"]),
               _reason(item["reason"]))
    if result["outline_reason"] is not None and compare:
        yield (text("Outline Comparison Incomplete", "輪郭比較は未完了"), _reason(result["outline_reason"]))
    if not compare:
        yield (text("LOD Comparison Not Requested", "LOD比較は指定なし"),)
    if not result["check_tangents"]:
        yield (text("MikkTSpace Comparison Disabled", "MikkTSpaceとの比較は無効"),)
    if not used_design:
        yield (text("Design Bounds Not Supplied", "設計の箱は指定なし"),)


def _number(value):
    return text("Unmeasured", "未計測") if value is None else format(value, ".6g")


def _geometry(result, compare):
    for level in result["levels"]:
        lo, hi = level["min"], level["max"]
        rows = [_node(level),
                text("Triangles {t:,} · Vertices {v:,} · UV sets {u}",
                     "三角形 {t:,} · 頂点 {v:,} · UVセット {u}").format(
                         t=level["triangles"], v=level["vertices"], u=level["uv_sets"]),
                text("Duplicates {d:,} · Zero area {z:,} · UV outside {u:,} · Invalid normals {n:,}",
                     "重複 {d:,} · 面積ゼロ {z:,} · UV範囲外 {u:,} · 法線不正 {n:,}").format(
                         d=level["duplicates"], z=level["zero_area"], u=level["uv_outside"], n=level["normals_bad"]),
                text("Tangents checked {c:,} · Invalid signs {w:,} · Non-unit {u:,} · Sign differs {s:,}",
                     "接線比較 {c:,} · 符号不正 {w:,} · 長さ不正 {u:,} · 符号差 {s:,}").format(
                         c=level["tangent_checked"], w=level["tangents_bad_w"],
                         u=level["tangents_not_unit"], s=level["tangent_sign_differs"])]
        if lo is not None:
            a, b = (" ".join(map(_number, point)) for point in (lo, hi))
            rows.append(text("glTF world bounds (m)  {a} → {b}", "glTF世界座標の箱（m）  {a} → {b}").format(a=a, b=b))
        rows.append(text("Tangent maximum (°) {t}", "接線の最大差（度） {t}").format(
            t=_number(level["tangent_max_deg"])))
        if compare:
            if level["size_delta"] is not None:
                for key, caption in (("size_delta", text("Size", "寸法差")),
                                     ("center_delta", text("Center", "中心のずれ"))):
                    values = " / ".join(format(x * 1000.0, "+.5g") for x in level[key])
                    rows.append(f"{caption} · glTF XYZ (mm)  {values}")
            rows.append(text("Outline by axis {o}", "軸ごとの輪郭差 {o}").format(
                o=" / ".join(map(_number, level["outline"]))))
        yield tuple(rows)


def _materials(result):
    for level in result["levels"]:
        materials = level["materials"]
        if not materials:
            yield (_node(level), text("No materials reported", "報告された材質なし"))
        else:
            for material in materials:
                yield (_node(level), _safe_name(material) or text("Unnamed material", "名前なしの材質"))


class WM_OT_meldor_glb_results(bpy.types.Operator):
    bl_idname = "wm.meldor_glb_results"
    bl_label = _DETAILS[0]
    bl_options = {'INTERNAL'}

    tab: _prop("tab", EnumProperty, items=_items(_TABS), default='ISSUES', options={'SKIP_SAVE'})
    page: _prop("page", IntProperty, default=1, min=1, max=9000, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _last_report is not None and not bpy.app.background and context.window is not None

    def invoke(self, context, _event):
        self._report = _last_report
        return context.window_manager.invoke_props_dialog(
            self, width=720, title=text(*_DETAILS), confirm_text=text("Close", "閉じる"), translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, _context):
        layout = self.layout
        name, result, compare, design = self._report
        layout.label(text=name, translate=False)
        layout.label(text=_summary(result), translate=False)
        if result["status"] != "invalid":
            layout.label(text=text("Image references {images:,} · ORM packing detected {orm}",
                                   "画像の参照 {images:,} · ORMの集約を検出 {orm}").format(
                                       images=result["images"], orm=text("Yes", "あり") if result["orm_packed"]
                                       else text("No", "なし")), translate=False)
        _label(layout, self, "tab")
        if self.tab == 'NODES':
            count, rows = len(result["levels"]), _geometry(result, compare)
            per_page = 4
        elif self.tab == 'MATERIALS':
            count = sum(max(1, len(level["materials"])) for level in result["levels"])
            rows = _materials(result)
            per_page = _PAGE_SIZE
        else:
            count = (1 if result["read_reason"] is not None else
                     len(result["problems"]) + len(result["unread"])
                     + sum(len(level["collapsed_uv"]) for level in result["levels"])
                     + int(compare and result["outline_reason"] is not None)
                     + int(not compare) + int(not result["check_tangents"]) + int(not design))
            rows = _issues(result, compare, design)
            per_page = _PAGE_SIZE
        pages = max(1, (count + per_page - 1) // per_page)
        page = min(self.page, pages)
        if pages > 1:
            _label(layout, self, "page")
            layout.label(text=text("Showing page {page} / {pages}", "{pages}ページ中の{page}ページ").format(
                page=page, pages=pages), translate=False)
        if count == 0:
            layout.label(text=text("No entries in this section.", "この項目に該当する内容はありません。"), translate=False)
        for group in islice(rows, (page - 1) * per_page, page * per_page):
            box = layout.box()
            for line in group:
                box.label(text=line, translate=False)
        for note in _SCOPE:
            layout.label(text=text(*note), translate=False)

    def execute(self, _context):
        return {'FINISHED'}


class WM_OT_meldor_glb_check(bpy.types.Operator, ImportHelper):
    bl_idname = "wm.meldor_glb_check"
    bl_label = _TITLE[0]
    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN', 'SKIP_SAVE'})

    scope: _prop("scope", EnumProperty, items=_items(_SCOPES), default='PARTS', options={'SKIP_SAVE'})
    level_names: _prop("level_names", StringProperty, maxlen=800_000, options={'SKIP_SAVE'})
    max_mib: _prop("max_mib", IntProperty, default=512, min=1, max=512)
    tolerance: _prop("tolerance", FloatProperty, default=0.001, min=0.0, max=1e20, precision=6)
    use_design: _prop("use_design", BoolProperty, default=False, options={'SKIP_SAVE'})
    design_min: _prop("design_min", FloatVectorProperty, size=3, min=-1e20, max=1e20)
    design_max: _prop("design_max", FloatVectorProperty, size=3, min=-1e20, max=1e20)
    check_tangents: _prop("check_tangents", BoolProperty, default=True)
    unit_tolerance: _prop("unit_tolerance", FloatProperty, default=0.001, min=0.0, max=1.0, precision=6)
    tangent_limit_deg: _prop("tangent_limit_deg", FloatProperty, default=2.0, min=0.0, max=180.0)
    outline_px: _prop("outline_px", IntProperty, default=256, min=16, max=1024)
    outline_limit: _prop("outline_limit", FloatProperty, default=0.0, min=0.0, max=1_048_576.0)
    outline_work: _prop("outline_work", IntProperty, default=400_000_000, min=0, max=400_000_000)
    max_json_values: _prop("max_json_values", IntProperty, default=200_000, min=1, max=200_000)
    max_vertices: _prop("max_vertices", IntProperty, default=750_000, min=1, max=750_000)
    max_triangles: _prop("max_triangles", IntProperty, default=750_000, min=1, max=750_000)
    advanced: _prop("advanced", BoolProperty, default=False)

    @classmethod
    def description(cls, _context, _properties):
        return text("Inspect a GLB file without importing it.", "GLBファイルをシーンに取り込まず検査します。")

    @classmethod
    def poll(cls, _context):
        if available("check_glb"):
            return True
        cls.poll_message_set(text(*_UNAVAILABLE))
        return False

    def draw(self, _context):
        layout = self.layout
        for key in ("scope", "max_mib", "check_tangents"):
            _label(layout, self, key)
        if self.scope == 'NAMED':
            _label(layout, self, "level_names")
            layout.label(text=text('One name or ["Original", "Low"]',
                                   '名前を1つ、または ["原形", "軽量"]'), translate=False)
        elif self.scope == 'FILE_ORDER':
            layout.label(text=text("Every mesh in this file is treated as one ordered LOD sequence.",
                                   "すべてのメッシュをファイル順に1つのLOD列として扱います。"),
                         icon='INFO', translate=False)
        _label(layout, self, "advanced")
        if self.advanced:
            for key in ("tolerance", "use_design"):
                _label(layout, self, key)
            if self.use_design:
                _label(layout, self, "design_min")
                _label(layout, self, "design_max")
            for key in _OPTION_NAMES:
                if key == "check_tangents" or (self.scope == 'PARTS' and key.startswith("outline_")):
                    continue
                _label(layout, self, key)

    def execute(self, context):
        global _last_report
        _last_report = None
        if not available("check_glb"):
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        try:
            if self.scope == 'PARTS':
                compare = False
                scope_options = {"compare_levels": False}
            else:
                names = _names(self.scope, self.level_names)
                compare = self.scope == 'FILE_ORDER' or len(names) > 1
                scope_options = {"level_names": names}
            path = Path(bpy.path.abspath(self.filepath))
            limit = self.max_mib * _MIB
            result = m.check_glb(
                _read_file(path, limit), max_bytes=limit, **scope_options,
                design_min=tuple(self.design_min) if self.use_design else None,
                design_max=tuple(self.design_max) if self.use_design else None,
                tolerance=self.tolerance, **{key: getattr(self, key) for key in _OPTION_NAMES},
            )
        except _InputError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        except OSError:
            self.report({'ERROR'}, text("The GLB file could not be opened or read.", "GLBファイルを開けないか読み取れません。"))
            return {'CANCELLED'}
        except (ValueError, RuntimeError) as exc:
            reason = text(getattr(exc, "reason_en", "The GLB validation request failed."),
                          getattr(exc, "reason_ja", "GLB検査の要求に失敗しました。"))
            self.report({'ERROR'}, reason)
            return {'CANCELLED'}
        _last_report = (_safe_name(path.name), result, compare, self.use_design)
        self.report({'INFO'} if result["status"] == "done" else {'WARNING'}, _summary(result))
        if not bpy.app.background and context.window is not None and self.options.is_invoke:
            def draw(popup, _context):
                popup.layout.label(text=_summary(result), translate=False)
                if result["read_reason"] is not None:
                    popup.layout.label(text=_reason(result["read_reason"]), translate=False)
                popup.layout.operator_context = 'INVOKE_DEFAULT'
                popup.layout.operator(WM_OT_meldor_glb_results.bl_idname, text=text(*_DETAILS), translate=False)

            context.window_manager.popup_menu(draw, title=text(*_TITLE))
        return {'FINISHED'}

    @classmethod
    def register(cls):
        translations = {("Operator", en): ja for en, ja in (_TITLE, _DETAILS)}
        for en, ja, hint, hint_ja in _FIELDS.values():
            translations[(_CONTEXT, en)] = ja
            translations[(_CONTEXT, hint)] = hint_ja
        for _identifier, en, ja, hint, hint_ja in chain(_SCOPES, _TABS):
            for context in ("*", _CONTEXT):
                translations[(context, en)] = ja
                translations[(context, hint)] = hint_ja
        bpy.app.translations.register(__name__, {"ja_JP": translations})

    @classmethod
    def unregister(cls):
        global _last_report
        _last_report = None
        bpy.app.translations.unregister(__name__)


classes = (WM_OT_meldor_glb_results, WM_OT_meldor_glb_check)
