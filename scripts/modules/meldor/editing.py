# SPDX-License-Identifier: GPL-3.0-or-later
"""Native mesh editing and selection transfer / メッシュ編集と選択の引き継ぎ."""

import io
import math
import struct
from collections.abc import Sequence

from .dispatch import query
from . import edit_options as options

_MAX_VERTICES = 250_000
_MAX_FACES = 250_000
_MAX_CORNERS = 1_000_000
_MAX_FACE = 4_096
_MAX_LOOSE = 500_000
_MAX_EDGES = _MAX_CORNERS + _MAX_LOOSE
_MAX_PATH = 100_000
_MAX_BYTES = 40 * 1024 * 1024
_COORD = 1_000_000

_OPERATIONS = frozenset((
    "move", "rotate", "scale", "scale_along",
    "extrude_region", "extrude_edges", "extrude_vertices",
    "delete_vertices", "delete_edges", "delete_faces", "delete_only_faces",
    "dissolve_vertices", "dissolve_edges", "dissolve_faces",
    "merge_center", "merge_first", "merge_last", "merge_point",
    "merge_collapse", "merge_distance", "separate_out", "separate_split",
    "inset_region", "inset_individual", "loop_cut", "knife_through",
    "knife_visible", "bridge_loops",
))
_PIVOTS = ("median", "bounds", "origin", "point")
# Order follows edit_io::settings. Path rows follow the mesh and selection.
_SETTINGS = (
    ("offset", (0, 0, 0), "vector"), ("along_normal", 0, "coord"),
    ("factors", (1, 1, 1), "vector"), ("axis", (0, 0, 1), "vector"),
    ("angle", 0, "angle"), ("pivot", "median", "pivot"),
    ("point", (0, 0, 0), "vector"), ("distance", 0.0001, "positive"),
    ("skip_locked", False, "flag"), ("allow_damage", False, "flag"),
    ("keep_outward", True, "flag"), ("dissolve_orthogonal", True, "flag"),
    ("thickness", 0, "positive"), ("depth", 0, "coord"),
    ("even_offset", True, "flag"), ("use_boundary", True, "flag"),
    ("cuts", 1, "count"), ("factor", 0, "factor"), ("twist", 0, "twist"),
    ("bridge_cuts", 0, "count"), ("bridge_smooth", 0, "smooth"),
)
_RANGES = {"coord": (-_COORD, _COORD), "angle": (-64, 64),
           "positive": (0, _COORD), "factor": (-1, 1), "smooth": (0, 4)}
_ENGINE_ERRORS = (
    ("No error", "エラーなし"), ("Invalid settings", "設定が無効です"),
    ("Element or work limit exceeded", "要素数または作業量が上限を超えています"),
    ("Coordinate out of range", "座標が範囲外です"), ("Invalid face", "面が無効です"),
    ("Invalid selection", "選択が無効です"), ("Nothing to edit", "編集対象がありません"),
    ("A locked vertex would be changed", "固定頂点が変更されます"),
    ("The edit would damage the mesh", "編集するとメッシュが破損します"),
)
_REQUEST_ERRORS = frozenset((
    "layout", "integer", "counts", "index", "flag", "number", "edge",
    "operation", "settings", "face", "request_size",
))
_MEASURE_COUNTS = ("vertices", "faces", "loose_edges", "edges", "open_edges",
                   "non_manifold", "winding_conflicts", "degenerate", "short_edges", "distorted")
_MEASURE_FIRST = ("first_open", "first_non_manifold", "first_conflict", "first_degenerate")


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
        raise RuntimeError(_text("Invalid editing response", "編集結果の形式が無効です") + f" ({field})")


def _size(value, label, max_size, min_size=0):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             f"{label} must be a sequence", f"{label} は要素の列で指定してください")
    n = len(value)
    _require(min_size <= n <= max_size, f"{label} length must be in {min_size}..{max_size}",
             f"{label} の要素数は {min_size}～{max_size} にしてください")
    return n


def _integer(value, label, high):
    _require(type(value) is int and 0 <= value <= high,
             f"{label} must be an integer in 0..{high}", f"{label} は 0～{high} の整数にしてください")
    return value


def _real(value, label, low, high):
    _require(type(value) in (int, float) and low <= value <= high,
             f"{label} must be finite and in {low}..{high}",
             f"{label} は {low}～{high} の有限な数にしてください")
    return value


def _float_token(value):
    return "~" + str(struct.unpack("<Q", struct.pack("<d", value))[0])


def _coords(value, label, size):
    _size(value, label, size, size)
    return [_float_token(_real(v, label, -_COORD, _COORD)) for v in value]


def _indices(values, label, limit):
    result = tuple(_integer(i, label, limit - 1) for i in values)
    _require(len(set(result)) == len(result), f"{label} has duplicate indices",
             f"{label} に重複した番号があります")
    return result


def _edge(a, b):
    return (a, b) if a < b else (b, a)


def _edge_list(values, label, nv):
    pairs = []
    seen = set()
    for value in values:
        _size(value, label, 2, 2)
        a, b = _indices(value, label, nv)
        key = _edge(a, b)
        _require(key not in seen, f"{label} has duplicate edges", f"{label} に重複した辺があります")
        seen.add(key)
        pairs.append((a, b))
    return pairs, seen


def _setting_tokens(options):
    options = dict(options)
    path = options.pop("path", ())
    fields = []
    for name, default, kind in _SETTINGS:
        value = options.pop(name, default)
        if kind == "vector":
            fields.extend(_coords(value, name, 3))
        elif kind == "flag":
            _require(type(value) is bool, f"{name} must be a bool", f"{name} は真偽値にしてください")
            fields.append(str(int(value)))
        elif kind == "pivot":
            _require(isinstance(value, str) and value in _PIVOTS,
                     "Unsupported pivot", "未対応の基準点です")
            fields.append(str(_PIVOTS.index(value)))
        elif kind in ("count", "twist"):
            fields.append(str(_integer(value, name, 1_000_000 if kind == "twist" else 1000)))
        else:
            fields.append(_float_token(_real(value, name, *_RANGES[kind])))
    if options:
        name = next(iter(options))
        raise ValueError(_text("Unknown editing setting", "不明な編集設定です") + f" ({name})")
    _size(path, "path", _MAX_PATH)
    return fields, path


def _mesh_fields(positions, faces, uvs, materials, loose_edges, locked, *,
                 limits=(_MAX_VERTICES, _MAX_FACES, _MAX_CORNERS, _MAX_LOOSE)):
    max_vertices, max_faces, max_corners, max_loose = limits
    nv = _size(positions, "positions", max_vertices, 1)
    nf = _size(faces, "faces", max_faces)
    ne = _size(loose_edges, "loose_edges", max_loose)
    nl = _size(locked, "locked", nv)
    mesh_edges = set()
    face_rows = []
    nc = 0
    for face in faces:
        n = _size(face, "face corners", _MAX_FACE, 3)
        nc += n
        _require(nc <= max_corners, "Too many face corners", "面の角数が上限を超えています")
        row = _indices(face, "face vertex", nv)
        face_rows.append(row)
        mesh_edges.update(_edge(a, b) for a, b in zip(row, row[1:] + row[:1]))

    nu = _size(uvs, "uvs", nc)
    nm = _size(materials, "materials", nf)
    _require(nu in (0, nc) and nm in (0, nf),
             "Provide one UV per corner and one material per face, or leave the arrays empty",
             "UV は角ごとに、材質は面ごとに指定するか、対応する列を空にしてください")
    loose_rows, loose_keys = _edge_list(loose_edges, "loose_edges", nv)
    _require(not (loose_keys & mesh_edges), "Loose edges must not belong to any face",
             "独立辺は面に属さない辺を指定してください")
    locked = _indices(locked, "locked", nv)
    return (nv, nf, nc, nu, nm, ne, nl), face_rows, loose_rows, locked, mesh_edges | loose_keys


def _write_mesh(add, positions, face_rows, uvs, materials, loose_rows, locked):
    for point in positions:
        add(_coords(point, "position", 3))
    for row in face_rows:
        add(map(str, (len(row), *row)))
    for uv in uvs:
        add(_coords(uv, "uv", 2))
    for mat in materials:
        add((str(_integer(mat, "material", _MAX_CORNERS)),))
    for row in loose_rows:
        add(map(str, row))
    for i in locked:
        add((str(i),))


def _request(positions, faces, operation, vertices, edges, selected_faces,
             uvs, materials, loose_edges, locked, settings, *, group="edit",
             seams=(), sharp=(), creases=()):
    allowed = {"select": options.SELECT, "mark": options.MARK, "edit": _OPERATIONS | options.EDIT}
    _require(isinstance(operation, str) and operation in allowed[group],
             "Unsupported editing operation", "未対応の編集操作です")
    extended = operation in options.OPERATIONS
    if operation in options.ORDERED_EDITS:
        settings = dict(settings)
        order = settings.pop("edge_order", ())
    fields, path = (options.tokens(operation, settings), ()) if extended else _setting_tokens(settings)
    counts, face_rows, loose_rows, locked, mesh_edges = _mesh_fields(
        positions, faces, uvs, materials, loose_edges, locked)
    nv, nf, nc, _, _, ne, _ = counts
    sv = _size(vertices, "vertices", nv)
    se = _size(edges, "edges", nc + ne)
    sf = _size(selected_faces, "selected_faces", nf)
    edge_rows, selected_edges = _edge_list(edges, "edges", nv)
    _require(selected_edges <= mesh_edges, "A selected edge does not exist",
             "選択にメッシュに存在しない辺があります")
    vertices = _indices(vertices, "vertices", nv)
    selected_faces = _indices(selected_faces, "selected_faces", nf)
    stream = io.StringIO()
    if extended:
        header = ("edittools", group, operation, *map(str, (*counts, sv, se, sf)))
    else:
        _require(not seams and not sharp and not creases,
                 "This operation cannot preserve marked edges", "この操作では辺の印を保持できません")
        header = ("editmesh", operation, *fields, *map(str, (*counts, sv, se, sf, len(path))))
    stream.write(" ".join(header))

    def add(words):
        row = " " + " ".join(words)
        _require(len(row) + stream.tell() <= _MAX_BYTES,
                 "Editing request exceeds the size limit", "編集要求の大きさが上限を超えています")
        stream.write(row)

    _write_mesh(add, positions, face_rows, uvs, materials, loose_rows, locked)
    for i in vertices:
        add((str(i),))
    for row in edge_rows:
        add(map(str, row))
    for i in selected_faces:
        add((str(i),))
    for point in path:
        add(_coords(point, "path point", 3))
    if extended:
        limit = len(mesh_edges)
        add([str(_size(values, label, limit)) for values, label in
             ((seams, "seams"), (sharp, "sharp"), (creases, "creases"))])
        for values, label in ((seams, "seams"), (sharp, "sharp"), (creases, "creases")):
            seen = set()
            for row in values:
                width = 3 if label == "creases" else 2
                _size(row, label, width, width)
                a, b = _indices(row[:2], label, nv)
                pair = _edge(a, b)
                _require(pair in mesh_edges and pair not in seen, "Invalid or duplicate edge mark",
                         "印を付けた辺が存在しないか重複しています")
                seen.add(pair)
                value = [_float_token(_real(row[2], label, 0.0, 1.0))] if width == 3 else []
                add((str(a), str(b), *value))
        if fields:
            add(fields)
        if operation in options.ORDERED_EDITS:
            add((str(_size(order, "edge_order", limit)),))
            rows, ordered_edges = _edge_list(order, "edge_order", nv)
            _require(ordered_edges <= mesh_edges, "Edge order contains an unknown edge",
                     "指定した順序に存在しない辺があります")
            for row in rows:
                add(map(str, row))
    if group != "edit":
        return stream.getvalue(), mesh_edges
    return stream.getvalue()


def _row(lines, tag, width=None):
    line = lines.readline(40_000)
    fields = line.split()
    _check(fields and len(line) < 40_000 and fields[0] == tag
           and (width is None or len(fields) == width + 1), tag)
    return fields[1:]


def _count(word, limit):
    _check(0 < len(word) <= 7 and word.isascii() and word.isdigit(), "count")
    value = int(word)
    _check(value <= limit, "count")
    return value


def _source(word, limit):
    return None if word == "-" else _count(word, limit - 1)


def _float(word, limit=None):
    bits = word[1:]
    _check(word.startswith("~") and 0 < len(bits) <= 20 and bits.isascii() and bits.isdigit(),
           "number")
    value = int(bits)
    _check(value < 1 << 64, "number")
    number, = struct.unpack("<d", struct.pack("<Q", value))
    _check(math.isfinite(number) and (limit is None or abs(number) <= limit), "number")
    return number


def _reject(fields):
    if len(fields) == 5 and fields[1] == "engine":
        code = _count(fields[2], len(_ENGINE_ERRORS) - 1)
        _check(code != 0, "rejection")
        damage = _count(fields[3], 6)
        bad = _source(fields[4], _MAX_EDGES + 1)
        error = ValueError(_text(*_ENGINE_ERRORS[code]) + f" (invalid={code}, damage={damage}, bad={bad})")
        error.invalid, error.damage, error.bad = code, damage, bad
        raise error
    if len(fields) == 2 and fields[1] in _REQUEST_ERRORS:
        raise ValueError(_text("Editing request rejected", "編集要求が拒否されました") + f" ({fields[1]})")
    _check(False, fields[1] if len(fields) == 2 and fields[1] in
           ("response_layout", "response_size") else "rejection")


def _measure(lines, name):
    fields = _row(lines, name, 18)
    report = {key: _count(value, _MAX_EDGES) for key, value in zip(_MEASURE_COUNTS, fields)}
    report.update(finite=bool(_count(fields[10], 1)), closed=bool(_count(fields[11], 1)),
                  volume=_float(fields[12]), area=_float(fields[13]))
    for key, value in zip(_MEASURE_FIRST, fields[14:], strict=True):
        report[key] = _source(value, report["faces"] if key == "first_degenerate" else report["vertices"])
    _check(report["finite"] and report["area"] >= 0, name)
    return report


def _read_mesh(lines, name, input_nv, input_nf, *,
               limits=(_MAX_VERTICES, _MAX_FACES, _MAX_CORNERS, _MAX_LOOSE)):
    nv_limit, nf_limit, nc_limit, ne_limit = limits
    caps = (nv_limit, nf_limit, nc_limit, nc_limit, nf_limit, ne_limit, nv_limit)
    nv, nf, nc, nu, nm, ne, nl = (_count(v, cap) for v, cap in
                                   zip(_row(lines, name, 7), caps, strict=True))
    _check(3 * nf <= nc and nu in (0, nc) and nm in (0, nf) and nl <= nv, name)
    positions, vertex_source, vertex_new = [], [], []
    for _ in range(nv):
        row = _row(lines, "v", 5)
        positions.append(tuple(_float(v, _COORD) for v in row[:3]))
        vertex_source.append(_source(row[3], input_nv))
        vertex_new.append(bool(_count(row[4], 1)))
    faces, face_source, face_new = [], [], []
    total = 0
    for _ in range(nf):
        row = _row(lines, "f")
        _check(len(row) >= 6, "face")
        n = _count(row[0], _MAX_FACE)
        total += n
        _check(n >= 3 and total <= nc and len(row) == n + 3, "face")
        face_source.append(_source(row[1], input_nf))
        face_new.append(bool(_count(row[2], 1)))
        face = tuple(_count(i, nv - 1) for i in row[3:])
        _check(len(set(face)) == n, "face")
        faces.append(face)
    _check(total == nc, "corner count")
    uvs = [tuple(_float(v, _COORD) for v in _row(lines, "uv", 2)) for _ in range(nu)]
    materials = [_count(_row(lines, "mat", 1)[0], _MAX_CORNERS) for _ in range(nm)]
    loose_edges = [tuple(_count(v, nv - 1) for v in _row(lines, "loose", 2)) for _ in range(ne)]
    locked = [_count(_row(lines, "lock", 1)[0], nv - 1) for _ in range(nl)]
    edge_set = {_edge(a, b) for face in faces for a, b in zip(face, face[1:] + face[:1])}
    loose_set = {_edge(a, b) for a, b in loose_edges}
    _check(len(loose_set) == ne and not (edge_set & loose_set)
           and all(a != b for a, b in loose_edges) and len(set(locked)) == nl, name)
    mesh = dict(positions=positions, faces=faces, uvs=uvs, materials=materials,
                loose_edges=loose_edges, locked=locked)
    return mesh, vertex_source, vertex_new, face_source, face_new, edge_set | loose_set


def _uv_repair_faces(mesh, created):
    """Flag new faces with a collapsed UV outline without overwriting an existing layout."""
    result = []
    uvs = mesh["uvs"]
    if uvs:
        start = 0
        for index, (face, new) in enumerate(zip(mesh["faces"], created, strict=True)):
            stop = start + len(face)
            if new:
                x, y = uvs[start]
                area = sum((uvs[i][0] - x) * (uvs[i + 1][1] - y)
                           - (uvs[i][1] - y) * (uvs[i + 1][0] - x)
                           for i in range(start + 1, stop - 1))
                if abs(area) <= 1e-14:
                    result.append(index)
            start = stop
    return result


def _read_marks(lines, edges):
    result = {}
    counts = _row(lines, "marks", 3)
    for field, tag, size, count in zip(("seams", "sharp", "creases"),
                                       ("seam", "sharp", "crease"), (2, 2, 3), counts):
        rows, seen = [], set()
        for _ in range(_count(count, len(edges))):
            words = _row(lines, tag, size)
            pair = _edge(*(_count(x, _MAX_VERTICES - 1) for x in words[:2]))
            _check(pair in edges and pair not in seen, tag)
            seen.add(pair)
            if size == 3:
                weight = _float(words[2], 1.0)
                _check(weight >= 0, tag)
                rows.append((*pair, weight))
            else:
                rows.append(pair)
        result[field] = rows
    return result


def _warnings(lines, count, operation=None):
    limit = 60 if operation == "edge_rotate" else 51
    values = [_count(_row(lines, "warning", 1)[0], limit) for _ in range(count)]
    _check(set(values) <= {0, 1, 2, 3, 4, 5, 20, 21, 22, 23, 30, 31, 40, 41, 42, 50, 51, 60}, "warning")
    return values


def _decode(text, positions, faces, loose_edges, locked, operation, *, marked=False,
            mesh_limits=(_MAX_VERTICES, _MAX_FACES, _MAX_CORNERS, _MAX_LOOSE)):
    _check(isinstance(text, str) and len(text) <= _MAX_BYTES and text.isascii(), "size")
    lines = io.StringIO(text)
    line = lines.readline(1024)
    header = line.split()
    if header[:1] == ["rejected"]:
        _check(lines.read(1) == "", "rejection tail")
        _reject(header)
    _check(len(header) == 12 and header[0] == "result" and len(line) < 1024, "header")
    h = header[1:]
    status = ("done", "partial")[_count(h[0], 1)]
    invalid, damage, bad = _count(h[1], 8), _count(h[2], 6), _source(h[3], _MAX_EDGES + 1)
    flipped = _count(h[4], _MAX_FACES)
    separate = bool(_count(h[5], 1))
    _check(invalid == 0 and separate == (operation == "separate_out"), "status")
    nw, ns = _count(h[6], 6), _count(h[7], _MAX_EDGES)
    _check(status == "partial" or (not damage and not ns), "status")
    nv, nf = len(positions), len(faces)
    before, after = _measure(lines, "before"), _measure(lines, "after")
    mesh, vs, vn, fs, fn, mesh_edges = _read_mesh(lines, "mesh", nv, nf, limits=mesh_limits)
    _check((before["vertices"], before["faces"], before["loose_edges"]) ==
           (nv, nf, len(loose_edges)), "before")
    _check((after["vertices"], after["faces"], after["loose_edges"], after["edges"]) ==
           (len(mesh["positions"]), len(mesh["faces"]), len(mesh["loose_edges"]), len(mesh_edges)), "after")

    separated = None
    svs, sfs = [], []
    if separate:
        separated, svs, _, sfs, _, _ = _read_mesh(lines, "separated", nv, nf, limits=mesh_limits)
    preserved = set()
    for i in mesh["locked"]:
        original = vs[i]
        _check(original is not None and tuple(positions[original]) == mesh["positions"][i], "locked")
        preserved.add(original)
    _check(preserved == set(locked), "locked")

    nsv = _count(h[8], len(mesh["positions"]))
    nse = _count(h[9], len(mesh_edges))
    nsf = _count(h[10], len(mesh["faces"]))
    selected_v = [_count(_row(lines, "sv", 1)[0], len(mesh["positions"]) - 1) for _ in range(nsv)]
    selected_e = [tuple(_count(v, len(mesh["positions"]) - 1) for v in _row(lines, "se", 2))
                  for _ in range(nse)]
    selected_f = [_count(_row(lines, "sf", 1)[0], len(mesh["faces"]) - 1) for _ in range(nsf)]
    _check(all(_edge(a, b) in mesh_edges for a, b in selected_e), "selection")
    warnings = _warnings(lines, nw, operation)
    skipped, skipped_why = [], []
    for _ in range(ns):
        i, why = _row(lines, "skip", 2)
        skipped.append(_count(i, max(nv, nf) - 1))
        reason = _count(why, 10)
        _check(reason in (1, 2, 3, 10), "skip")
        skipped_why.append(reason)
    if marked:
        mesh.update(_read_marks(lines, mesh_edges))
    _check(lines.read(1) == "", "response tail")
    return dict(status=status, mesh=mesh, separated=separated,
                selection=dict(vertices=selected_v, edges=selected_e, faces=selected_f),
                vertex_source=vs, vertex_new=vn, face_source=fs, face_new=fn,
                separated_vertex_source=svs, separated_face_source=sfs,
                uv_repair_faces=_uv_repair_faces(mesh, fn),
                warnings=warnings, skipped=skipped, skipped_why=skipped_why,
                flipped_faces=flipped, invalid=invalid, damage=damage, bad=bad,
                before=before, after=after)


def edit_mesh(positions, faces, *, operation, vertices=(), edges=(), selected_faces=(),
              uvs=(), materials=(), loose_edges=(), locked=(), seams=(), sharp=(), creases=(), **settings):
    """Edit a mesh without changing the input / 入力を保持してメッシュを編集する.

    UVs are flat in face-corner order. Distances are in input coordinate units
    and angles are in radians. Diagnostic codes follow the editing kernel.
    """
    command = _request(positions, faces, operation, vertices, edges, selected_faces,
                       uvs, materials, loose_edges, locked, settings,
                       seams=seams, sharp=sharp, creases=creases)
    try:
        response = query(command)
    except (ValueError, RuntimeError) as exc:
        raise RuntimeError(_text("The editing kernel did not complete", "編集の計算が完了しませんでした")) from exc
    return _decode(response, positions, faces, loose_edges, locked, operation,
                   marked=bool(seams or sharp or creases))

def _inspect(group, positions, faces, *, operation, vertices=(), edges=(), selected_faces=(),
             uvs=(), materials=(), loose_edges=(), seams=(), sharp=(), creases=(), **settings):
    command, topology = _request(positions, faces, operation, vertices, edges, selected_faces,
                                 uvs, materials, loose_edges, (), settings, group=group,
                                 seams=seams, sharp=sharp, creases=creases)
    text = query(command)
    _check(isinstance(text, str) and len(text) <= _MAX_BYTES and text.isascii(), "size")
    lines = io.StringIO(text)
    header = lines.readline(1024).split()
    if header[:1] == ["rejected"]:
        _check(lines.read(1) == "", "rejection tail")
        _reject(header)
    if group == "mark":
        _check(len(header) == 3 and header[0] == "changes", "mark header")
        result = _read_marks(lines, topology)
        result["changed"] = _count(header[1], len(topology))
    else:
        _check(len(header) == 6 and header[0] == "selection", "selection header")
        nv, nf = len(positions), len(faces)
        sv = [_count(_row(lines, "sv", 1)[0], nv-1) for _ in range(_count(header[1], nv))]
        se = [_edge(*(_count(i, nv-1) for i in _row(lines, "se", 2)))
              for _ in range(_count(header[2], len(topology)))]
        sf = [_count(_row(lines, "sf", 1)[0], nf-1) for _ in range(_count(header[3], nf))]
        _check(set(se) <= topology and all(len(set(v)) == len(v) for v in (sv, se, sf)), "selection")
        result = {"selection": dict(vertices=sv, edges=se, faces=sf), "length": _float(header[4])}
    result.update(status="done", warnings=_warnings(lines, _count(header[-1], 6)))
    _check(lines.read(1) == "", "response tail")
    return result


def select_mesh(positions, faces, *, operation, **settings):
    """Query vertex, edge or face indices without modifying the supplied mesh."""
    return _inspect("select", positions, faces, operation=operation, **settings)


def mark_mesh(positions, faces, *, operation, **settings):
    """Return seam and sharp edge pairs and (a, b, weight) crease triples."""
    return _inspect("mark", positions, faces, operation=operation, **settings)
