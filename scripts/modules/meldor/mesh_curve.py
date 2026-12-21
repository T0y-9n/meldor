# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate and sweep spline dictionaries through the geometry kernel."""

from collections.abc import Sequence
from io import StringIO
from math import isfinite, pi
from struct import pack, unpack
from sys import float_info

from .dispatch import query
from .modeler import number

_MAX_REQUEST = 6 * 1024 * 1024
_MAX_RESPONSE = 16 * 1024 * 1024
_MAX_POINTS = 16_384
_MAX_ROWS = 32_768
_MAX_VERTICES = 65_536
_KINDS = ("poly", "bezier", "nurbs", "catmull_rom")
_NORMALS = ("minimum_twist", "z_up", "free")
_HANDLES = ("free", "auto", "vector", "align")
_KNOTS = ("normal", "endpoint", "bezier", "endpoint_bezier", "custom")
_SCALES = ("one", "radius", "given")
_FACE_KINDS = ("tube", "cap_start", "cap_end")
_FIELDS = {"kind", "positions", "cyclic", "resolution", "normal_mode", "radius", "tilt", "normals",
           "handles_left", "handles_right", "types_left", "types_right", "order", "knots_mode", "weights", "knots"}
_HANDLE_FIELDS = ("handles_left", "handles_right", "types_left", "types_right")
_NURBS_FIELDS = {"order", "knots_mode", "weights", "knots"}
_REJECTIONS = {
    "operation": ("The spline operation is unknown.", "未対応のスプライン操作です。"),
    "layout": ("The request fields are incomplete or out of order.", "要求の項目数または順序が正しくありません。"),
    "attributes": ("These spline attributes cannot be used together.", "スプライン属性の組み合わせが無効です。"),
    "integer": ("An integer field is invalid.", "整数の項目が無効です。"),
    "counts": ("A count is outside its supported range.", "指定数が対応範囲外です。"),
    "flag": ("A flag must be zero or one.", "フラグには0か1を指定してください。"),
    "number": ("A number or knot sequence is invalid.", "数値またはノット列が無効です。"),
    "request_size": ("The spline request is too large.", "スプラインの要求が大きすぎます。"),
    "budget": ("The spline exceeds the evaluation or output limit.", "スプラインの計算量または出力数が上限を超えています。"),
    "response_size": ("The response exceeds the output limit.", "応答が出力上限を超えています。"),
    "curve_empty": ("The spline has no control points.", "スプラインに制御点がありません。"),
    "curve_sizes": ("An attribute count does not match the spline.", "属性数がスプラインと一致しません。"),
    "curve_kind": ("The spline type or mode is unsupported.", "未対応のスプライン形式またはモードです。"),
    "curve_number": ("The spline could not be evaluated to finite values.", "スプラインの評価値を有限にできませんでした。"),
    "sweep_settings": ("The sweep settings could not be applied.", "掃引の設定を適用できませんでした。"),
    "sweep_vertex": ("A swept vertex is not finite.", "掃引後の頂点に有限でない値があります。"),
    "engine": ("The spline calculation could not be completed.", "スプラインの計算を完了できませんでした。"),
}


def _invalid(en, ja, code="input"):
    error = ValueError(f"{en} / {ja}")
    error.reason_en = en
    error.reason_ja = ja
    error.code = code
    raise error


def _check(condition, field):
    if not condition:
        raise RuntimeError(f"Invalid spline reply ({field}). / スプラインの応答が無効です（{field}）。")


def _array(value, field, low, high):
    if (not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray))
            or not low <= len(value) <= high):
        _invalid(f"{field} requires {low} to {high} entries.", f"{field} の要素数は{low}〜{high}にしてください。")
    return value


def _integer(value, field, low, high):
    if type(value) is not int or not low <= value <= high:
        _invalid(f"{field} requires an integer from {low} to {high}.",
                 f"{field} は{low}〜{high}の整数で指定してください。")
    return str(value)


def _flag(value, field):
    if type(value) is not bool:
        _invalid(f"{field} requires True or False.", f"{field} は True または False で指定してください。")
    return str(int(value))


def _choice(value, choices, field):
    if type(value) is not str or value not in choices:
        names = ", ".join(choices)
        _invalid(f"Choose {field} from {names}.", f"{field} は {names} から選んでください。")
    return choices.index(value)


def _scalar(value, field, low=-1e7, high=1e7):
    if type(value) not in (int, float) or not low <= value <= high or not abs(value) < 1e7:
        _invalid(f"{field} requires a finite number in range.", f"{field} は範囲内の有限な数値で指定してください。")
    return "~" + str(unpack(">Q", pack(">d", number(value)))[0])


def _vector(value, field):
    return tuple(_scalar(x, field) for x in _array(value, field, 3, 3))


class _Fields:
    def __init__(self):
        self.stream = StringIO()
        self.count = 0

    def add(self, words):
        data = " ".join(words)
        if self.stream.tell() + len(data) + 1 > _MAX_REQUEST:
            _invalid(*_REJECTIONS["request_size"], code="request_size")
        if self.count:
            self.stream.write(" ")
        self.stream.write(data)
        self.count += data.count(" ") + 1


def _encode_spline(spline):
    if not isinstance(spline, dict) or not spline.keys() <= _FIELDS or "positions" not in spline:
        _invalid("Use a spline dictionary with positions and supported fields.",
                 "positions と対応する項目を持つスプライン辞書を指定してください。")
    points = _array(spline["positions"], "positions", 1, _MAX_POINTS)
    n = len(points)
    kind = _choice(spline.get("kind", "poly"), _KINDS, "kind")
    normal_mode = _choice(spline.get("normal_mode", "free" if "normals" in spline else "minimum_twist"),
                          _NORMALS, "normal_mode")
    handle_keys = spline.keys() & set(_HANDLE_FIELDS)
    if handle_keys and (kind != 1 or len(handle_keys) != len(_HANDLE_FIELDS)):
        _invalid("Set all four handle arrays on a Bézier spline.",
                 "ベジェスプラインにはハンドルの4配列をまとめて指定してください。")
    if "normals" in spline and normal_mode != 2:
        _invalid("Custom normals require the free normal mode.", "指定法線を使うには法線モードを free にしてください。")
    if kind != 2 and spline.keys() & _NURBS_FIELDS:
        _invalid("Only NURBS accept order, knots and weights.", "オーダー、ノット、重みはNURBSで指定してください。")
    attrs = (int("radius" in spline) + 2 * ("tilt" in spline) + 4 * ("normals" in spline)
             + 8 * bool(handle_keys) + 16 * ("weights" in spline))
    fields = _Fields()
    header = [str(kind), _flag(spline.get("cyclic", False), "cyclic"),
              _integer(spline.get("resolution", 12), "resolution", 1, 1024),
              str(normal_mode), str(n), str(attrs)]
    knots = ()
    if kind == 2:
        order = spline.get("order", 4)
        mode = _choice(spline.get("knots_mode", "normal"), _KNOTS, "knots_mode")
        header.extend((_integer(order, "order", 2, 64), str(mode)))
        if mode == 4:
            knots = _array(spline.get("knots"), "knots", n + order, n + order)
        elif "knots" in spline:
            _invalid("Explicit knots require the custom knot mode.",
                     "ノット列を指定するにはノットモードを custom にしてください。")
    fields.add(header)

    for point in points:
        fields.add(_vector(point, "positions"))
    for name, limit in (("radius", 1e7), ("tilt", 1000)):
        if name in spline:
            for value in _array(spline[name], name, n, n):
                fields.add((_scalar(value, name, -limit, limit),))
    if "normals" in spline:
        for value in _array(spline["normals"], "normals", n, n):
            fields.add(_vector(value, "normals"))
    if handle_keys:
        arrays = [_array(spline[name], name, n, n) for name in _HANDLE_FIELDS]
        for left, right, left_type, right_type in zip(*arrays, strict=True):
            fields.add((*_vector(left, "handles_left"), *_vector(right, "handles_right"),
                        str(_choice(left_type, _HANDLES, "types_left")),
                        str(_choice(right_type, _HANDLES, "types_right"))))
    if "weights" in spline:
        for value in _array(spline["weights"], "weights", n, n):
            fields.add((_scalar(value, "weights"),))
    for knot in knots:
        fields.add((_scalar(knot, "knots"),))
    return fields.count, fields.stream.getvalue(), n


def _uint(word, maximum, minimum=0):
    _check(0 < len(word) <= 7 and word.isascii() and word.isdecimal(), "index/count")
    value = int(word)
    _check(minimum <= value <= maximum, "index/count")
    return value


def _real(word):
    digits = word[1:]
    _check(word.startswith("~") and 0 < len(digits) <= 20 and digits.isascii() and digits.isdecimal(),
           "scalar")
    bits = int(digits)
    _check(bits < 1 << 64, "scalar")
    value = unpack(">d", pack(">Q", bits))[0]
    _check(isfinite(value), "scalar")
    return value


class _Reply:
    def __init__(self, header, *payloads):
        if len(header) + sum(len(payload) + 1 for payload in payloads) > _MAX_REQUEST:
            _invalid(*_REJECTIONS["request_size"], code="request_size")
        try:
            text = query(" ".join((header, *payloads)))
        except (ValueError, RuntimeError, OSError) as error:
            raise RuntimeError("Spline query failed. / スプラインの照会に失敗しました。") from error
        _check(isinstance(text, str) and 0 < len(text) <= _MAX_RESPONSE
               and text.isascii() and "\0" not in text, "size/encoding")
        self.stream = StringIO(text)

    def _read(self, limit):
        line = self.stream.readline(limit + 1)
        _check(0 < len(line) <= limit, "line size")
        return line.split()

    def start(self, operation, width):
        fields = self._read(320)
        if fields[:1] == ["rejected"]:
            self.finish()
            _check(len(fields) == 2 and fields[1] in _REJECTIONS, "rejection")
            _invalid(*_REJECTIONS[fields[1]], code=fields[1])
        _check(len(fields) == width + 3 and fields[:3] == ["result", "0", operation],
               "status/operation")
        return fields[3:]

    def row(self, tag, width, limit=320):
        fields = self._read(limit)
        _check(bool(fields) and fields[0] == tag and (width is None or len(fields) == width + 1), tag)
        return fields[1:]

    def indexed(self, tag, count, width):
        for index in range(count):
            row = self.row(tag, width + 1)
            _check(_uint(row[0], count - 1) == index, tag)
            yield row[1:]

    def finish(self):
        _check(not self.stream.read(1), "trailing rows")


def _values(row):
    return tuple(map(_real, row))


def _one_spline(spline, operation):
    _, body, _ = _encode_spline(spline)
    return _Reply("spline " + operation, body)


def evaluate_spline(spline):
    """Return evaluated points and attributes. / 評価点と属性を返します。"""
    reply = _one_spline(spline, "evaluate")
    n, cyclic, controls, handles, given, length = reply.start("evaluate", 6)
    n = _uint(n, _MAX_ROWS, 1)
    cyclic = bool(_uint(cyclic, 1))
    controls = _uint(controls, _MAX_POINTS)
    handles = _uint(handles, controls)
    given = _uint(given, n)
    length = _real(length)
    _check(given in (0, n) and length >= 0 and (not cyclic or n > 1), "evaluation counts")
    result = dict(status="done", cyclic=cyclic, total_length=length, positions=[], tangents=[],
                  normals=[], radius=[], tilt=[], lengths=[], factors=[])
    for row in reply.indexed("p", n, 13):
        values = _values(row)
        result["positions"].append(values[:3])
        result["tangents"].append(values[3:6])
        result["normals"].append(values[6:9])
        for key, value in zip(("radius", "tilt", "lengths", "factors"), values[9:], strict=True):
            result[key].append(value)
        _check(0 <= values[11] <= length and 0 <= values[12] <= 1, "length/factor")
    result["control"] = [_uint(row[0], n - 1) for row in reply.indexed("c", controls, 1)]
    result["handles_left"], result["handles_right"] = [], []
    for row in reply.indexed("h", handles, 6):
        values = _values(row)
        result["handles_left"].append(values[:3])
        result["handles_right"].append(values[3:])
    result["given_normals"] = [_values(row) for row in reply.indexed("g", given, 3)]
    reply.finish()
    return result


def _select(first, second, first_name, second_name):
    if (first is None) == (second is None):
        _invalid(f"Specify exactly one of {first_name} and {second_name}.",
                 f"{first_name} と {second_name} のどちらか一方を指定してください。")


def resample_spline(spline, *, count=None, spacing=None, keep_last=True):
    """Return a poly spline dictionary. / ポリスプラインの辞書を返します。"""
    _select(count, spacing, "count", "spacing")
    keep = _flag(keep_last, "keep_last")
    operation = ("resample_count " + _integer(count, "count", 0, _MAX_ROWS) if count is not None
                 else f"resample_length {_scalar(spacing, 'spacing')} {keep}")
    reply = _one_spline(spline, operation)
    n, cyclic, normal_mode, given = reply.start("resample", 4)
    n = _uint(n, _MAX_ROWS, 1)
    cyclic = bool(_uint(cyclic, 1))
    mode = _uint(normal_mode, 2)
    given = _uint(given, n)
    _check((given == 0 or (mode == 2 and given == n)) and (not cyclic or n > 1), "resample counts")
    out = dict(kind="poly", cyclic=cyclic, normal_mode=_NORMALS[mode], positions=[], radius=[], tilt=[])
    for row in reply.indexed("r", n, 5):
        values = _values(row)
        out["positions"].append(values[:3])
        out["radius"].append(values[3])
        out["tilt"].append(values[4])
    if given:
        out["normals"] = [_values(row) for row in reply.indexed("g", given, 3)]
    reply.finish()
    return out


def sample_spline(spline, *, factor=None, distance=None):
    """Sample a single position and frame. / 位置と向きを1点取得します。"""
    _select(factor, distance, "factor", "distance")
    mode, word = (("sample_factor", _scalar(factor, "factor")) if factor is not None
                  else ("sample_length", _scalar(distance, "distance")))
    reply = _one_spline(spline, f"{mode} {word}")
    _check(reply.start(mode, 1) == ["1"], "sample count")
    segment, *row = reply.row("s", 13)
    values = _values(row)
    _check(0 <= values[0] <= 1, "segment factor")
    result = dict(status="done", segment=_uint(segment, _MAX_ROWS - 1), segment_factor=values[0],
                  position=values[1:4], tangent=values[4:7], normal=values[7:10],
                  radius=values[10], tilt=values[11])
    reply.finish()
    return result


def spline_frames(spline, *, count=None, spacing=None):
    """Return evenly spaced points and frames. / 等間隔の点と向きを返します。"""
    _select(count, spacing, "count", "spacing")
    operation = ("frames_count " + _integer(count, "count", 0, _MAX_ROWS) if count is not None
                 else "frames_length " + _scalar(spacing, "spacing"))
    reply = _one_spline(spline, operation)
    n = _uint(reply.start("frames", 1)[0], _MAX_ROWS, 1)
    result = dict(status="done", positions=[], tangents=[], normals=[], radius=[])
    for row in reply.indexed("f", n, 10):
        values = _values(row)
        result["positions"].append(values[:3])
        result["tangents"].append(values[3:6])
        result["normals"].append(values[6:9])
        result["radius"].append(values[9])
    reply.finish()
    return result


def _sweep_result(reply):
    nv, nf, ne, nc = reply.start("sweep", 4)
    nv = _uint(nv, _MAX_VERTICES, 1)
    nf, ne, nc = _uint(nf, nv + 2), _uint(ne, nv), _uint(nc, 6 * nv)
    _check(3 * nf <= nc, "sweep counts")
    row = reply.row("checks", 11)
    tightest = _real(row[3])
    checks = dict(passed=bool(_uint(row[0], 1)), rings=_uint(row[1], _MAX_ROWS, 1),
                  tight_bends=_uint(row[2], _MAX_ROWS), tightest=None if tightest == float_info.max else tightest,
                  twist_jumps=_uint(row[4], _MAX_ROWS), largest_twist=_real(row[5]),
                  short_segments=_uint(row[6], _MAX_ROWS), collapsed_segments=_uint(row[7], _MAX_ROWS),
                  inward_profiles=_uint(row[8], 1), flat_profiles=_uint(row[9], 1), open_ends=_uint(row[10], 2))
    failed = any(checks[key] for key in ("tight_bends", "twist_jumps", "short_segments",
                                        "collapsed_segments", "inward_profiles", "flat_profiles", "open_ends"))
    _check(checks["passed"] == (not failed) and tightest >= 0 and checks["largest_twist"] >= 0, "sweep checks")
    positions = [_values(values) for values in reply.indexed("v", nv, 3)]
    faces, sources = [], []
    remaining = nc
    for i in range(nf):
        row = reply.row("face", None, 6 * _MAX_ROWS + 128)
        _check(len(row) >= 11 and _uint(row[0], nf - 1) == i, "face")
        main, profile = _uint(row[1], 0), _uint(row[2], 0)
        ring, segment = _uint(row[3], checks["rings"] - 1), _uint(row[4], _MAX_ROWS - 1)
        kind, material = _FACE_KINDS[_uint(row[5], 2)], _uint(row[6], 65_535)
        size = _uint(row[7], min(remaining, _MAX_ROWS), 3)
        _check(len(row) == size + 8, "face size")
        face = tuple(_uint(index, nv - 1) for index in row[8:])
        _check(len(set(face)) == size, "face vertex")
        faces.append(face)
        sources.append(dict(main=main, profile=profile, ring=ring, segment=segment, kind=kind, material=material))
        remaining -= size
    _check(remaining == 0, "corner count")
    edges = []
    for row in reply.indexed("edge", ne, 2):
        a, b = (_uint(word, nv - 1) for word in row)
        _check(a != b, "edge")
        edges.append((a, b))
    reply.finish()
    return dict(status="done", positions=positions, faces=faces, edges=edges, face_sources=sources, checks=checks)


def sweep_spline(spline, profile, *, caps=False, scale_mode="one", scales=None,
                 miter=False, miter_limit_angle=3 * pi / 4, material=0):
    """Sweep one profile along a spline. / 1本のスプラインに沿って断面を掃引します。"""
    mode = _choice(scale_mode, _SCALES, "scale_mode")
    if (scales is None) != (mode != 2):
        _invalid("Supply scales exactly when scale_mode is given.",
                 "scales は scale_mode が given のときだけ指定してください。")
    main_count, main, n = _encode_spline(spline)
    profile_count, section, _ = _encode_spline(profile)
    header = " ".join(("spline", "sweep", _flag(caps, "caps"), str(mode), _flag(miter, "miter"),
                       _scalar(miter_limit_angle, "miter_limit_angle", 0.0, pi),
                       _integer(material, "material", 0, 65_535), str(main_count), str(profile_count)))
    if scales is None:
        return _sweep_result(_Reply(header, main, section))
    scale_words = " ".join(_scalar(value, "scales") for value in _array(scales, "scales", n, n))
    return _sweep_result(_Reply(header, main, section, scale_words))
