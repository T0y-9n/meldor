# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect GLB bytes and compare named levels / GLBを読み戻し、指定した段を比較する。"""

import io
import math
import struct
import sys

from .dispatch import binary_query


_MAX_BYTES = 512 * 1024 * 1024
_MAX_RESPONSE = 16 * 1024 * 1024
_MAX_COMMAND = 270_336
_MAX_LEVELS = 4096
_MAX_NAME_BYTES = 1024
_MAX_NUMBER = 1e20
_MAX_GEOMETRY = 750_000
_HEX = frozenset("0123456789abcdef")
_STATUSES = ("done", "problems", "unchecked", "invalid")

# Order is part of the wire format.
_OPTIONS = (
    ("outline_px", 256, int, 16, 1024),
    ("outline_limit", 0.0, float, 0.0, 1_048_576.0),
    ("unit_tolerance", 0.001, float, 0.0, 1.0),
    ("tangent_limit_deg", 2.0, float, 0.0, 180.0),
    ("check_tangents", True, bool, 0, 1),
    ("outline_work", 400_000_000, int, 0, 400_000_000),
    ("max_bytes", _MAX_BYTES, int, 1, _MAX_BYTES),
    ("max_json_values", 200_000, int, 1, 200_000),
    ("max_vertices", _MAX_GEOMETRY, int, 1, _MAX_GEOMETRY),
    ("max_triangles", _MAX_GEOMETRY, int, 1, _MAX_GEOMETRY),
)
_REJECTIONS = {
    "type": ("Expected immutable GLB bytes and supported argument types", "GLBは変更不能なbytesで、引数は指定された型で渡してください"),
    "option": ("Unknown option", "未対応のオプションです"),
    "arity": ("An argument is missing or unexpected", "引数の不足または余分な引数があります"),
    "version": ("Unsupported request version", "未対応の要求版です"),
    "integer": ("Invalid integer", "整数の形式が不正です"),
    "real": ("Invalid binary64 value", "実数の形式が不正です"),
    "hex": ("Invalid hexadecimal value", "16進の形式が不正です"),
    "range": ("Value is non-finite or outside the permitted range", "有限値または許容範囲の条件を満たしていません"),
    "design": ("Supply both ordered XYZ bounds or neither", "軸ごとに最小値以下の最大値を持つXYZの箱を両方指定するか、両方省いてください"),
    "names": ("Expected distinct, non-empty UTF-8 node names within the limits", "ノード名は上限内の空でないUTF-8で、重複なく指定してください"),
    "size": ("Request exceeds its byte limit", "要求のバイト数が上限を超えています"),
    "response": ("The report exceeds its output limit or contains an unsupported diagnostic", "報告が出力上限を超えたか、未対応の診断が含まれています"),
    "engine": ("The GLB inspection did not complete", "GLBの検査処理が完了しませんでした"),
}
_READ = (
    None,
    ("GLB or geometry exceeds the configured limit", "GLBまたは形状が指定上限を超えています"),
    ("Invalid GLB container or chunk", "GLBの入れ物またはチャンクが不正です"),
    ("Invalid GLB JSON or JSON value limit exceeded", "GLB内のJSONが不正か、JSONの値の数が上限を超えています"),
    ("Invalid GLB structure, reference or node hierarchy", "GLBの構造、参照、またはノード階層が不正です"),
    ("Invalid accessor or buffer range", "アクセサーまたはバッファ範囲が不正です"),
    ("Unsupported GLB version", "未対応のGLB版です"),
    ("A normal or tangent contains a nonfinite component", "法線または接線に有限でない値があります"),
    ("Invalid clearcoat or emissive layer at material index", "指定した材質番号の上塗りまたは発光設定が不正です"),
)
_PROBLEMS = (
    None,
    ("Named level not found", "指定した段が見つかりません"),
    ("More than one node has this level name", "同じ段の名前を持つノードが複数あります"),
    ("No triangles to inspect", "検査できる三角形がありません"),
    ("Bounds differ from the design", "箱が設計値と異なります"),
    ("Centre shifted from the original", "中心が原形からずれています"),
    ("Size differs from the original", "大きさが原形と異なります"),
    ("Triangle count did not decrease", "三角形数が前の段より減っていません"),
    ("Duplicate triangles", "重複する三角形があります"),
    ("Zero-area triangles", "面積ゼロの三角形があります"),
    ("A texture requires a missing UV set", "画像が参照するUVセットがありません"),
    ("Non-finite UV coordinates", "UV座標に非有限値があります"),
    ("Missing normals", "法線がありません"),
    ("Normals are not unit length", "長さ1でない法線があります"),
    ("Missing tangents for a normal texture", "法線画像に必要な接線がありません"),
    ("Invalid tangent handedness", "接線の手性が不正です"),
    ("Tangents are not unit length", "長さ1でない接線があります"),
    ("Tangent direction or handedness differs", "接線の角度または手性が一致しません"),
    ("Materials differ from the original", "材質が原形と異なります"),
    ("An image is external or its format is invalid", "外部画像、または形式が不正な画像があります"),
    ("Outline difference exceeds the limit", "輪郭差が上限を超えています"),
    ("A node transform mirrors or collapses geometry", "ノードの変換が形状を鏡映または縮退させています"),
)
_UNREAD = (
    None,
    ("Sparse accessor not checked", "疎なアクセサーは未確認です"),
    ("External buffer not checked", "外部バッファは未確認です"),
    ("Non-triangle primitive not checked", "三角形以外のプリミティブは未確認です"),
    ("Required extension not checked", "必須拡張は未確認です"),
    ("External image not checked", "外部画像は未確認です"),
    ("A feature used by the file was not checked", "ファイルで使われている未対応機能があります"),
    ("Tangent comparison is incomplete or disabled", "接線の比較が未完了または無効です"),
    ("No mesh levels found", "検査対象のメッシュが見つかりません"),
    ("Duplicate-triangle or numeric shape check is incomplete", "重複面または形状の数値検査が未完了です"),
)


def _reason(words):
    return dict(en=words[0], ja=words[1])


def _reject(code, field=None):
    en, ja = _REJECTIONS[code]
    message = f"{en} / {ja}"
    if field is not None:
        message += f" ({field})"
    error_type = RuntimeError if code in ("response", "engine") else ValueError
    error = error_type(message)
    error.code, error.reason_en, error.reason_ja = code, en, ja
    raise error


def _require(condition, field="response"):
    if not condition:
        raise RuntimeError(f"Invalid GLB check reply / GLB検査の応答が不正です ({field})")


def _real(value, minimum, maximum, field):
    if type(value) not in (int, float):
        _reject("type", field)
    if not minimum <= value <= maximum or not math.isfinite(value):
        _reject("range", field)
    return struct.pack(">d", value).hex()


def _names(values):
    if type(values) not in (list, tuple) or len(values) > 128:
        _reject("names", "level_names")
    encoded = []
    for value in values:
        if type(value) is not str or not 1 <= len(value) <= _MAX_NAME_BYTES:
            _reject("names", "level_names")
        try:
            payload = value.encode("utf-8")
        except UnicodeEncodeError:
            _reject("names", "level_names")
        if len(payload) > _MAX_NAME_BYTES:
            _reject("names", "level_names")
        encoded.append(payload.hex())
    if len(set(encoded)) != len(encoded):
        _reject("names", "level_names")
    return tuple(values), encoded


def _box(low, high):
    if low is None and high is None:
        return []
    if any(type(p) not in (list, tuple) or len(p) != 3 for p in (low, high)):
        _reject("design")
    packed = [_real(value, -_MAX_NUMBER, _MAX_NUMBER, "design bounds") for point in (low, high)
              for value in point]
    if any(a > b for a, b in zip(low, high, strict=True)):
        _reject("design")
    return packed


def _request(data, level_names, design_min, design_max, tolerance, options):
    if type(data) is not bytes:
        _reject("type", "data")
    names, encoded = _names(level_names)
    bounds = _box(design_min, design_max)
    words = ["glbcheck", "1", str(len(names)), str(int(bool(bounds))),
             _real(tolerance, 0.0, _MAX_NUMBER, "tolerance")]
    settings = {}
    for key, default, kind, minimum, maximum in _OPTIONS:
        value = options.get(key, default)
        if kind is float:
            words.append(_real(value, minimum, maximum, key))
        else:
            if type(value) is not kind:
                _reject("type", key)
            if not minimum <= value <= maximum:
                _reject("range", key)
            words.append(str(int(value)))
        settings[key] = value
    if options.keys() - settings.keys():
        _reject("option", min(options.keys() - settings.keys()))
    if len(data) > settings["max_bytes"]:
        _reject("size", "data")
    command = " ".join(words + bounds + encoded)
    if len(command) > _MAX_COMMAND:
        _reject("size", "command")
    return command, names, settings


def _row(lines, tag=None, size=None):
    line = lines.readline(4097)
    _require(0 < len(line) <= 4096, tag or "header")
    row = line.split()
    _require(bool(row), tag or "header")
    if tag is not None:
        _require(row[0] == tag and len(row) == size + 1, tag)
        return row[1:]
    return row


def _uint(token, maximum, minimum=0):
    _require(0 < len(token) <= 10 and token.isdecimal(), "integer")
    value = int(token)
    _require(minimum <= value <= maximum, "integer range")
    return value


def _number(token, minimum, maximum):
    _require(len(token) == 16 and all(c in _HEX for c in token), "binary64")
    value = struct.unpack(">d", bytes.fromhex(token))[0]
    _require(math.isfinite(value) and minimum <= value <= maximum, "numeric range")
    return value


def _name(token):
    if token == "-":
        return ""
    _require(0 < len(token) <= 2 * _MAX_NAME_BYTES and len(token) % 2 == 0
             and all(c in _HEX for c in token), "name")
    try:
        return bytes.fromhex(token).decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError("Invalid UTF-8 name / UTF-8の名称が不正です") from error


def _level(lines, settings, materials_left):
    fields = _row(lines, "level", 27)
    name = _name(fields[0])
    node = None if fields[1] == "-" else _uint(fields[1], 262_143)
    triangles = _uint(fields[2], settings["max_triangles"])
    vertices = _uint(fields[3], settings["max_vertices"])
    sentinel = sys.float_info.max
    lo = tuple(_number(v, -sentinel, sentinel) for v in fields[4:7])
    hi = tuple(_number(v, -sentinel, sentinel) for v in fields[7:10])
    if vertices == 0:
        _require(lo == (sentinel,) * 3 and hi == (-sentinel,) * 3, "missing bounds")
        lo, hi = None, None
    else:
        _require(all(a <= b for a, b in zip(lo, hi, strict=True)), "bounds")
    _require((node is not None or vertices == 0) and (vertices > 0 or triangles == 0), "level")
    duplicates = _uint(fields[10], triangles)
    zero_area = _uint(fields[11], triangles)
    uv_sets = _uint(fields[12], 32)
    counts = tuple(_uint(v, vertices) for v in fields[13:18])
    tangent_deg = _number(fields[18], 0.0, 180.000001)
    sign_differs = _uint(fields[19], counts[-1])
    count = _uint(fields[20], materials_left)
    materials = [_name(_row(lines, "material", 1)[0]) for _ in range(count)]
    _require(len(set(materials)) == len(materials), "materials")
    collapsed_uv = []
    remaining = triangles
    previous = -1
    for _ in range(_uint(fields[25], min(triangles, 262_144))):
        group, mat, mat_name, uv, first, quantity = _row(lines, "collapsed", 6)
        previous = _uint(group, 262_143, previous + 1)
        index = None if mat == "-" else _uint(mat, settings["max_json_values"] - 1)
        title = _name(mat_name)
        _require(title in materials and (index is not None or not title), "collapsed material")
        count = _uint(quantity, remaining, 1)
        remaining -= count
        collapsed_uv.append(dict(primitive=previous, material=index, material_name=title,
                                 uv=_uint(uv, 31), first_triangle=_uint(first, triangles - count), count=count))
    center_delta = size_delta = None
    if _uint(fields[26], 1):
        delta = tuple(_number(v, -sentinel, sentinel) for v in _row(lines, "delta", 6))
        center_delta, size_delta = delta[:3], delta[3:]
    outline = tuple(_number(v, -1.0, 1_048_576.0) for v in fields[21:24])
    _require(all(x == -1.0 or x >= 0.0 for x in outline), "outline")
    measured = [v for v in outline if v >= 0.0]
    outline_max = _number(fields[24], 0.0, 1_048_576.0)
    _require(outline_max == max(measured, default=0.0), "outline maximum")
    _require(counts[-1] > 0 or tangent_deg == 0.0, "tangent maximum")
    _require(settings["check_tangents"] or counts[-1] == 0, "disabled tangent comparison")
    return dict(name=name, node=node, triangles=triangles, vertices=vertices, min=lo, max=hi,
                duplicates=duplicates, zero_area=zero_area, uv_sets=uv_sets, uv_outside=counts[0],
                normals_bad=counts[1], tangents_bad_w=counts[2], tangents_not_unit=counts[3],
                tangent_checked=counts[4], tangent_max_deg=tangent_deg if counts[4] else None,
                tangent_sign_differs=sign_differs, materials=materials,
                collapsed_uv=collapsed_uv, center_delta=center_delta, size_delta=size_delta,
                outline=tuple(None if x == -1.0 else x for x in outline),
                outline_max=outline_max if measured else None)


def _decode(response, names, settings):
    _require(type(response) is str and len(response) <= _MAX_RESPONSE and response.isascii(), "size or encoding")
    lines = io.StringIO(response)
    header = _row(lines)
    if header[:1] == ["glb_rejected"]:
        _require(len(header) == 3 and header[1] == "1" and header[2] in _REJECTIONS
                 and lines.read(1) == "", "rejection")
        _reject(header[2])
    _require(len(header) == 11 and header[:2] == ["glb_report", "1"], "header")
    status = _STATUSES[_uint(header[2], len(_STATUSES) - 1)]
    read_error = _uint(header[3], len(_READ) - 1)
    read_at = _uint(header[4], 2**31 - 1)
    images = _uint(header[5], settings["max_json_values"])
    orm_packed = bool(_uint(header[6], 1))
    outline_done = bool(_uint(header[7], 1))
    nl = _uint(header[8], _MAX_LEVELS)
    np = _uint(header[9], 21 * nl + 1)
    nu = _uint(header[10], len(_UNREAD) - 1)
    if status == "invalid":
        _require(read_error > 0 and not any((nl, np, nu, images, orm_packed, outline_done)), "invalid report")
    else:
        _require(read_error == 0 and read_at == 0 and (not names or nl == len(names)), "read result")

    materials_left = 262_144
    levels = []
    for _ in range(nl):
        level = _level(lines, settings, materials_left)
        materials_left -= len(level["materials"])
        levels.append(level)
    if names and status != "invalid":
        _require(tuple(level["name"] for level in levels) == names, "level order")
    _require(sum(x["vertices"] for x in levels) <= settings["max_vertices"]
             and sum(x["triangles"] for x in levels) <= settings["max_triangles"], "geometry totals")

    problems = []
    for _ in range(np):
        code, level, count = _row(lines, "problem", 3)
        kind = _uint(code, len(_PROBLEMS) - 1, 1)
        i = None if level == "-" else _uint(level, nl - 1)
        _require((i is None) == (kind == 19), "problem scope")
        n = _uint(count, 32 * _MAX_GEOMETRY if i is not None else images, 1)
        problems.append(dict(kind=kind, level=i, count=n, reason=_reason(_PROBLEMS[kind])))
    unread = []
    previous = 0
    for _ in range(nu):
        code, count = _row(lines, "unread", 2)
        kind = _uint(code, len(_UNREAD) - 1, previous + 1)
        previous = kind
        n = _uint(count, 2**31 - 1 if kind != 8 else 1, 1)
        _require(kind != 8 or not nl, "empty level diagnostic")
        unread.append(dict(kind=kind, count=n, reason=_reason(_UNREAD[kind])))
    _require(lines.read(1) == "", "trailing data")
    failures = sum(len(level["collapsed_uv"]) for level in levels)
    _require(failures <= sum(x["count"] for x in unread if x["kind"] == 7), "collapsed UV count")
    _require(not levels or levels[0]["size_delta"] is None, "reference level cannot have deltas")
    complete = status != "invalid" and not unread and outline_done
    if status != "invalid":
        expected = "problems" if problems else "done" if complete else "unchecked"
        _require(status == expected and (nl > 0 or any(item["kind"] == 8 for item in unread)), "status")
    outline_reason = None
    if status != "invalid" and not outline_done:
        outline_reason = _reason(("An outline could not be measured or its work budget was exhausted",
                                  "輪郭を測れない段・方向があるか、計算予算を使い切りました"))
    return dict(status=status, read_error=read_error, read_at=read_at,
                read_reason=None if not read_error else _reason(_READ[read_error]),
                levels=levels, problems=problems, unread=unread, images=images,
                orm_packed=orm_packed, outline_done=outline_done, outline_reason=outline_reason,
                complete=complete,
                check_tangents=settings["check_tangents"])


def check_glb(data, *, level_names=(), compare_levels=True, design_min=None, design_max=None, tolerance=0.001,
              **options):
    """Return a read-only GLB inspection report / GLBを変更せず検査結果を返す。

    Use compare_levels=False to inspect unrelated parts independently.
    Names select nodes in order, original first. Give one name for a standalone
    check. The optional design bounds are in Z-up metres. Report bounds are in
    glTF world coordinates. Only status "done" passes the requested checks.
    """
    command, names, settings = _request(data, level_names, design_min, design_max, tolerance, options)
    if type(compare_levels) is not bool:
        _reject("type", "compare_levels")
    if not compare_levels:
        command = command.replace("glbcheck 1 ", "glbcheck 1p ", 1)
    try:
        reply = binary_query(command, data)
    except (ValueError, RuntimeError, OSError) as error:
        raise RuntimeError("GLB binary query failed / GLBのバイナリ照会に失敗しました") from error
    report = _decode(reply, names, settings)
    _require(compare_levels or all(x["size_delta"] is None for x in report["levels"]), "comparison scope")
    report["compare_levels"] = compare_levels
    return report
