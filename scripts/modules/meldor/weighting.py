# SPDX-License-Identifier: GPL-3.0-or-later
"""Weighted corner normals and application indices / 角ごとの重み付き法線と適用先."""

import io
import math
import struct
from collections.abc import Sequence

from .dispatch import query
from .modeler import number

__all__ = ["weighted_normals"]

_MAX_VERTICES = 250_000
_MAX_FACES = 125_000
_MAX_CORNERS = 400_000
_MAX_FACE = 4_096
_MAX_REQUEST = 28 * 1024 * 1024
# Each corner has a normal row and at most one diagnostic row.
_MAX_RESPONSE = 48 * 1024 * 1024
_COORD = 1_000_000
_WEIGHT_LIMIT = 32767
_MODES = ("area", "angle", "area_angle")
_REQUEST_ERRORS = {
    "layout": ("invalid input layout", "入力の並びが無効です"),
    "integer": ("invalid integer", "整数の指定が無効です"),
    "counts": ("count or index out of range", "個数または番号が範囲外です"),
    "flag": ("invalid flag", "真偽値の指定が無効です"),
    "number": ("invalid number", "数値の指定が無効です"),
    "weight": ("invalid weight", "重みの指定が無効です"),
    "edge": ("invalid sharp edge", "鋭辺の指定が無効です"),
    "request_size": ("request too large", "要求の大きさが上限を超えています"),
}
_ENGINE_ERRORS = (
    None,
    ("invalid calculation settings", "計算設定が無効です"),
    ("inconsistent mesh counts or attributes", "メッシュの個数または属性に矛盾があります"),
    ("invalid vertex coordinates", "頂点座標が無効です"),
    ("invalid face indices", "面の頂点番号が無効です"),
    ("the normal calculation failed its check", "法線が計算部の検査を通りませんでした"),
)


def _text(en, ja):
    try:
        import bpy
        locale = bpy.app.translations.locale
    except (ImportError, AttributeError):
        return en
    return ja if locale.startswith("ja") else en


def _require(condition, en, ja):
    if not condition:
        raise ValueError(_text(en, ja))


def _check(condition, field):
    if not condition:
        raise RuntimeError(_text("Invalid weighted normals response", "重み付き法線の応答が無効です")
                           + f" ({field})")


def _size(values, label, low, high):
    _require(isinstance(values, Sequence) and not isinstance(values, (str, bytes, bytearray)),
             f"{label} must be a sequence", f"{label} は要素の列で指定してください")
    n = len(values)
    _require(low <= n <= high, f"{label} must contain {low} to {high} entries",
             f"{label} の要素数は {low}～{high} にしてください")
    return n


def _integer(value, label, low, high):
    _require(type(value) is int and low <= value <= high,
             f"{label} must be an integer from {low} to {high}",
             f"{label} は {low}～{high} の整数にしてください")
    return value


def _scalar(value, label, low, high):
    _require(type(value) in (int, float) and low <= value <= high,
             f"{label} must be a finite number from {low} to {high}",
             f"{label} は {low}～{high} の有限な数にしてください")
    value = number(value)
    if type(value) is int:
        return str(value)
    return "~" + str(struct.unpack("<Q", struct.pack("<d", value))[0])


def _flag(value, label):
    _require(type(value) is bool, f"{label} must be a bool", f"{label} は真偽値にしてください")
    return str(int(value))


def _indices(row, n, label, limit):
    values = tuple(_integer(row[i], label, 0, limit - 1) for i in range(n))
    _require(len(set(values)) == n, f"{label} has duplicate indices", f"{label} に重複した番号があります")
    return values


def _face_rows(faces, n, nv):
    rows = []
    starts = [0]
    for f in range(n):
        face = faces[f]
        size = _size(face, "face corners", 3, _MAX_FACE)
        end = starts[-1] + size
        _require(end <= _MAX_CORNERS, "Too many face corners", "面の総角数が上限を超えています")
        rows.append(_indices(face, size, "face vertex", nv))
        starts.append(end)
    return rows, starts


def _selection(selected_faces, nf):
    if selected_faces is None:
        return range(nf)
    n = _size(selected_faces, "selected_faces", 0, nf)
    return sorted(_indices(selected_faces, n, "selected_faces", nf))


def _request(vertices, faces, sharp_edges, flat_faces, face_strength, settings):
    nv = _size(vertices, "vertices", 3, _MAX_VERTICES)
    nf = _size(faces, "faces", 1, _MAX_FACES)
    ne = _size(sharp_edges, "sharp_edges", 0, _MAX_CORNERS)
    nflat = _size(flat_faces, "flat_faces", 0, nf)
    nstrength = _size(face_strength, "face_strength", 0, nf)
    _require(nflat in (0, nf) and nstrength in (0, nf),
             "Supply one flag or strength per face, or leave its array empty",
             "平面フラグと面の強さは面ごとに指定するか、対応する列を空にしてください")
    rows, starts = _face_rows(faces, nf, nv)
    stream = io.StringIO()
    stream.write(" ".join(("weighted_normals", *settings,
                           *map(str, (nv, nf, starts[-1], ne, nflat, nstrength)))))

    def add(words):
        row = " " + " ".join(words)
        _require(stream.tell() + len(row) <= _MAX_REQUEST,
                 "Weighted normals request is too large", "重み付き法線の要求が大きすぎます")
        stream.write(row)

    for v in range(nv):
        point = vertices[v]
        _size(point, "position", 3, 3)
        add(_scalar(point[i], "position", -_COORD, _COORD) for i in range(3))
    for row in rows:
        add(map(str, (len(row), *row)))
    for e in range(ne):
        edge = sharp_edges[e]
        _size(edge, "sharp edge", 2, 2)
        add(map(str, _indices(edge, 2, "sharp edge vertex", nv)))
    for f in range(nflat):
        add((_flag(flat_faces[f], "flat_faces"),))
    for f in range(nstrength):
        add((str(_integer(face_strength[f], "face_strength", 0, 2)),))
    return stream.getvalue(), starts


def _row(lines, tag, width):
    line = lines.readline(256)
    fields = line.split()
    _check(len(line) < 256 and len(fields) == width + 1 and fields[0] == tag, tag)
    return fields[1:]


def _count(word, limit):
    _check(0 < len(word) <= 7 and word.isascii() and word.isdigit(), "count")
    value = int(word)
    _check(value <= limit, "count")
    return value


def _index(word, size):
    return None if word == "-" else _count(word, size - 1)


def _real(word):
    bits = word[1:]
    _check(word.startswith("~") and 0 < len(bits) <= 20 and bits.isascii() and bits.isdigit(), "number")
    value = int(bits)
    _check(value < 1 << 64, "number")
    real = struct.unpack("<d", struct.pack("<Q", value))[0]
    _check(math.isfinite(real), "number")
    return real


def _unit(vector):
    x, y, z = vector
    return abs(x * x + y * y + z * z - 1.0) <= 2e-9


def _read_indices(lines, tag, count, limit):
    values = []
    previous = -1
    for _ in range(count):
        value = _count(_row(lines, tag, 1)[0], limit - 1)
        _check(value > previous, tag)
        values.append(value)
        previous = value
    return values


def _reject(fields, nv, nf, nc):
    if len(fields) == 2 and fields[1] in _REQUEST_ERRORS:
        raise ValueError(_text(*_REQUEST_ERRORS[fields[1]]))
    _check(len(fields) == 4 and fields[1] == "engine", "rejection")
    code = _count(fields[2], len(_ENGINE_ERRORS) - 1)
    _check(code > 0, "rejection")
    limit = {3: nv, 4: nf, 5: nc}.get(code, 0)
    bad = _index(fields[3], limit)
    error_type = RuntimeError if code == 5 else ValueError
    error = error_type(_text(*_ENGINE_ERRORS[code]))
    error.invalid = code
    error.bad = bad
    raise error


def _decode(response, nv, starts, selected):
    _check(isinstance(response, str) and len(response) <= _MAX_RESPONSE and response.isascii(), "size")
    lines = io.StringIO(response)
    line = lines.readline(256)
    header = line.split()
    nf, nc = len(starts) - 1, starts[-1]
    if header[:1] == ["rejected"]:
        _check(len(line) < 256 and lines.read(1) == "", "rejection")
        _reject(header, nv, nf, nc)
    _check(len(header) == 7 and header[0] == "result" and len(line) < 256, "header")
    status = ("done", "partial")[_count(header[1], 1)]
    fans, sharp, nd, na, nu = (_count(word, limit) for word, limit in
                               zip(header[2:], (nc, nc, nf, nc, nc), strict=True))
    _check(fans > 0 and (status == "partial") == bool(nu) and na + nu <= nc, "status")

    fields = _row(lines, "report", 6)
    report = dict(finite=bool(_count(fields[0], 1)), not_unit=_count(fields[1], nc),
                  first_bad=_index(fields[2], nc), facing_away=_count(fields[3], nc - nu),
                  max_bend=_real(fields[4]), seams=_count(fields[5], nc // 2))
    _check(report["finite"] and report["not_unit"] == 0 and report["first_bad"] is None
           and 0.0 <= report["max_bend"] <= math.pi + 1e-12, "report")

    face_normals, face_areas, normals, fan = [], [], [], []
    for _ in range(nf):
        row = _row(lines, "f", 4)
        face_normals.append(tuple(_real(word) for word in row[:3]))
        face_areas.append(_real(row[3]))
    for _ in range(nc):
        row = _row(lines, "n", 4)
        fan.append(_count(row[0], fans - 1))
        normals.append(tuple(_real(word) for word in row[1:]))
    degenerate = _read_indices(lines, "degenerate", nd, nf)
    fallback = _read_indices(lines, "fallback", na, nc)
    undefined = _read_indices(lines, "undefined", nu, nc)
    _check(lines.read(1) == "", "response tail")

    zero = (0.0, 0.0, 0.0)
    dead = set(degenerate)
    missing = set(undefined)
    _check(not any(k in missing for k in fallback), "corner diagnostics")
    _check(all((area == 0.0 and vec == zero) if f in dead else (area > 0.0 and _unit(vec))
               for f, (area, vec) in enumerate(zip(face_areas, face_normals, strict=True))), "face normals")
    _check(all(vec == zero if k in missing else _unit(vec) for k, vec in enumerate(normals)),
           "corner normals")
    _check(len(set(fan)) == fans, "fans")
    apply = [k for f in selected for k in range(starts[f], starts[f + 1]) if k not in missing]
    return dict(status=status, normals=normals, face_starts=starts, apply_corners=apply,
                fan=fan, fans=fans, face_normals=face_normals, face_areas=face_areas,
                sharp_edges_used=sharp, degenerate_faces=degenerate, fallback_corners=fallback,
                undefined_corners=undefined, report=report)


def weighted_normals(vertices, faces, *, mode="area", weight=None, blender_weight=None,
                     threshold=0.01, relative_threshold=True, keep_sharp=True,
                     sharp_angle=0.5235987755982988, use_face_strength=True,
                     sharp_edges=(), flat_faces=(), face_strength=(), selected_faces=None):
    """Return XYZ normals in face-corner order / 面と角の順で XYZ 法線を返す.

    Angles are radians. All faces contribute to the solve. Selected faces
    limit apply_corners, which never includes an undefined normal. None
    selects all faces. This calculation does not edit the inputs.
    """
    _require(type(mode) is str and mode in _MODES,
             "Unsupported weighting mode", "未対応の法線の重み付け方式です")
    _require(weight is None or blender_weight is None,
             "Specify weight or blender_weight", "weight と blender_weight は片方を指定してください")
    if blender_weight is None:
        strength = _scalar(1 if weight is None else weight, "weight", 1 / _WEIGHT_LIMIT, _WEIGHT_LIMIT)
        weight_kind = "0"
    else:
        strength = str(_integer(blender_weight, "blender_weight", 1, 100))
        weight_kind = "1"
    settings = (
        str(_MODES.index(mode)), weight_kind, strength,
        _scalar(threshold, "threshold", 0, _COORD),
        _flag(relative_threshold, "relative_threshold"), _flag(keep_sharp, "keep_sharp"),
        _scalar(sharp_angle, "sharp_angle", 0, 4), _flag(use_face_strength, "use_face_strength"),
    )
    nf = _size(faces, "faces", 1, _MAX_FACES)
    selected = _selection(selected_faces, nf)
    command, starts = _request(vertices, faces, sharp_edges, flat_faces, face_strength, settings)
    try:
        response = query(command)
    except (ValueError, RuntimeError) as exc:
        raise RuntimeError(_text("The normal calculation did not complete",
                                 "法線の計算が完了しませんでした")) from exc
    return _decode(response, len(vertices), starts, selected)
