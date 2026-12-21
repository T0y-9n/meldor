# SPDX-License-Identifier: GPL-3.0-or-later
"""Run one isolated batch of mesh edits / 複数のメッシュ編集を1回で計算する."""

import io

from . import editing as base
from .dispatch import query

__all__ = ["edit_mesh_batch"]

_MAX_BYTES = 32 * 1024 * 1024
_MAX_TOKENS = 1_800_000
_MAX_STEPS = 16
_MAX_CUTS = 8
_LIMITS = (100_000, 100_000, 400_000, 100_000)
_OPERATIONS = frozenset(("move", "rotate", "scale", "scale_along", "loop_cut"))
_SELECTION_KEYS = ("vertices", "edges", "selected_faces")
_DROPPED = ("none", "topology", "winding")
_REASONS = {
    "layout": ("Invalid batch layout", "一括編集の形式が無効です"),
    "version": ("Unsupported batch format version", "未対応の一括編集形式です"),
    "steps": ("Invalid number of editing steps", "編集手順の数が無効です"),
    "request_size": ("Batch request exceeds the size limit", "一括編集の要求が大きすぎます"),
    "response_size": ("Batch result exceeds the size limit", "一括編集の結果が大きすぎます"),
    "operation": ("Unsupported batch operation", "一括編集で未対応の操作です"),
    "policy": ("Damage and partial locked edits are unavailable", "破損の許可と固定頂点の部分編集は指定できません"),
    "cuts": ("Loop cuts must be between 1 and 8", "ループカット数は1～8にしてください"),
    "selection": ("Invalid batch selection", "一括編集の選択が無効です"),
    "growth": ("Mesh would exceed the batch geometry limits", "メッシュが一括編集の形状上限を超えます"),
    "work": ("Batch exceeds the work limit", "一括編集が処理上限を超えます"),
    "loose_edge": ("Loose edges must be unique and outside face boundaries", "独立辺の重複や面境界との重なりがあります"),
    "partial": ("The step produced a partial result", "手順の結果が部分成功になりました"),
}


def _step_error(step, error):
    prefix = base._text(f"Step {step}", f"手順 {step}") if step else base._text("Batch", "一括編集")
    result = ValueError(f"{prefix} ({error})")
    result.step = step
    for field in ("invalid", "damage", "bad"):
        if hasattr(error, field):
            setattr(result, field, getattr(error, field))
    return result


def _step(row, index):
    base._require(type(row) is dict and len(row) <= 32 and all(type(k) is str for k in row),
                  "A step must be a dictionary with named settings", "手順は設定名を持つ辞書で指定してください")
    options = row.copy()
    operation = options.pop("operation", None)
    base._require(type(operation) is str and operation in _OPERATIONS, *_REASONS["operation"])
    selection = options.pop("selection", "explicit")
    base._require(type(selection) is str and selection in ("explicit", "previous"), *_REASONS["selection"])
    previous = selection == "previous"
    base._require(not previous or (index > 1 and not any(key in options for key in _SELECTION_KEYS)),
                  *_REASONS["selection"])
    nv, nf, nc, ne = _LIMITS
    vertices, edges, faces = (options.pop(key, ()) for key in _SELECTION_KEYS)
    sv = base._size(vertices, "vertices", nv)
    se = base._size(edges, "edges", nc + ne)
    sf = base._size(faces, "selected_faces", nf)
    vertices = base._indices(vertices, "selected vertex", nv)
    edges, _ = base._edge_list(edges, "selected edge", nv)
    faces = base._indices(faces, "selected face", nf)
    base._require((len(vertices), len(edges), len(faces)) == (sv, se, sf), *_REASONS["selection"])
    base._require(not options.get("allow_damage", False) and not options.get("skip_locked", False),
                  *_REASONS["policy"])
    if operation == "loop_cut":
        cuts = options.get("cuts", 1)
        base._require(type(cuts) is int and 1 <= cuts <= _MAX_CUTS, *_REASONS["cuts"])
    fields, path = base._setting_tokens(options)
    base._require(not path, "Batch operations do not take a path", "一括編集の対象操作に経路は指定できません")
    width = 1 + len(fields) + 4 + sv + 2 * se + sf
    header = (str(width), operation, *fields, *map(str, (int(previous), sv, se, sf)))
    return operation, header, vertices, edges, faces


def _request(positions, faces, steps, uvs, materials, loose_edges, locked):
    stream = io.StringIO()
    token_count = 0

    def add(words):
        nonlocal token_count
        words = tuple(words)
        row = " ".join(words)
        token_count += len(words)
        base._require(token_count <= _MAX_TOKENS and stream.tell() + len(row) + bool(stream.tell()) <= _MAX_BYTES,
                      *_REASONS["request_size"])
        if stream.tell():
            stream.write(" ")
        stream.write(row)

    try:
        count = base._size(steps, "steps", _MAX_STEPS, 1)
        counts, face_rows, loose_rows, locks, _ = base._mesh_fields(
            positions, faces, uvs, materials, loose_edges, locked, limits=_LIMITS)
        add(("editbatch", "1", str(count), *map(str, counts)))
        base._write_mesh(add, positions, face_rows, uvs, materials, loose_rows, locks)
    except ValueError as exc:
        raise _step_error(0, exc) from exc

    operations = []
    for index in range(1, count + 1):
        try:
            op, header, vertices, edges, selected_faces = _step(steps[index - 1], index)
            add(header)
            for v in vertices:
                add((str(v),))
            for edge in edges:
                add(map(str, edge))
            for f in selected_faces:
                add((str(f),))
            operations.append(op)
        except ValueError as exc:
            raise _step_error(index, exc) from exc
    return stream.getvalue(), operations


def _rejected(fields, count):
    base._check(len(fields) == 7 and fields[1] == "1", "batch rejection")
    step = base._count(fields[2], count)
    reason = fields[3]
    if reason == "engine":
        try:
            base._reject(["rejected", "engine", *fields[4:]])
        except ValueError as exc:
            raise _step_error(step, exc) from exc
    invalid = base._count(fields[4], 8)
    damage = base._count(fields[5], 6)
    bad = base._source(fields[6], base._MAX_EDGES + 1)
    base._check(invalid == 0 and (reason == "partial" or (damage == 0 and bad is None)),
                "batch rejection")
    base._check(reason != "response_layout", "batch result layout")
    words = _REASONS.get(reason)
    if words is None:
        try:
            base._reject(["rejected", reason])
        except ValueError as exc:
            raise _step_error(step, exc) from exc
    error = _step_error(step, ValueError(base._text(*words)))
    if reason == "partial":
        error.invalid, error.damage, error.bad = invalid, damage, bad
    raise error


def _decode(response, operations, positions, faces, loose_edges, locked):
    base._check(isinstance(response, str) and len(response) <= _MAX_BYTES
                and response.isascii(), "batch response size")
    lines = io.StringIO(response)
    line = lines.readline(256)
    header = line.split()
    count = len(operations)
    if header[:1] == ["batch_rejected"]:
        base._check(len(line) < 256 and lines.read(1) == "", "batch rejection tail")
        _rejected(header, count)

    base._check(len(line) < 256 and len(header) == 6
                and header[:2] == ["batch_result", "1"], "batch header")
    base._check(base._count(header[2], _MAX_STEPS) == count, "batch count")
    builds = base._count(header[3], count)
    reused = base._count(header[4], count)
    dropped = base._count(header[5], len(_DROPPED) - 1)
    base._check(builds + reused <= count, "batch table statistics")
    summaries = []
    for index, operation in enumerate(operations, 1):
        row = base._row(lines, "step")
        base._check(3 <= len(row) <= 9 and base._count(row[0], count) == index, "step")
        flipped = base._count(row[1], _LIMITS[1])
        warnings = [base._count(word, 5) for word in row[3:]]
        base._check(base._count(row[2], 6) == len(warnings), "step warnings")
        summaries.append(dict(step=index, operation=operation, warnings=warnings, flipped_faces=flipped))
    payload = lines.read()
    base._check(payload.startswith("result "), "final mesh")
    report = base._decode(payload, positions, faces, loose_edges, locked, operations[-1], mesh_limits=_LIMITS)
    base._check(report["status"] == "done" and report["damage"] == 0 and not report["skipped"]
                and report["warnings"] == summaries[-1]["warnings"]
                and report["flipped_faces"] == summaries[-1]["flipped_faces"], "final step")
    report["steps"] = summaries
    report["stats"] = dict(table_builds=builds, transforms_reused=reused, last_dropped=_DROPPED[dropped])
    return report


def edit_mesh_batch(positions, faces, *, steps, uvs=(), materials=(), loose_edges=(), locked=()):
    """Return the final mesh from one atomic call / 全手順成功時の最終メッシュを返す.

    Step indices on errors start at one. Zero identifies the whole request.
    Selection indices refer to the mesh at the beginning of each step.
    """
    command, operations = _request(positions, faces, steps, uvs, materials, loose_edges, locked)
    try:
        response = query(command)
    except (ValueError, RuntimeError) as exc:
        raise RuntimeError(base._text("The batch calculation did not complete",
                                      "一括編集の計算が完了しませんでした")) from exc
    return _decode(response, operations, positions, faces, loose_edges, locked)
