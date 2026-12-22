# SPDX-License-Identifier: GPL-3.0-or-later
"""Measured skin weights and connected gaps. No scene access is needed."""

import io
import math
import struct
from collections.abc import Sequence

from .dispatch import query


_LIMIT = 28 * 1024 * 1024


def _text(en, ja):
    try:
        import bpy
        if bpy.app.translations.locale.startswith("ja"):
            return ja
    except (AttributeError, ImportError):
        pass
    return en


def _need(ok, en, ja):
    if not ok:
        raise ValueError(_text(en, ja))


def _check(ok):
    if not ok:
        raise RuntimeError(_text("Invalid skin weight response", "重みの計算結果が無効です"))


def _seq(row, lo, hi):
    _need(isinstance(row, Sequence) and not isinstance(row, (str, bytes, bytearray))
          and lo <= len(row) <= hi, "Unexpected number of items", "要素の個数が範囲外です")
    return row


def _index(k, limit):
    _need(type(k) is int and 0 <= k < limit, "Index out of range", "番号が範囲外です")
    return k


def _scalar(x, lo=0.0, hi=1.0):
    _need(type(x) in (int, float) and lo <= x <= hi,
          "Expected a finite value in range", "範囲内の有限の値を指定してください")
    return struct.pack(">d", x).hex()


def _value(s):
    _check(s.isascii() and s.isdigit() and len(s) <= 20 and int(s) < 1 << 64)
    v = struct.unpack(">d", int(s).to_bytes(8, "big"))[0]
    _check(math.isfinite(v) and v >= 0.0)
    return v


def _budget(stream):
    _need(stream.tell() <= _LIMIT, "The request is too large", "入力が大きすぎます")


def _call(stream, title):
    _budget(stream)
    text = query(stream.getvalue())
    if text.startswith("skin_rejected "):
        raise ValueError(_text("Invalid skin weight request", "重みの指定を確認してください")
                         + " (" + text.split()[-1] + ")")
    reply = text.splitlines()
    _check(reply and reply[0].startswith(title + " "))
    return [line.split() for line in reply]


def fit_skin_marker(training, validation, reference):
    """Estimate barycentric weights for a tracked point.

    Each recording is (subject_key, samples). A sample is (measured_xyz,
    predicted_xyz_by_bone). Use the same units, coordinate frame, rest
    point and bone order. Subject keys stay local. Recordings contribute
    equally. 'weights' retains the reference if validation fails.
    """
    n = len(_seq(reference, 2, 4))
    nt = len(_seq(training, 1, 4095))
    nv = len(_seq(validation, 1, 4096 - nt))
    stream = io.StringIO()
    stream.write(f"skin_fit {n} {nt} {nv} " + " ".join(_scalar(x) for x in reference))
    _need(abs(sum(reference) - 1.0) <= 1e-7,
          "Reference weights must sum to one", "元の重みの合計を1にしてください")
    people = {}
    seen = set()
    frames = 0
    for split, records in enumerate((training, validation)):
        for row in records:
            person, samples = _seq(row, 2, 2)
            _need(type(person) is str and person.strip() and len(person) <= 256,
                  "Specify a subject key", "被験者を区別する名前を指定してください")
            key = person.strip()
            label = people.setdefault(key, len(people))
            if split == 0:
                seen.add(label)
            else:
                _need(label not in seen, "Use different subjects for validation",
                      "検証には推定で使っていない人の記録を指定してください")
            count = len(_seq(samples, 1, 100_000 - frames))
            frames += count
            stream.write(f" {label} {count}")
            for sample in samples:
                target, predictions = _seq(sample, 2, 2)
                for point in (target, *_seq(predictions, n, n)):
                    stream.write(" " + " ".join(_scalar(c, -1e6, 1e6) for c in _seq(point, 3, 3)))
                _budget(stream)
    lines = _call(stream, "fit")
    _check(len(lines) == 1 + n + nv and len(lines[0]) == 7)
    _, state, total, wins, fit, baseline, score = lines[0]
    _check(state in {"improved", "retained", "unobservable"} and int(total) == frames)
    _check(all(v[0] == "weight" and len(v) == 2 for v in lines[1:n + 1]))
    _check(all(v[0] == "trial" and len(v) == 3 for v in lines[n + 1:]))
    candidate = tuple(_value(v[1]) for v in lines[1:n + 1])
    _check(abs(sum(candidate) - 1.0) <= 1e-7 and 0 <= int(wins) <= nv)
    trials = tuple((_value(v[1]), _value(v[2])) for v in lines[n + 1:])
    gain = state == "improved"
    _check(not gain or (_value(score) < _value(baseline) and int(wins) * 2 > nv))
    return {"status": state, "weights": candidate if gain else tuple(reference),
            "candidate": candidate, "training_rms": _value(fit),
            "reference_rms": _value(baseline), "candidate_rms": _value(score),
            "improved_trials": int(wins), "trials": trials, "samples": frames}


def skin_gaps(weights, edges, *, bone_count, protected=()):
    """Propose direct neighbour weights without modifying the input.

    Each row contains (bone_index, weight) pairs. Protected rows cannot
    receive or supply weights. Empty components and conflicts are reported.
    """
    nv = len(_seq(weights, 1, 250_000))
    ne = len(_seq(edges, 0, 600_000))
    _need(type(bone_count) is int and 1 <= bone_count <= 4096,
          "Expected 1 to 4096 bones", "ボーン数は1～4096にしてください")
    blocked = {_index(i, nv) for i in _seq(protected, 0, nv)}
    stream = io.StringIO()
    stream.write(f"skin_gap {nv} {ne} {bone_count}")
    empty = set()
    for i, row in enumerate(weights):
        if i in blocked:
            stream.write(" 1 0")
            continue
        _seq(row, 0, 32)
        stream.write(f" 0 {len(row)}")
        active = False
        for item in row:
            bone, value = _seq(item, 2, 2)
            stream.write(f" {_index(bone, bone_count)} {_scalar(value)}")
            active |= value > 0.0
        if not active:
            empty.add(i)
        _budget(stream)
    for edge in edges:
        a, b = _seq(edge, 2, 2)
        stream.write(f" {_index(a, nv)} {_index(b, nv)}")
        _budget(stream)
    reply = _call(stream, "gaps")
    _check(len(reply[0]) == 4)
    changes = {}
    unresolved = {"conflict": [], "isolated": []}
    for row in reply[1:]:
        _check(len(row) >= 2)
        v = int(row[1])
        _check(v in empty)
        if row[0] == "set":
            _check(len(row) == 4 and 0 <= int(row[2]) < bone_count)
            changes.setdefault(v, []).append((int(row[2]), _value(row[3])))
        else:
            _check(row[0] in unresolved and len(row) == 2)
            unresolved[row[0]].append(v)
    isolated, conflict = unresolved["isolated"], unresolved["conflict"]
    expected = len(changes), len(isolated), len(conflict)
    _check(tuple(map(int, reply[0][1:])) == expected and sum(expected) == len(empty))
    _check(set(changes).union(isolated, conflict) == empty)
    for row in changes.values():
        _check(1 <= len(row) <= 4 and len({b for b, _ in row}) == len(row)
               and abs(sum(w for _, w in row) - 1.0) <= 1e-7)
    return {"changes": changes, "isolated": isolated, "conflict": conflict}
