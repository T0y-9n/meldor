# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and inspect curve shapes using spline dictionaries and mesh arrays."""

from itertools import chain, pairwise

from .mesh_curve import (
    _Fields, _Reply, _array, _check, _choice, _encode_spline, _flag, _integer,
    _invalid, _real, _scalar, _uint, _values, _vector,
)

__all__ = (
    "bevel_curve", "curve_profile", "sample_curve_taper", "curve_bevel_list",
    "curve_path", "sample_curve_path", "fit_curve", "deform_curve",
)

_MAX_CONTROL = 16_384
_MAX_ROWS = 32_768
_MAX_VERTICES = 32_768
_MAX_SPLINES = 128
_MAX_WORK = 16_000_000
_MAX_WORDS = 16 * _MAX_CONTROL + 4 * _MAX_VERTICES + 6 * _MAX_SPLINES + 180
_MAX_FIT = 9_000_001
_TWIST = ("z_up", "minimum_twist")
_FILL = ("full", "half", "front", "back")
_TAPER = ("override", "multiply", "add")
_AXES = ("x", "y", "z", "-x", "-y", "-z")
_REJECTIONS = {
    "needs_blender": ("Use the native curve bevel for this path.", "この経路には標準のカーブベベルを使ってください。"),
    "operation": ("The curve operation is unknown.", "未対応の曲線操作です。"),
    "layout": ("The request fields are incomplete or out of order.", "要求の項目数または順序が正しくありません。"),
    "attributes": ("These spline attributes cannot be combined.", "このスプライン属性は組み合わせて使えません。"),
    "integer": ("An integer field is invalid.", "整数の項目が無効です。"),
    "counts": ("A count is outside its supported range.", "指定数が対応範囲外です。"),
    "flag": ("A flag must be zero or one.", "フラグには0か1を指定してください。"),
    "number": ("A number or knot sequence is invalid.", "数値またはノット列が無効です。"),
    "request_size": ("The curve request is too large.", "曲線の要求が大きすぎます。"),
    "budget": ("The curve exceeds the evaluation or output limit.", "曲線の計算量または出力数が上限を超えています。"),
    "response_size": ("The curve response exceeds the output limit.", "曲線の応答が出力上限を超えています。"),
    "curve_kind": ("Main curves must be poly or Bézier splines.", "主曲線にはポリまたはベジェを指定してください。"),
    "curve_invalid": ("The spline could not be evaluated for this operation.", "この操作でスプラインを評価できませんでした。"),
    "settings": ("The curve settings could not be applied.", "曲線の設定を適用できませんでした。"),
    "positions": ("Finite positions could not be calculated.", "有限な座標を計算できませんでした。"),
    "no_path": ("The curve has too few distinct points for sampling.", "位置を取得するには異なる曲線上の点が必要です。"),
    "engine": ("The curve calculation could not be completed.", "曲線の計算を完了できませんでした。"),
}


def _reject(code):
    _invalid(*_REJECTIONS[code], code=code)


class _ShapeReply(_Reply):
    def start_shape(self, operation, width, *, allow_no_path=False):
        fields = self._read(320)
        if fields[:1] == ["rejected"]:
            self.finish()
            _check(len(fields) == 2 and fields[1] in _REJECTIONS, "curve shape rejection")
            _reject(fields[1])
        statuses = {"0": "done"}
        if allow_no_path:
            statuses["1"] = "no_path"
        if operation == "deform":
            statuses["3"] = "needs_blender"
        _check(len(fields) == width + 3 and fields[0] == "result"
               and fields[1] in statuses and fields[2] == operation, "curve shape header")
        return statuses[fields[1]], fields[3:]


def _estimated_rows(spline, n, kind, resolution):
    cyclic = spline.get("cyclic", False) and n > 1
    segments = n if cyclic else n - 1
    if kind == "nurbs":
        return n * resolution + 1
    if kind == "catmull_rom":
        return segments * resolution + 1
    if kind != "bezier":
        return n
    if "types_left" not in spline:
        return n - segments + segments * resolution
    left = iter(spline["types_left"])
    first = next(left)
    incoming = chain(left, (first,)) if cyclic else left
    return n - segments + sum(
        1 if right == left == "vector" else resolution
        for right, left in zip(spline["types_right"], incoming)
    )


class _Request:
    def __init__(self, operation, words):
        self.fields = _Fields()
        self.controls = _MAX_CONTROL
        self.rows = _MAX_ROWS
        self.work = _MAX_WORK
        self.fields.add(("curve_shape", operation, *words))

    def add(self, words):
        self.fields.add(words)

    def spend(self, work):
        if work > self.work:
            _reject("budget")
        self.work -= work

    def spline(self, spline, *, main=False, smooth=0.0):
        if isinstance(spline, dict) and "positions" in spline:
            points = _array(spline["positions"], "positions", 1, _MAX_CONTROL)
            if len(points) > self.controls:
                _reject("budget")
        _, body, n = _encode_spline(spline)
        kind = spline.get("kind", "poly")
        if main and kind not in ("poly", "bezier"):
            _reject("curve_kind")
        knots = spline.get("knots", ())
        if any(a > b for a, b in pairwise(knots)):
            _reject("number")
        resolution = spline.get("resolution", 12)
        rows = _estimated_rows(spline, n, kind, resolution)
        if rows > self.rows:
            _reject("budget")
        if kind == "nurbs":
            cost = spline.get("order", 4) ** 2
        else:
            cost = 1 + int(resolution * smooth) if main and rows >= 3 else 1
        self.spend(rows * cost + len(spline.get("normals", ())))
        self.controls -= n
        self.rows -= rows
        self.fields.add((body,))
        return rows

    def main(self, splines, smooth, *, all_splines=False):
        if isinstance(splines, dict):
            splines = (splines,)
        splines = _array(splines, "splines", 1, _MAX_SPLINES)
        self.add((str(len(splines)),))
        return [
            self.spline(spline, main=True, smooth=smooth if all_splines or i == 0 else 0.0)
            for i, spline in enumerate(splines)
        ]

    def reply(self):
        if self.fields.count > _MAX_WORDS + 1:
            _reject("request_size")
        return _ShapeReply(self.fields.stream.getvalue())


def _twist(mode, smooth):
    return str(_choice(mode, _TWIST, "twist_mode")), _scalar(smooth, "twist_smooth", 0, 1000)


def _style(depth, resolution, extrude, fill, scale):
    sx, sy = _array(scale, "bevel_object_scale", 2, 2)
    return (
        _scalar(depth, "bevel_depth", 0),
        _integer(resolution, "bevel_resolution", 0, 1024),
        _scalar(extrude, "extrude"),
        str(_choice(fill, _FILL, "fill_mode")),
        _scalar(sx, "bevel_object_scale"),
        _scalar(sy, "bevel_object_scale"),
    )


def _profile_width(depth, resolution, extrude, fill):
    if not depth:
        return 2 if extrude else 0
    if fill == "full":
        return 4 * resolution + 6 if extrude else 2 * resolution + 4
    if fill == "half":
        return 2 * resolution + 3 + bool(extrude)
    return resolution + 2 + bool(extrude)


def _positions(reply, count):
    return [_values(row) for row in reply.indexed("v", count, 3)]


def _bevel_result(reply, estimates, width_limit, exact_width, closed_profile):
    _, (nv, nf, ns) = reply.start_shape("bevel", 3)
    nv = _uint(nv, _MAX_VERTICES, 1)
    nf = _uint(nf, nv)
    ns = _uint(ns, len(estimates), len(estimates))
    vertices = _positions(reply, nv)
    faces, sources = [], []
    for row in reply.indexed("f", nf, 5):
        face = tuple(_uint(word, nv - 1) for word in row[:4])
        _check(len(set(face)) == 4, "bevel face corners")
        faces.append(face)
        sources.append(_uint(row[4], ns - 1))
    rings = []
    for i, row in enumerate(reply.indexed("r", ns, 3)):
        first = _uint(row[0], nv - 1)
        count = _uint(row[1], estimates[i], 1)
        cyclic = bool(_uint(row[2], 1))
        _check(not cyclic or count > 1, "bevel ring cycle")
        rings.append(dict(first_vertex=first, ring_count=count, cyclic=cyclic))
    reply.finish()

    nr = sum(ring["ring_count"] for ring in rings)
    width, remainder = divmod(nv, nr)
    _check(not remainder and 1 <= width <= width_limit
           and (not exact_width or width == width_limit), "bevel ring width")
    end = 0
    ends = []
    expected_faces = []
    columns = width if closed_profile and width > 1 else width - 1
    for ring in rings:
        _check(ring["first_vertex"] == end, "bevel ring offsets")
        count = ring["ring_count"]
        segments = count if ring["cyclic"] and count > 2 else count - 1
        expected_faces.append(segments * columns)
        end += count * width
        ends.append(end)
    _check(sum(expected_faces) == nf, "bevel face count")
    for face, source in zip(faces, sources, strict=True):
        start = rings[source]["first_vertex"]
        _check(all(start <= vertex < ends[source] for vertex in face), "bevel face source")
        expected_faces[source] -= 1
    _check(not any(expected_faces), "bevel face counts by spline")
    return dict(status="done", positions=vertices, faces=faces, face_sources=sources, rings=rings)


def bevel_curve(splines, *, bevel_depth=0.0, bevel_resolution=4, extrude=0.0, fill_mode="full",
                offset=1.0, use_radius=True, taper=None, taper_mode="override", bevel_object=None,
                bevel_object_scale=(1.0, 1.0), twist_mode="minimum_twist", twist_smooth=0.0):
    """Return a beveled or extruded shape. / ベベルまたは押し出した形状を返します。"""
    words = (
        *_twist(twist_mode, twist_smooth),
        *_style(bevel_depth, bevel_resolution, extrude, fill_mode, bevel_object_scale),
        _scalar(offset, "offset"), _flag(use_radius, "use_radius"),
        str(_choice(taper_mode, _TAPER, "taper_mode")),
        str(int(taper is not None)), str(int(bevel_object is not None)),
    )
    req = _Request("bevel", words)
    estimates = req.main(splines, twist_smooth, all_splines=True)
    if taper is not None:
        req.spend(req.spline(taper) * len(estimates))
    width = (req.spline(bevel_object) if bevel_object is not None
             else max(1, _profile_width(bevel_depth, bevel_resolution, extrude, fill_mode)))
    if sum(estimates) * width > _MAX_VERTICES:
        _reject("budget")
    closed_profile = (bevel_object.get("cyclic", False) if bevel_object is not None
                      else bool(bevel_depth) and fill_mode == "full")
    return _bevel_result(req.reply(), estimates, width, bevel_object is None, closed_profile)


def curve_profile(*, bevel_depth=0.0, bevel_resolution=4, extrude=0.0, fill_mode="full",
                  bevel_object=None, bevel_object_scale=(1.0, 1.0)):
    """Return the bevel section. / ベベルの断面を返します。"""
    custom = bevel_object is not None
    req = _Request("profile", (*_style(bevel_depth, bevel_resolution, extrude, fill_mode, bevel_object_scale),
                              str(int(custom))))
    width = (req.spline(bevel_object) if custom
             else _profile_width(bevel_depth, bevel_resolution, extrude, fill_mode))
    reply = req.reply()
    _, (nv, cyclic) = reply.start_shape("profile", 2)
    nv = _uint(nv, width, 1 if custom else width)
    cyclic = bool(_uint(cyclic, int(nv > 1)))
    positions = _positions(reply, nv)
    reply.finish()
    return dict(status="done", positions=positions, cyclic=cyclic)


def sample_curve_taper(taper, *, factor):
    """Return the taper height at a width fraction. / 幅の割合に対応するテーパーの高さを返します。"""
    req = _Request("taper", (_scalar(factor, "factor", 0, 1),))
    req.spline(taper)
    reply = req.reply()
    _, (height,) = reply.start_shape("taper", 1)
    height = _real(height)
    reply.finish()
    return dict(status="done", height=height)


def _quaternion(values):
    _check(abs(sum(value * value for value in values) - 1) <= 1e-6, "curve frame quaternion")
    return values


def _frames(reply, n):
    out = dict(positions=[], directions=[], quaternions=[], radius=[], tilt=[])
    for row in reply.indexed("b", n, 12):
        values = _values(row)
        out["positions"].append(values[:3])
        out["directions"].append(values[3:6])
        out["quaternions"].append(_quaternion(values[6:10]))
        out["radius"].append(values[10])
        out["tilt"].append(values[11])
    reply.finish()
    return out


def curve_bevel_list(spline, *, twist_mode="minimum_twist", twist_smooth=0.0):
    """Return the profile frames for one spline. / 1本の曲線の断面姿勢を返します。"""
    req = _Request("bevel_list", _twist(twist_mode, twist_smooth))
    limit = req.spline(spline, main=True, smooth=twist_smooth)
    reply = req.reply()
    _, (n, cyclic) = reply.start_shape("bevel_list", 2)
    n = _uint(n, limit, 1)
    cyclic = bool(_uint(cyclic, int(n > 1)))
    return dict(status="done", cyclic=cyclic, **_frames(reply, n))


def curve_path(splines, *, twist_mode="minimum_twist", twist_smooth=0.0):
    """Return path frames and length. / 経路の姿勢と全長を返します。"""
    req = _Request("path", _twist(twist_mode, twist_smooth))
    estimates = req.main(splines, twist_smooth)
    reply = req.reply()
    status, (n, cyclic, ignored, length) = reply.start_shape("path", 4, allow_no_path=True)
    n = _uint(n, estimates[0])
    cyclic = bool(_uint(cyclic, int(n > 1)))
    ignored = _uint(ignored, len(estimates) - 1, len(estimates) - 1)
    length = _real(length)
    if status == "done":
        _check(n >= 2 and length > 0, "curve path size/length")
    else:
        _check(n <= 1 and length == 0, "unavailable curve path")
    return dict(status=status, cyclic=cyclic, ignored_splines=ignored, total_length=length, **_frames(reply, n))


def sample_curve_path(splines, *, factor, twist_mode="minimum_twist", twist_smooth=0.0):
    """Return a frame at a path fraction. / 経路の割合に対応する姿勢を返します。"""
    req = _Request("sample", (_scalar(factor, "factor"), *_twist(twist_mode, twist_smooth)))
    estimates = req.main(splines, twist_smooth)
    reply = req.reply()
    _, (cyclic, ignored) = reply.start_shape("sample", 2)
    cyclic = bool(_uint(cyclic, 1))
    ignored = _uint(ignored, len(estimates) - 1, len(estimates) - 1)
    first, second, *fields = reply.row("s", 15)
    first, second = (_uint(word, estimates[0] - 1) for word in (first, second))
    _check(second == first + 1 or (cyclic and first > 0 and second == 0), "curve sample segment")
    values = _values(fields)
    if cyclic or 0 <= factor <= 1:
        _check(0 <= values[0] <= 1, "curve sample fraction")
    reply.finish()
    return dict(status="done", cyclic=cyclic, ignored_splines=ignored, first=first, second=second,
                fraction=values[0], position=values[1:4], direction=values[4:7],
                quaternion=_quaternion(values[7:11]), radius=values[11], tilt=values[12])


def fit_curve(splines, *, step, extent=0.0, twist_mode="minimum_twist", twist_smooth=0.0):
    """Return ordinary and fully contained copy counts. / 通常個数と全体が収まる個数を返します。"""
    req = _Request("fit", (_scalar(step, "step", 0), _scalar(extent, "extent", 0),
                           *_twist(twist_mode, twist_smooth)))
    estimates = req.main(splines, twist_smooth)
    reply = req.reply()
    status, (count, inside, ignored, length) = reply.start_shape("fit", 4, allow_no_path=True)
    count = _uint(count, _MAX_FIT, 1)
    inside = _uint(inside, count)
    ignored = _uint(ignored, len(estimates) - 1, len(estimates) - 1)
    length = _real(length)
    if status == "done":
        _check(length > 0, "fit path length")
    else:
        _check(length == 0 and count == 1 and inside == int(extent == 0), "unavailable fit path")
    _check((extent > 0 or inside == count) and (step > 1e-6 or count == 1), "fit counts")
    reply.finish()
    return dict(status=status, count=count, inside=inside, ignored_splines=ignored, total_length=length)


def _deform_result(reply, positions, ns):
    status, (count,) = reply.start_shape("deform", 1, allow_no_path=True)
    n = _uint(count, len(positions), len(positions))
    passed, moved, folds, worst, before, past, wrapped, ignored = reply.row("checks", 8)
    moved = _uint(moved, n)
    checks = dict(passed=bool(_uint(passed, 1)), moved=moved, folds=_uint(folds, moved),
                  worst_fold=_real(worst), before_start=_uint(before, moved), past_end=_uint(past, moved),
                  wrapped=_uint(wrapped, moved), ignored_splines=_uint(ignored, ns - 1, ns - 1))
    displaced = checks["before_start"] + checks["past_end"] + checks["wrapped"]
    passed = status == "done" and not (displaced or checks["folds"])
    _check(displaced <= moved and checks["passed"] == passed and checks["worst_fold"] >= 0
           and (moved > 0 or checks["worst_fold"] == 0)
           and (not checks["wrapped"] or not (checks["before_start"] or checks["past_end"]))
           and (checks["worst_fold"] >= 1) == bool(checks["folds"]), "curve deformation checks")
    out = _positions(reply, n)
    reply.finish()
    if status in ("no_path", "needs_blender"):
        _check(not moved and checks["worst_fold"] == 0
               and all(tuple(point) == result for point, result in zip(positions, out, strict=True)),
               "unavailable deformation path")
    return dict(status=status, positions=out, checks=checks)


def deform_curve(splines, positions, *, axis="x", stretch=False, bounds_clamp=False, use_radius=True,
                 weights=None, invert_weights=False, twist_mode="minimum_twist", twist_smooth=0.0):
    """Bend positions and report deformation checks. / 頂点を経路に沿って変形し、検査結果を返します。"""
    positions = _array(positions, "positions", 1, _MAX_VERTICES)
    n = len(positions)
    weighted = weights is not None
    if weighted:
        weights = _array(weights, "weights", n, n)
    req = _Request("deform", (
        str(_choice(axis, _AXES, "axis")), _flag(stretch, "stretch"), _flag(bounds_clamp, "bounds_clamp"),
        _flag(use_radius, "use_radius"), _flag(invert_weights, "invert_weights"), str(int(weighted)), str(n),
        *_twist(twist_mode, twist_smooth),
    ))
    estimates = req.main(splines, twist_smooth)
    for point in positions:
        req.add(_vector(point, "positions"))
    if weighted:
        for weight in weights:
            req.add((_scalar(weight, "weights", 0, 1),))
    return _deform_result(req.reply(), positions, len(estimates))
