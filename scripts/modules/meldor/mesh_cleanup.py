# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean or inspect mesh arrays / メッシュ配列を掃除または検査する。"""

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
_MAX_FACE_OUT = _MAX_FACE + 8
_MAX_UVS = 4
_HEX = frozenset("0123456789abcdef")

# Field order is the wire order. All distance settings use input coordinates.
_SETTINGS = {
    "merge_by_distance": (("dist", 0.0001, "distance"), ("centroid", True, "flag")),
    "delete_loose": (),
    "dissolve_degenerate": (("dist", 0.0001, "distance"),),
    "fill_holes": (("sides", 0, "sides"),),
    "recalc_normals": (("inside", False, "flag"),),
    "split_nonplanar": (("limit", math.radians(5), "angle"),),
    "split_concave": (),
    "check": (("tol", 0.0001, "distance"),),
}
_CHANGES = ("merged", "removed_vertices", "removed_faces", "added_faces",
            "flipped_faces", "split_faces", "inserted_corners")
_CHECK = ("vertices", "faces", "repeated_faces", "zero_area_faces", "short_edges",
          "loose_vertices", "holes", "boundary_edges", "nonmanifold_edges",
          "flipped_edges", "parts", "closed")
_CHANGED_BY = {
    "merge_by_distance": ("merged", "removed_faces"),
    "delete_loose": ("removed_vertices",),
    "dissolve_degenerate": ("merged", "removed_faces", "inserted_corners"),
    "fill_holes": ("added_faces",),
    "recalc_normals": ("flipped_faces",),
    "split_nonplanar": ("added_faces", "split_faces"),
    "split_concave": ("added_faces", "split_faces"),
    "check": (),
}
_SPLIT = frozenset(("split_nonplanar", "split_concave"))

_REASONS = {
    "option": ("Unknown setting", "未対応の設定です"),
    "settings": ("Invalid setting", "設定が無効です"),
    "operation": ("Unknown cleanup operation", "未対応の掃除操作です"),
    "version": ("Unsupported request version", "未対応の要求版です"),
    "layout": ("Malformed mesh request", "メッシュ要求の形式が無効です"),
    "integer": ("Malformed integer", "整数の形式が無効です"),
    "count": ("Invalid element count or length", "要素数または列の長さが無効です"),
    "number": ("Expected a finite number in range", "範囲内の有限な実数を指定してください"),
    "face": ("Invalid face corners or vertex indices", "面の角数または頂点番号が無効です"),
    "edge": ("Invalid sharp edge endpoints", "シャープ指定の両端が無効です"),
    "budget": ("Mesh or work limit exceeded", "メッシュの規模または作業量が上限を超えています"),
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
        elif kind == "sides":
            if type(value) is not int or not 0 <= value <= _MAX_FACE:
                _reject("settings", 1, field=field)
            words.append(str(value))
        else:
            maximum = math.pi if kind == "angle" else _COORD
            words.append(_real(value, 0, maximum, field, 1))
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
    stream.write(" ".join(("cleanup", "1", operation, str(nv), str(nf), str(nc),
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
    return stream.getvalue(), (nv, nf, nc, nu, ns)


def _require(condition, field):
    if not condition:
        raise RuntimeError(f"Invalid cleanup reply / メッシュ掃除の応答が無効です ({field})")


def _row(stream, tag, count):
    limit = 8 * _MAX_FACE_OUT + 32 if tag == "f" else 512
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


def _decode(response, operation, input_shape):
    _require(type(response) is str and 0 < len(response) <= _MAX_RESPONSE
             and response.isascii() and "\0" not in response, "size or encoding")
    stream = io.StringIO(response)
    if response.startswith("cleanup_rejected "):
        version, code, reason, bad_word = _row(stream, "cleanup_rejected", 4)
        _require(version == "1" and (code in _REASONS or code == "kernel")
                 and stream.read(1) == "", "rejection")
        invalid = _uint(reason, 5, 1)
        bad = None if bad_word == "-" else _uint(bad_word, _MAX_CORNERS)
        _reject(code, invalid, bad)

    nv_in, nf_in, nc_in, nu_in, ns_in = input_shape
    header = _row(stream, "cleaned", 7)
    _require(header[:2] == ["1", operation], "version or operation")
    nv = _uint(header[2], min(_MAX_VERTICES, nv_in))
    nf = _uint(header[3], _MAX_CORNERS // 3)
    nc = _uint(header[4], _MAX_CORNERS, 3 * nf)
    nu = _uint(header[5], _MAX_UVS)
    ns = _uint(header[6], ns_in)
    _require(nu == nu_in and (nv > 0 or nc == ns == 0), "mesh counts")
    _require(nv + nf + nu * nc + ns <= len(response), "row count")
    _require(512 + 64 * nv + 20 * nf + (8 + 36 * nu) * nc + 20 * ns
             <= _MAX_RESPONSE, "output size estimate")
    if operation == "check":
        _require((nv, nf, nc, nu, ns) == input_shape, "inspection changes geometry")

    maxima = (nv_in, nv_in, nf_in, nf, nf, nf_in, 8 * nf_in)
    changes = {key: _uint(word, maximum) for key, word, maximum in
               zip(_CHANGES, _row(stream, "changes", 7), maxima, strict=True)}
    _require(all(value == 0 or key in _CHANGED_BY[operation] for key, value in changes.items()),
             "operation change counts")
    _require(nv + changes["removed_vertices"] + changes["merged"] == nv_in
             and nf + changes["removed_faces"] == nf_in + changes["added_faces"], "change totals")

    maxima = (nv, nf, nf, nf, nc, nv, nc // 3, nc, nc, nc, min(nv, nf), 1)
    check = {key: _uint(word, maximum) for key, word, maximum in
             zip(_CHECK, _row(stream, "check", 12), maxima, strict=True)}
    check["closed"] = bool(check["closed"])
    _require((check["vertices"], check["faces"]) == (nv, nf)
             and check["parts"] <= nv - check["loose_vertices"]
             and bool(check["parts"]) == bool(nf)
             and 3 * check["holes"] <= check["boundary_edges"], "check counts")
    closed = nf > 0 and check["boundary_edges"] == check["nonmanifold_edges"] == check["flipped_edges"] == 0
    _require(check["closed"] == closed, "closed")

    positions, vertex_source = [], []
    for _ in range(nv):
        source, *xyz = _row(stream, "v", 4)
        minimum = vertex_source[-1] + 1 if vertex_source else 0
        vertex_source.append(_uint(source, nv_in - 1, minimum))
        positions.append(_decode_vector(xyz))

    known_faces = nf - changes["added_faces"] if operation == "fill_holes" else nf
    faces, face_sources = [], []
    left = nc
    for f in range(nf):
        row = _row(stream, "f", None)
        _require(len(row) >= 5, "face")
        source, size, *corners = row
        if f >= known_faces:
            _require(source == "-", "new face source")
            face_sources.append(None)
        else:
            minimum = face_sources[-1] + (operation not in _SPLIT) if face_sources else 0
            face_sources.append(_uint(source, nf_in - 1, minimum))
        _require(_uint(size, min(left, _MAX_FACE_OUT), 3) == len(corners), "face size")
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
    return dict(status="done", mesh=mesh, vertex_source=vertex_source, face_source=face_sources,
                changes=changes, check=check)


def cleanup_mesh(positions, faces, *, operation, **options):
    """Return the cleaned mesh, provenance, changes and check / 掃除したメッシュと元番号・変更数・検査結果を返す。

    Use operation="check" for inspection with identity provenance.
    operation="check" は検査だけを行い、元番号をそのまま返す。
    """
    if type(operation) is not str or operation not in _SETTINGS:
        _reject("operation", 1, field="operation")
    uvs = options.pop("uvs", ())
    sharp = options.pop("sharp", ())
    command, shape = _request(operation, positions, faces, uvs, sharp, options)
    try:
        response = query(command)
    except (ValueError, RuntimeError, OSError) as error:
        raise RuntimeError("Mesh cleanup query failed / メッシュ掃除の照会に失敗しました") from error
    return _decode(response, operation, shape)
