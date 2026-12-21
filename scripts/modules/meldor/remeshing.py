# SPDX-License-Identifier: GPL-3.0-or-later
"""Voxel remesh transport / ボクセル再メッシュの通信."""

import io
import math
import struct
import sys
from collections.abc import Sequence

from .dispatch import query

_MAX_VERTICES = 250_000
_MAX_FACES = 250_000
_MAX_CORNERS = 1_000_000
_MAX_FACE = 128
_MAX_FACE_COMPARISONS = 16_000_000
_MAX_MESSAGE = 32 * 1024 * 1024
_MAX_REPLY = 40 * 1024 * 1024
_MAX_COORD = 1_000_000
_MAX_POINTS = 64_000_000
_MAX_BYTES = 2_000_000_000
_UINT64_MAX = (1 << 64) - 1

# Wire order is shared with remesh_io::settings.
_FLAGS = (("project", True), ("preserve_volume", True), ("keep_shape", True),
          ("separate_parts", False), ("keep_sharp", True))
_MESSAGES = (
    ("No error", "エラーなし"),
    ("Invalid remesh settings", "再メッシュの設定が無効です"),
    ("Remesh input exceeds the element or work limit", "再メッシュ入力が要素数または作業量の上限を超えています"),
    ("Invalid vertex coordinate", "頂点座標が無効です"),
    ("Invalid polygon", "多角形が無効です"),
    ("The input mesh is not closed", "入力メッシュが閉じていません"),
    ("The remesh exceeds its size limit", "再メッシュが大きさの上限を超えています"),
    ("The shape could not be preserved within the limits", "上限内で形を保持できませんでした"),
    ("The remesh result failed its geometry check", "再メッシュ結果が形状検査を通りませんでした"),
)


def _text(en, ja):
    try:
        import bpy
        locale = bpy.app.translations.locale
    except (ImportError, AttributeError):
        return en
    return ja if locale.startswith("ja") else en


class RemeshError(ValueError):
    """A rejected request with the engine code, location, and grid estimate."""

    def __init__(self, invalid, bad=None, estimate=None, *, detail=None, report=None):
        message = _text(*_MESSAGES[invalid])
        suffix = f"invalid={invalid}"
        if bad is not None:
            suffix += f", bad={bad}"
        if detail is not None:
            suffix += f", {detail}"
        super().__init__(f"{message} ({suffix})")
        self.invalid = invalid
        self.bad = bad
        self.estimate = {"grid": (0, 0, 0), "points": 0, "bytes": 0} if estimate is None else estimate
        self.report = report
        self.suggested_voxel = report["suggested_voxel"] if report else 0.0


def _array_size(values, low, high, invalid, bad=None, detail=None):
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes, bytearray)):
        raise RemeshError(invalid, bad, detail=detail)
    n = len(values)
    if not low <= n <= high:
        raise RemeshError(invalid, bad, detail=detail)
    return n


def _uint(value, low, high, invalid, bad=None, detail=None):
    if type(value) is not int or not low <= value <= high:
        raise RemeshError(invalid, bad, detail=detail)
    return value


def _number(value, low, high, invalid, bad=None, detail=None):
    if type(value) not in (int, float) or not low <= value <= high:
        raise RemeshError(invalid, bad, detail=detail)
    return value


def _token(value):
    bits, = struct.unpack("<Q", struct.pack("<d", value))
    return f"~{bits}"


def _settings(voxel, options):
    size = _number(voxel, 0, _MAX_COORD, 1, detail="voxel")
    angle = _number(options.pop("sharp_angle", 0.5235987755982988), 0, 3.2, 1, detail="sharp_angle")
    if size == 0:
        raise RemeshError(1, detail="voxel")
    if angle == 0 or angle == 3.2:
        raise RemeshError(1, detail="sharp_angle")
    fields = [_token(size)]
    for key, default in _FLAGS:
        value = options.pop(key, default)
        if type(value) is not bool:
            raise RemeshError(1, detail=key)
        fields.append(str(int(value)))
    points = _uint(options.pop("max_points", _MAX_POINTS), 1, _MAX_POINTS, 1, detail="max_points")
    memory = _uint(options.pop("max_bytes", _MAX_BYTES), 0, _MAX_BYTES, 1, detail="max_bytes")
    refine = _uint(options.pop("max_refine", 4), 0, 16, 1, detail="max_refine")
    volume = _number(options.pop("max_volume_change", 0.02), 0, sys.float_info.max, 1,
                     detail="max_volume_change")
    if options:
        raise RemeshError(1, detail=next(iter(options)))
    fields.extend((_token(angle), str(points), str(memory), str(refine), _token(volume)))
    return fields


def _request(vertices, faces, voxel, options):
    fields = _settings(voxel, dict(options))
    nv = _array_size(vertices, 3, _MAX_VERTICES, 2, detail="vertices")
    nf = _array_size(faces, 1, _MAX_FACES, 2, detail="faces")
    rows = []
    nc = 0
    comparisons = 0
    for f, face in enumerate(faces):
        n = _array_size(face, 3, _MAX_CORNERS, 4, f)
        if n > _MAX_FACE:
            raise RemeshError(2, f)
        nc += n
        comparisons += n * (n - 1) // 2
        if nc > _MAX_CORNERS or comparisons > _MAX_FACE_COMPARISONS:
            raise RemeshError(2, f)
        row = tuple(_uint(i, 0, nv - 1, 4, f) for i in face)
        if len(set(row)) != n:
            raise RemeshError(4, f)
        rows.append(row)

    stream = io.StringIO()
    stream.write(" ".join(("remesh", *fields, str(nv), str(nf), str(nc))))

    def append(tokens):
        text = " " + " ".join(tokens)
        if stream.tell() + len(text) > _MAX_MESSAGE:
            raise RemeshError(2, detail="request_size")
        stream.write(text)

    for i, vertex in enumerate(vertices):
        _array_size(vertex, 3, 3, 3, i)
        append(_token(_number(x, -_MAX_COORD, _MAX_COORD, 3, i)) for x in vertex)
    for row in rows:
        append(map(str, (len(row), *row)))
    return stream.getvalue()


def _check(condition, field):
    if not condition:
        raise RuntimeError(_text("Invalid remesh response", "再メッシュ応答が無効です") + f" ({field})")


def _line(stream):
    line = stream.readline(1024)
    _check(line and len(line) < 1024, "line")
    return line.split()


def _row(stream, tag, width):
    words = _line(stream)
    _check(len(words) == width + 1 and words[0] == tag, tag)
    return words[1:]


def _count(word, high):
    _check(0 < len(word) <= 20 and word.isascii() and word.isdigit(), "count")
    n = int(word)
    _check(n <= high, "count")
    return n


def _source(word, high):
    return None if word == "-" else _count(word, high)


def _scalar(word, *, nonnegative=False):
    _check(word.startswith("~"), "number")
    bits = _count(word[1:], _UINT64_MAX)
    value, = struct.unpack("<d", struct.pack("<Q", bits))
    _check(math.isfinite(value) and (not nonnegative or value >= 0), "number")
    return value


def _estimate(stream):
    values = [_count(v, _UINT64_MAX) for v in _row(stream, "estimate", 5)]
    grid, points, memory = tuple(values[:3]), values[3], values[4]
    if points == _UINT64_MAX:
        _check(all(v == _UINT64_MAX for v in values), "estimate")
    elif points == 0:
        _check(all(v == 0 for v in values), "estimate")
    else:
        _check(all(n > 0 for n in grid) and math.prod(grid) == points and memory >= points, "estimate")
    return dict(grid=grid, points=points, bytes=memory)


def _metrics(stream):
    r = _row(stream, "metrics", 12)
    return dict(voxel_used=_scalar(r[0], nonnegative=True), suggested_voxel=_scalar(r[1], nonnegative=True),
                refinements=_count(r[2], 16), sharp_vertices=_count(r[3], _MAX_VERTICES),
                volume_change=_scalar(r[4]), bounds_change=_scalar(r[5], nonnegative=True),
                deviation_max=_scalar(r[6], nonnegative=True), deviation_mean=_scalar(r[7], nonnegative=True),
                coverage_max=_scalar(r[8], nonnegative=True), genus_before=_count(r[9], _MAX_CORNERS),
                genus_after=_count(r[10], _MAX_CORNERS), parts_joined=_count(r[11], _MAX_FACES))


def _measure(stream, tag):
    r = _row(stream, tag, 15)
    nv, nf = _count(r[0], _MAX_VERTICES), _count(r[1], _MAX_FACES)
    opens, non_manifold, conflicts = (_count(v, _MAX_CORNERS) for v in r[2:5])
    closed = bool(_count(r[5], 1))
    volume, area = _scalar(r[6]), _scalar(r[7], nonnegative=True)
    lo, hi = tuple(map(_scalar, r[8:11])), tuple(map(_scalar, r[11:14]))
    first_bad = _source(r[14], nv - 1)
    parts = _count(_row(stream, "parts", 1)[0], nf)
    _check(closed == (nf > 0 and opens == non_manifold == conflicts == 0), tag)
    _check(nv == 0 or all(a <= b for a, b in zip(lo, hi)), tag)
    part_of_face = [_count(_row(stream, "id", 1)[0], parts - 1) for _ in range(nf)]
    _check(len(set(part_of_face)) == parts, tag)
    part_genus, part_area, part_lo, part_hi = [], [], [], []
    for _ in range(parts):
        row = _row(stream, "part", 8)
        part_genus.append(_count(row[0], _MAX_CORNERS))
        part_area.append(_scalar(row[1], nonnegative=True))
        low, high = tuple(map(_scalar, row[2:5])), tuple(map(_scalar, row[5:8]))
        _check(all(a <= b for a, b in zip(low, high)), tag)
        part_lo.append(low)
        part_hi.append(high)
    return dict(vertices=nv, faces=nf, open_edges=opens, non_manifold=non_manifold,
                conflicts=conflicts, closed=closed, volume=volume, area=area, lo=lo, hi=hi,
                parts=parts, part_of_face=part_of_face, part_genus=part_genus, part_area=part_area,
                part_lo=part_lo, part_hi=part_hi, first_bad=first_bad)


def _decode(text, input_nv, input_nf):
    _check(isinstance(text, str) and len(text) <= _MAX_REPLY and text.isascii(), "size")
    stream = io.StringIO(text)
    head = _line(stream)
    if head[:2] == ["rejected", "input"]:
        _check(len(head) == 4 and not stream.read(1), "rejected input")
        invalid = _count(head[2], 4)
        _check(invalid > 0, "invalid")
        raise RemeshError(invalid, _source(head[3], max(input_nv, input_nf) - 1))
    if head == ["rejected", "output_limit"]:
        estimate = _estimate(stream)
        _check(not stream.read(1), "response tail")
        raise RemeshError(6, estimate=estimate, detail="output_limit")
    _check(len(head) == 6 and head[0] == "result", "result")
    status, invalid = _count(head[1], 2), _count(head[2], 8)
    _check((status == 2) == (invalid != 0), "status")
    bad = _source(head[3], _MAX_VERTICES - 1)
    nw, nl = _count(head[4], 3), _count(head[5], input_nf)
    estimate = _estimate(stream)
    metrics = _metrics(stream)
    before, after = _measure(stream, "before"), _measure(stream, "after")
    nv, nf = (_count(v, cap) for v, cap in zip(_row(stream, "mesh", 2), (_MAX_VERTICES, _MAX_FACES), strict=True))
    if status == 2:
        _check(nv == nf == 0, "rejected mesh")
    else:
        _check(before["closed"] and (before["vertices"], before["faces"]) == (input_nv, input_nf)
               and (after["vertices"], after["faces"]) == (nv, nf)
               and (after["closed"] or (status == 1 and nv == nf == 0))
               and estimate["points"] not in (0, _UINT64_MAX)
               and estimate["points"] <= _MAX_POINTS and estimate["bytes"] <= _MAX_BYTES
               and bad is None and metrics["voxel_used"] > 0 and metrics["sharp_vertices"] <= nv
               and metrics["genus_before"] == sum(before["part_genus"])
               and metrics["genus_after"] == sum(after["part_genus"]), "measure")
    vertices = [tuple(map(_scalar, _row(stream, "v", 3))) for _ in range(nv)]
    faces, face_source = [], []
    for _ in range(nf):
        row = _row(stream, "f", 5)
        face = tuple(_count(v, nv - 1) for v in row[:4])
        _check(len(set(face)) == 4, "quad")
        faces.append(face)
        face_source.append(_count(row[4], input_nf - 1))
    warnings = [_count(_row(stream, "warning", 1)[0], 2) for _ in range(nw)]
    lost = [_count(_row(stream, "lost", 1)[0], before["parts"] - 1) for _ in range(nl)]
    _check(len(set(warnings)) == nw and len(set(lost)) == nl and not stream.read(1), "response tail")
    report = dict(status=("done", "partial", "invalid")[status], invalid=invalid, bad=bad,
                  vertices=vertices, faces=faces, face_source=face_source,
                  before=before, after=after, estimate=estimate, warnings=warnings, lost_parts=lost, **metrics)
    if status == 2:
        raise RemeshError(invalid, bad, estimate, report=report)
    return report


def remesh(vertices, faces, *, voxel, **options):
    """Rebuild closed polygons as quads / 閉じた多角形を四角形へ組み直す.

    Positions and voxel size are in meters. sharp_angle is in radians.
    Report fields and warning numbers follow the kernel. A partial result
    can have no geometry when keep_shape is disabled and all parts vanish.
    """
    payload = _request(vertices, faces, voxel, options)
    try:
        response = query(payload)
    except (ValueError, RuntimeError) as exc:
        raise RuntimeError(_text("The remesh kernel did not complete", "再メッシュの計算が完了しませんでした")) from exc
    return _decode(response, len(vertices), len(faces))
