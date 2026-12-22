# SPDX-License-Identifier: GPL-3.0-or-later
"""Match humanoid joint names and validate motion batches before scene edits."""

import io
import math
import struct
from collections.abc import Mapping

from .dispatch import query
from .skin_motion import _need, _scalar, _seq, _text


_TRUNK = ("pelvis", "spine1", "spine2", "chest", "neck", "head")
_LIMBS = ("shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "foot", "toe")
_FINGERS = ("f_index", "f_middle", "f_ring", "f_pinky", "thumb")
_BODY = _TRUNK + tuple(f"{s}.{b}" for s in ("L", "R") for b in _LIMBS)
_ALL = _BODY + tuple(f"{s}.{b}.{k}" for s in ("L", "R") for b in _FINGERS for k in range(1, 4))
_PARENTS = (None, 0, 1, 2, 3, 4, 3, 6, 7, 8, 0, 10, 11, 12, 3, 14, 15, 16, 0, 18, 19, 20)
_BATCH = 256


def _parent(i):
    if i < 22:
        return _PARENTS[i]
    if (i - 22) % 3 == 0:
        return 9 if i < 37 else 17
    return i - 1


def _names():
    yield _ALL
    rig = ["spine", *(f"spine.{k:03d}" for k in range(1, 6))]
    rig.extend(f"{b}.{s}" for s in ("L", "R") for b in _LIMBS)
    rig.extend(f"{b}.{k:02d}.{s}" for s in ("L", "R") for b in _FINGERS for k in range(1, 4))
    yield rig
    for spine in (("Spine", "Spine1", "Spine2"), ("Spine02", "Spine01", "Spine")):
        for separator in ("", "Hand"):
            rig = ["Hips", *spine, "Neck", "Head"]
            rig.extend(side + b for side in ("Left", "Right")
                       for b in ("Shoulder", "Arm", "ForeArm", "Hand", "UpLeg", "Leg", "Foot", "ToeBase"))
            for small in ("Little", "Pinky"):
                yield rig + [side + separator + b + str(i) for side in ("Left", "Right")
                             for b in ("Index", "Middle", "Ring", small, "Thumb") for i in range(1, 4)]


def _check(ok):
    if not ok:
        raise RuntimeError(_text("Invalid motion response", "動作の計算結果が無効です"))


def _check_tree(parents):
    # A valid body can still hang from a cyclic root or an unrelated broken chain.
    done = set()
    for name in parents:
        path = set()
        while name is not None and name not in done:
            _need(name not in path, f"Parent cycle at {name}", f"{name} の親子関係が循環しています")
            path.add(name)
            name = parents[name]
        done.update(path)


def _validate_map(parents, mapping):
    _need(isinstance(mapping, Mapping) and set(mapping) in (set(_BODY), set(_ALL)),
          "Map all 22 body joints or all 52 joints including fingers",
          "体の22本、または指を含む52本すべてを対応付けてください")
    keys = _ALL if len(mapping) == 52 else _BODY
    out = {}
    for i, key in enumerate(keys):
        name = mapping[key]
        _need(type(name) is str and name in parents and name not in out.values(),
              f"Missing or reused joint for {key}", f"{key} のボーンが見つからないか、重複しています")
        p = _parent(i)
        if p is not None:
            _need(parents[name] == out[keys[p]],
                  f"Unexpected parent for {name}", f"{name} の親ボーンが一致しません")
        out[key] = name
    _need(parents[out["pelvis"]] not in out.values(), "Invalid pelvis parent", "骨盤の親が無効です")
    return out


def humanoid_map(parents, *, mapping=None):
    """Map anatomical keys to actual names. The input maps every bone to its direct parent."""
    _need(isinstance(parents, Mapping) and 22 <= len(parents) <= 4096
          and all(type(k) is str and k and (p is None or type(p) is str and p in parents)
                  for k, p in parents.items()),
          "Expected a bone-to-parent table", "各ボーンと親の対応表を指定してください")
    _check_tree(parents)
    if mapping is not None:
        values = _validate_map(parents, mapping)
        # Named sides on standard skeletons are unambiguous even if both limbs
        # were swapped together and their parent chains still look valid.
        known = {name.casefold(): role[0] for scheme in _names()
                 for name, role in zip(scheme, _ALL) if role[1:2] == "."}
        for role, name in values.items():
            if role[1:2] == ".":
                side = known.get(name.rsplit(":", 1)[-1].casefold())
                _need(not side or side == role[0],
                      f"Left and right disagree for {name}", f"{name} の左右の指定が逆です")
        return values
    # Never combine limbs from different namespaces or infer sides from mesh labels.
    spaces = {}
    for actual in parents:
        prefix, _, name = actual.rpartition(":")
        lookup = spaces.setdefault(prefix, {})
        key = name.casefold()
        lookup[key] = None if key in lookup else actual
    matches = {}
    for lookup in spaces.values():
        for scheme in _names():
            found = tuple(lookup.get(k.casefold()) for k in scheme)
            if not all(found[:22]):
                continue
            n = 52 if all(found) else 22
            mapping = dict(zip(_ALL[:n], found[:n]))
            try:
                valid = _validate_map(parents, mapping)
            except ValueError:
                continue
            matches[found[:n]] = valid
    _need(matches, "No complete humanoid chain. Supply an explicit map.",
          "人型の親子関係を確認できません。対応表を指定してください")
    longest = max(map(len, matches))
    best = [v for v in matches.values() if len(v) == longest]
    _need(len(best) == 1 and len({k[:22] for k in matches}) == 1,
          "Ambiguous humanoid chains. Supply an explicit map.",
          "複数の骨格が該当します。対応表を指定してください")
    return best[0]


def _sample(stream, bones, n):
    for item in _seq(bones, n, n):
        position, basis = _seq(item, 2, 2)
        for v in (position, *_seq(basis, 3, 3)):
            stream.write(" " + " ".join(_scalar(x, -1e6, 1e6) for x in _seq(v, 3, 3)))


def _number(raw):
    _check(raw.isascii() and raw.isdigit() and len(raw) <= 20 and int(raw) < 1 << 64)
    value = struct.unpack(">d", int(raw).to_bytes(8, "big"))[0]
    _check(math.isfinite(value))
    return value


def _read_batch(source, target, frames):
    """Return local translations and rotations, in world distance units and bone axes."""
    n = len(source)
    _need(n in (22, 52) and 0 < len(frames) <= _BATCH,
          "Unexpected motion dimensions", "骨の本数かコマ数が範囲外です")
    stream = io.StringIO()
    stream.write(f"motion_map {n} {len(frames)}")
    for pose in (source, target, *frames):
        _sample(stream, pose, n)
    lines = query(stream.getvalue()).splitlines()
    if lines and lines[0].startswith("skin_rejected "):
        reason = lines[0].split()[-1]
        raise ValueError(_text(f"Cannot transfer motion ({reason}). Check rest axes and proportions.",
                               f"動作を移せません（{reason}）。初期の向きと体格を確認してください"))
    _check(len(lines) == 1 + len(frames) * n)
    header = lines[0].split()
    _check(len(header) == 5 and header[:3] == ["motion", str(n), str(len(frames))]
           and header[4] in ("fit", "same"))
    ratio = _number(header[3])
    _check(0 < ratio <= 10000.)
    result = []
    for start in range(1, len(lines), n):
        frame = []
        for line in lines[start:start+n]:
            words = line.split()
            _check(len(words) == 13 and words[0] == "pose")
            row = tuple(_number(w) for w in words[1:])
            frame.append((row[:3], (row[3:6], row[6:9], row[9:12])))
        result.append(frame)
    return result, ratio, header[4]
