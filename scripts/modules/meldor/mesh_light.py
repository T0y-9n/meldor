# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure direct light and plan rigs in world coordinates, metres and radians."""

from math import isfinite, pi, tau
from struct import Struct

from .dispatch import query


_REAL = Struct(">d")
_KINDS = ("point", "spot", "area", "sun")
_ROLES = ("none", "key", "fill", "back")
_SHAPES = ("rect", "disk")
_UP = (0, 0, 1)
_LAMP = dict(position=(0, 0, 0), direction=(0, 0, -1), axis_u=(1, 0, 0), shape="rect",
             size_u=0.25, size_v=0.25, power=10, color=(1, 1, 1), spot_angle=pi / 4,
             spot_blend=0.15, role="none")
_RIG = dict(key_azimuth=tau / 8, key_elevation=tau * 35 / 360,
            fill_azimuth=-tau / 6, fill_elevation=0, back_azimuth=tau * 160 / 360,
            back_elevation=tau / 8, distance=3, size=1, key_irradiance=pi,
            fill_ratio=265 / 540, back_ratio=690 / 540)
_REPORT = dict(albedo=0.8, white=16.3, shadow_samples=4, black_share=0.02,
               outline_share=0.3, max_fill_over_key=1, max_black=0.1)
_CAMERA = dict(width=96, height=72)
_REASONS = (
    ("request_layout operation version truncated trailing_data",
     "Check the lighting command and its fields.", "照明の操作名と入力項目を確認してください。"),
    ("integer range real coordinate",
     "Check the numeric values and their limits.", "数値の形式と範囲を確認してください。"),
    ("mesh_counts face_size repeated_vertex corner_count geometry",
     "Check the mesh vertices and faces.", "メッシュの頂点と面を確認してください。"),
    ("image_size camera settings",
     "Check the camera and inspection settings.", "カメラと照明検査の設定を確認してください。"),
    ("light_value rig scale normal",
     "Check the light, rig, scale or surface normal.", "光源、三灯の配置、縮尺、法線を確認してください。"),
    ("work_limit allocation report irradiance request_size",
     "Check the inputs or reduce the mesh or sample count.", "入力を確認し、面数やサンプル数を減らしてください。"),
)
_ERRORS = {key: (en, ja) for codes, en, ja in _REASONS for key in codes.split()}


def _fail(reason):
    en, ja = _ERRORS.get(reason, ("The lighting response is invalid.", "照明計算の応答が不正です。"))
    exc = ValueError(f"{en} / {ja} ({reason})")
    exc.reason_en, exc.reason_ja = en, ja
    exc.diagnostic = {"stage": "lighting", "reason": reason}
    raise exc


def _fields(data, defaults, reason, required=()):
    if (not isinstance(data, dict) or any(k not in data for k in required)
            or any(k not in defaults and k not in required for k in data)):
        _fail(reason)
    return {**defaults, **data}


def _count(value, limit, minimum=0):
    if type(value) is not int or not minimum <= value <= limit:
        _fail("range")
    return str(value)


def _scalar(value):
    if type(value) not in (int, float):
        _fail("real")
    try:
        if isfinite(value):
            return _REAL.pack(value).hex()
    except OverflowError:
        pass
    _fail("real")


def _vector(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        _fail("coordinate")
    return " ".join(map(_scalar, value))


def _enum(value, choices):
    if not isinstance(value, str) or value not in choices:
        _fail("light_value")
    return str(choices.index(value))


def _light(value):
    lamp = _fields(value, _LAMP, "light_value", ("kind",))
    return " ".join((
        _enum(lamp["kind"], _KINDS), _vector(lamp["position"]), _vector(lamp["direction"]),
        _vector(lamp["axis_u"]), _enum(lamp["shape"], _SHAPES), _scalar(lamp["size_u"]),
        _scalar(lamp["size_v"]), _scalar(lamp["power"]), _vector(lamp["color"]),
        _scalar(lamp["spot_angle"]), _scalar(lamp["spot_blend"]), _enum(lamp["role"], _ROLES),
    ))


def _lights(lights):
    if not isinstance(lights, (tuple, list)) or len(lights) > 64:
        _fail("light_value")
    return "\n".join((str(len(lights)), *map(_light, lights)))


def _geometry(mesh):
    if not isinstance(mesh, dict):
        _fail("geometry")
    points, faces = mesh.get("positions"), mesh.get("faces")
    if (not isinstance(points, (list, tuple)) or not 3 <= len(points) <= 65_536
            or not isinstance(faces, (list, tuple)) or not 1 <= len(faces) <= 21_845):
        _fail("mesh_counts")
    count = 0
    polygons = []
    for face in faces:
        if not isinstance(face, (list, tuple)) or not 3 <= len(face) <= 96:
            _fail("face_size")
        count += len(face)
        if count > 196_608:
            _fail("corner_count")
        indices = [_count(i, len(points) - 1) for i in face]
        if len(set(indices)) != len(indices):
            _fail("repeated_vertex")
        polygons.append(" ".join((str(len(face)), *indices)))
    if count - 2 * len(faces) > 65_536:
        _fail("work_limit")
    return "\n".join((f"{len(points)} {len(faces)} {count}", *map(_vector, points), *polygons))


def _require(ok):
    if not ok:
        _fail("result")


def _integer(word, maximum):
    _require(word.isascii() and word.isdecimal() and len(word) <= 6)
    value = int(word)
    _require(value <= maximum)
    return value


def _number(word):
    _require(len(word) == 16 and all(c in "0123456789abcdef" for c in word))
    value = _REAL.unpack(bytes.fromhex(word))[0]
    _require(isfinite(value))
    return value


def _xyz(row, index):
    return tuple(_number(v) for v in row[index:index + 3])


def _send(op, *lines):
    payload = "\n".join(("light 1", op, *lines))
    if len(payload) > 8 * 1024 * 1024:
        _fail("request_size")
    reply = query(payload)
    _require(isinstance(reply, str) and 0 < len(reply) <= 24 * 1024 and reply.isascii())
    rows = [line.split() for line in reply.splitlines()]
    _require(rows and all(rows))
    if rows[0][0] == "rejected":
        _require(len(rows) == 1 and len(rows[0]) == 2)
        _fail(rows[0][1] if rows[0][1] in _ERRORS else "result")
    return rows


def _read_lights(rows, expected):
    _require(rows[0] == ["lights", str(expected)] and len(rows) == expected + 1)
    result = []
    for row in rows[1:]:
        _require(len(row) == 21 and row[0] == "l")
        lamp = dict(kind=_KINDS[_integer(row[1], 3)], position=_xyz(row, 2),
                    direction=_xyz(row, 5), axis_u=_xyz(row, 8), shape=_SHAPES[_integer(row[11], 1)],
                    size_u=_number(row[12]), size_v=_number(row[13]), power=_number(row[14]),
                    color=_xyz(row, 15), spot_angle=_number(row[18]), spot_blend=_number(row[19]),
                    role=_ROLES[_integer(row[20], 3)])
        _require(lamp["power"] >= 0 and min(lamp["color"]) >= 0)
        result.append(lamp)
    return result


def three_point_lights(center, radius, camera, *, up=_UP, **settings):
    """Plan three area lights without changing the scene. The camera argument is a position."""
    options = _fields(settings, _RIG, "rig")
    rows = _send("rig", _vector(center), _scalar(radius), _vector(camera), _vector(up),
                 *(_scalar(options[key]) for key in _RIG))
    result = _read_lights(rows, 3)
    _require([lamp["role"] for lamp in result] == ["key", "fill", "back"])
    return result


def rescale_lights(lights, pivot, factor):
    """Rescale a rig around a point, preserving irradiance at corresponding points."""
    rows = _send("rescale", _vector(pivot), _scalar(factor), _lights(lights))
    return _read_lights(rows, len(lights))


def light_irradiance(light, point, normal, *, mesh=None, shadow_samples=4):
    """Return linear RGB irradiance. Pass world-space polygons to test occlusion."""
    rows = _send("irradiance", _vector(point), _vector(normal), _count(shadow_samples, 64),
                 "0" if mesh is None else "1", _light(light), "" if mesh is None else _geometry(mesh))
    _require(len(rows) == 1 and len(rows[0]) == 4 and rows[0][0] == "irradiance")
    result = _xyz(rows[0], 1)
    _require(min(result) >= 0)
    return result


def lighting_report(mesh, lights, camera, **settings):
    """Measure coverage and exposure. A completed report may fail the lighting checks."""
    c = _fields(camera, _CAMERA, "camera", ("position", "target", "up", "fov"))
    width, height = c["width"], c["height"]
    size = [_count(side, 512, 1) for side in (width, height)]
    if width * height > 65_536:
        _fail("image_size")
    opts = _fields(settings, _REPORT, "settings")
    fields = [_count(opts[k], 64) if k == "shadow_samples" else _scalar(opts[k]) for k in _REPORT]
    rows = _send("report", _vector(c["position"]), _vector(c["target"]), _vector(c["up"]),
                 _scalar(c["fov"]), *size, *fields, _lights(lights), _geometry(mesh))
    n = len(lights)
    r = rows[0]
    _require(n and len(rows) == n + 2 and len(r) == 16 and r[0] == "report" and _integer(r[14], 64) == n)
    visible = _integer(r[1], width * height)
    shadow = _integer(r[4], visible)
    outline = _integer(r[9], visible)
    shares = []
    for s in rows[1:-1]:
        _require(len(s) == 5 and s[0] == "s")
        lit = _integer(s[1], visible)
        mean, share, peak = _xyz(s, 2)
        _require(mean >= 0 and 0 <= share <= 1 and peak >= 0)
        shares.append(dict(lit=lit, mean=mean, share=share, peak=peak))
    _require(rows[-1][0] == "inside" and len(rows[-1]) == _integer(r[15], n) + 1)
    inside = [_integer(i, n - 1) for i in rows[-1][1:]]
    _require(len(set(inside)) == len(inside))
    result = dict(status="done", visible=visible, key=_integer(r[2], n - 1),
                  fill_over_key=_number(r[3]), key_shadow=shadow, black=_integer(r[5], shadow),
                  black_facing=_xyz(r, 6), outline=outline, outline_back=_integer(r[10], outline),
                  over_white=_integer(r[11], visible), key_not_strongest=bool(_integer(r[12], 1)),
                  passed=bool(_integer(r[13], 1)), lights=shares, inside=inside)
    _require(result["fill_over_key"] >= 0 and (not result["passed"] or (visible > 0 and not inside)))
    return result
