# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate a mesh from arrays / 配列から新しいメッシュを生成する。

mesh["face_sources"] lists the zero-based input face for each output face.
Thickness walls take their source from the incident input face.
mesh["face_sources"] は出力面順の0始まりの元面番号。厚みの側面は隣接元面の番号。
"""

import io
import math
import struct

from .dispatch import query


_COORD = 1_000_000
_MAX_REQUEST = 32 * 1024 * 1024 - 1
_MAX_RESPONSE = 64 * 1024 * 1024
_MAX_VERTICES_IN = _MAX_FACES_IN = 100_000
_MAX_CORNERS_IN = 400_000
_MAX_VERTICES = 300_000
_MAX_CORNERS = 800_000
_MAX_FACE = 256
_MAX_UVS = 4
_HEX = frozenset("0123456789abcdef")

# Field order is the wire order.
_SETTINGS = {
    "mirror": (
        ("axes", (True, False, False), "axes"), ("frame", None, "matrix"),
        ("merge", True, "flag"), ("merge_distance", 0.001, "distance"),
        ("bisect", (False, False, False), "axes"),
        ("bisect_flip", (False, False, False), "axes"),
        ("bisect_distance", 0.001, "distance"),
        ("mirror_u", False, "flag"), ("mirror_v", False, "flag"),
        ("uv_offset", (0, 0), 2), ("uv_offset_copy", (0, 0), 2),
    ),
    "array": (
        ("count", 2, "copies"), ("fit_length", 0.0, "distance"),
        ("use_relative", True, "flag"), ("relative", (1, 0, 0), 3),
        ("use_constant", False, "flag"), ("constant", (0, 0, 0), 3),
        ("object", None, "matrix"), ("merge", False, "flag"),
        ("merge_distance", 0.01, "distance"), ("merge_first_last", False, "flag"),
        ("uv_offset", (0, 0), 2),
    ),
    "solidify": (
        ("thickness", 0.01, "coord"), ("offset", -1.0, "offset"),
        ("even", False, "flag"), ("rim", True, "flag"), ("flip", False, "flag"),
    ),
    "split": (
        ("by_angle", True, "flag"), ("angle", math.pi / 6, "angle"),
        ("by_sharp", True, "flag"),
    ),
}
_RANGES = {"coord": (-_COORD, _COORD), "distance": (0, _COORD),
           "angle": (0, math.pi), "offset": (-1, 1)}
_REPORT = ("merged", "removed_faces", "boundary_edges", "nonmanifold_edges",
           "closed", "near_misses", "inverted_faces", "cut_faces")
_REASONS = {
    "option": ("Unknown setting", "未対応の設定です"),
    "settings": ("Invalid setting", "設定が無効です"),
    "operation": ("Unknown generation operation", "未対応の生成操作です"),
    "version": ("Unsupported request version", "未対応の要求版です"),
    "layout": ("Malformed mesh request", "メッシュ要求の形式が無効です"),
    "integer": ("Malformed integer", "整数の形式が無効です"),
    "count": ("Invalid element count or length", "要素数または列の長さが無効です"),
    "number": ("Expected a finite number in range", "範囲内の有限な実数を指定してください"),
    "face": ("Invalid face corners or vertex indices", "面の角数または頂点番号が無効です"),
    "edge": ("Invalid sharp edge endpoints", "シャープ指定の両端が無効です"),
    "budget": ("Mesh or work limit exceeded", "メッシュの規模または作業量が上限を超えています"),
    "transformed": ("Transformed coordinates exceed the mesh range", "変換後の座標がメッシュの範囲を超えています"),
    "unsafe": ("The generated mesh is unsafe to adopt", "生成したメッシュを安全に採用できません"),
    "output": ("The generated mesh failed validation", "生成結果のメッシュ検査に失敗しました"),
}
_KERNEL_REASONS = (
    None, _REASONS["settings"], _REASONS["count"],
    _REASONS["number"], _REASONS["face"], _REASONS["budget"],
)


def _reject(code, invalid, bad=None, field=None):
    en, ja = _KERNEL_REASONS[invalid] if code == "kernel" else _REASONS[code]
    message = f"{en} / {ja}"
    if field is not None:
        message += f" ({field})"
    if bad is not None:
        message += f" [{bad}]"
    error = ValueError(message)
    error.code, error.invalid, error.bad = code, invalid, bad
    error.reason_en, error.reason_ja = en, ja
    raise error


def _sequence(value, minimum, maximum, field, *, code="count", invalid=2, bad=None):
    if type(value) not in (tuple, list) or not minimum <= len(value) <= maximum:
        _reject(code, invalid, bad, field)
    return len(value)


def _index(value, high, field, code, invalid, bad=None):
    if type(value) is not int or not 0 <= value < high:
        _reject(code, invalid, bad, field)
    return value


def _real(value, low, high, field, invalid=3, bad=None):
    if type(value) not in (int, float) or not low <= value <= high:
        _reject("number", invalid, bad, field)
    return struct.pack(">d", value).hex()


def _vector(value, size, field, invalid=3, bad=None):
    _sequence(value, size, size, field, code="number", invalid=invalid, bad=bad)
    return [_real(component, -_COORD, _COORD, field, invalid, bad) for component in value]


def _flag(value, field):
    if type(value) is not bool:
        _reject("settings", 1, field=field)
    return "1" if value else "0"


def _setting_words(operation, options):
    words = []
    for field, default, kind in _SETTINGS[operation]:
        value = options.pop(field, default)
        if kind == "flag":
            words.append(_flag(value, field))
        elif kind == "axes":
            _sequence(value, 3, 3, field, code="settings", invalid=1)
            words.extend(_flag(flag, field) for flag in value)
        elif kind == "matrix":
            words.append("0" if value is None else "1")
            if value is not None:
                _sequence(value, 4, 4, field, code="settings", invalid=1)
                for row in value:
                    words.extend(_vector(row, 4, field, 1))
                if tuple(value[3]) != (0, 0, 0, 1):
                    _reject("settings", 1, field=field)
        elif kind == "copies":
            if type(value) is not int or not 1 <= value <= 1024:
                _reject("settings", 1, field=field)
            words.append(str(value))
        elif type(kind) is int:
            words.extend(_vector(value, kind, field, 1))
        else:
            words.append(_real(value, *_RANGES[kind], field, 1))
    if options:
        _reject("option", 1, field=min(options))
    return words


def _request(operation, positions, faces, uvs, sharp, options):
    nv = _sequence(positions, 0, _MAX_VERTICES_IN, "positions")
    nf = _sequence(faces, 0, _MAX_FACES_IN, "faces")
    nu = _sequence(uvs, 0, _MAX_UVS, "uvs")
    ns = _sequence(sharp, 0, _MAX_CORNERS_IN, "sharp")
    nc = 0
    for f, face in enumerate(faces):
        nc += _sequence(face, 3, _MAX_FACE, "faces", code="face", invalid=4, bad=f)
        if nc > _MAX_CORNERS_IN:
            _reject("budget", 5, field="corners")
    for layer in uvs:
        _sequence(layer, nc, nc, "uvs")

    settings = _setting_words(operation, options)
    stream = io.StringIO()
    stream.write(" ".join(("generate", "1", operation, str(nv), str(nf), str(nc),
                           str(nu), str(ns), *settings)))

    def append(words):
        row = " " + " ".join(words)
        if stream.tell() + len(row) > _MAX_REQUEST:
            _reject("budget", 5, field="request")
        stream.write(row)

    for v, position in enumerate(positions):
        append(_vector(position, 3, "positions", bad=v))
    for f, face in enumerate(faces):
        indices = [_index(i, nv, "faces", "face", 4, f) for i in face]
        if len(set(indices)) != len(indices):
            _reject("face", 4, f, "faces")
        append([str(len(indices)), *(str(i) for i in indices)])
    for layer in uvs:
        for uv in layer:
            append(_vector(uv, 2, "uvs"))
    for edge in sharp:
        _sequence(edge, 2, 2, "sharp", code="edge")
        a, b = (_index(i, nv, "sharp", "edge", 2) for i in edge)
        if a == b:
            _reject("edge", 2, field="sharp")
        append((str(a), str(b)))
    return stream.getvalue(), nv, nf, nu


def _require(condition, field):
    if not condition:
        raise RuntimeError(f"Invalid generation reply / メッシュ生成の応答が無効です ({field})")


def _row(stream, tag, count):
    limit = 8 * _MAX_CORNERS if tag == "f" else 512
    line = stream.readline(limit + 1)
    _require(0 < len(line) <= limit, tag)
    row = line.split()
    _require(row and row[0] == tag and (count is None or len(row) == count + 1), tag)
    return row[1:]


def _uint(token, maximum, minimum=0):
    _require(0 < len(token) <= 9 and token.isdecimal(), "integer")
    value = int(token)
    _require(minimum <= value <= maximum, "integer range")
    return value


def _decode_vector(fields):
    vector = []
    for field in fields:
        _require(len(field) == 16 and all(c in _HEX for c in field), "binary64")
        value = struct.unpack(">d", bytes.fromhex(field))[0]
        _require(-_COORD <= value <= _COORD, "coordinate range")
        vector.append(value)
    return tuple(vector)


def _decode(response, operation, nv_in, nf_in, nu_in):
    _require(type(response) is str and 0 < len(response) <= _MAX_RESPONSE
             and response.isascii() and "\0" not in response, "size or encoding")
    stream = io.StringIO(response)
    if response.startswith("generate_rejected "):
        version, code, reason, bad_word = _row(stream, "generate_rejected", 4)
        _require(version == "1" and (code in _REASONS or code == "kernel")
                 and stream.read(1) == "", "rejection")
        invalid = _uint(reason, 5, 0 if code == "unsafe" else 1)
        _require((invalid == 0) == (code == "unsafe"), "rejection reason")
        bad = None if bad_word == "-" else _uint(bad_word, 50_000_000)
        _reject(code, invalid, bad)

    header = _row(stream, "generated", 15)
    _require(header[:2] == ["1", operation], "version or operation")
    nv = _uint(header[2], _MAX_VERTICES)
    nf = _uint(header[3], _MAX_CORNERS // 3)
    nc = _uint(header[4], _MAX_CORNERS, 3 * nf)
    nu = _uint(header[5], _MAX_UVS)
    ns = _uint(header[6], _MAX_CORNERS)
    _require(nu == nu_in and (nv > 0 or nc == ns == 0), "mesh counts")
    minimum_rows = nv + nf + nu * nc + ns
    _require(minimum_rows <= len(response), "row count")

    maxima = (_MAX_VERTICES, _MAX_CORNERS, nc, nc, 1, 128_000_000, nf, _MAX_CORNERS)
    report = {name: _uint(word, maximum)
              for name, word, maximum in zip(_REPORT, header[7:], maxima, strict=True)}
    report["closed"] = bool(report["closed"])
    _require(not report["closed"] or (nf and report["boundary_edges"] == report["nonmanifold_edges"] == 0),
             "closed mesh")

    positions, vertex_source = [], []
    for _ in range(nv):
        source, *xyz = _row(stream, "v", 4)
        vertex_source.append(None if source == "-" else _uint(source, nv_in - 1))
        positions.append(_decode_vector(xyz))

    faces, face_sources = [], []
    left = nc
    for _ in range(nf):
        row = _row(stream, "f", None)
        _require(len(row) >= 5, "face")
        source, size, *corners = row
        face_sources.append(_uint(source, nf_in - 1))
        _require(_uint(size, left, 3) == len(corners), "face size")
        face = tuple(_uint(v, nv - 1) for v in corners)
        _require(len(set(face)) == len(face), "duplicate face vertex")
        faces.append(face)
        left -= len(face)
    _require(left == 0, "corner count")

    uvs = [[_decode_vector(_row(stream, "uv", 2)) for _ in range(nc)] for _ in range(nu)]
    sharp = []
    for _ in range(ns):
        a, b = (_uint(v, nv - 1) for v in _row(stream, "sharp", 2))
        _require(a != b, "sharp edge")
        sharp.append((a, b))
    _require(stream.read(1) == "", "trailing data")
    mesh = dict(positions=positions, faces=faces, uvs=uvs, sharp=sharp, face_sources=face_sources)
    return dict(status="done", mesh=mesh, vertex_source=vertex_source,
                face_source=face_sources, report=report)


def _generate(operation, positions, faces, uvs, sharp, options):
    command, nv, nf, nu = _request(operation, positions, faces, uvs, sharp, options)
    try:
        response = query(command)
    except (ValueError, RuntimeError, OSError) as error:
        raise RuntimeError("Mesh generation query failed / メッシュ生成の照会に失敗しました") from error
    return _decode(response, operation, nv, nf, nu)


def mirror_mesh(positions, faces, *, uvs=(), sharp=(), **options):
    """Reflect a mesh and optionally cut or weld it / メッシュを鏡映し、必要に応じて切断または結合する。"""
    return _generate("mirror", positions, faces, uvs, sharp, options)


def array_mesh(positions, faces, *, uvs=(), sharp=(), **options):
    """Repeat a mesh along a transform / 変換を繰り返してメッシュを配列する。"""
    return _generate("array", positions, faces, uvs, sharp, options)


def solidify_mesh(positions, faces, *, uvs=(), sharp=(), **options):
    """Add a shell and optional boundary walls / 厚みを付け、必要に応じて境界を埋める。"""
    return _generate("solidify", positions, faces, uvs, sharp, options)


def split_edges(positions, faces, *, uvs=(), sharp=(), **options):
    """Split a mesh at marked edges or by angle / シャープ指定または角度でメッシュの辺を分離する。"""
    return _generate("split", positions, faces, uvs, sharp, options)
