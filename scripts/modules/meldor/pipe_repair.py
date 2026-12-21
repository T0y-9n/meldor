# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit detached end rings using a fresh Rattle assembly as the mating datum.

宇宙ステーションの配管が外れたとき、再生成した取付面を基準に端の位置を調べます。
"""

import math
import re
from collections import Counter
from copy import deepcopy

from .features import PIPE, cap_center, local_shift, tube_features


def same(value, message):
    if not value:
        raise ValueError("pipe inspection: " + message)


def reconcile(edited, reference, tol, repair):
    """Only detached tube data can differ. Transform and topology drift need a new design.

    No checks from the edited file are trusted. On a successful run the measured
    assembly is rechecked separately, including contacts in the Blender adapter.
    """
    for field in ("materials", "joints"):
        same(edited[field] == reference[field], "changed " + field)
    original = reference["meshes"]
    instances = edited["instances"]
    same(instances.keys() == reference["instances"].keys(), "different part set")
    # Keep the actual edits. Never mutate a linked prototype or the input file.
    candidate = deepcopy(edited)
    meshes = candidate["meshes"]
    same(
        all(meshes[k] == v for k, v in original.items() if k in meshes)
        and original.keys() <= meshes.keys(),
        "changed shared geometry",
    )
    refs = Counter(obj["mesh"] for obj in instances.values())
    same(meshes.keys() == refs.keys(), "unused or missing mesh")
    same(set(candidate) == set(reference), "unrecognized scene fields")
    candidate["checks"] = deepcopy(reference["checks"])
    faults = []
    corrections = []
    for name, obj in instances.items():
        base = reference["instances"][name]
        tag = obj["mesh"]
        proto = base["mesh"]
        same(obj == {**base, "mesh": tag}, f"placement changed at {name}")
        if tag == proto:
            continue
        match = PIPE.fullmatch(name)
        same(
            match
            and tag not in original
            and refs[tag] == 1
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,54}", tag),
            f"expected detached pipe at {name}",
        )
        ref = original[proto]
        tube = meshes[tag]
        pts = tube["v"]
        same(
            {**tube, "v": ref["v"]} == ref and len(pts) == len(ref["v"]),
            "changed topology or finish at " + name,
        )
        same(
            all(
                len(pt) == 3
                and all(
                    type(x) in (float, int) and math.isfinite(x) and abs(x) < 1e7
                    for x in pt
                )
                for pt in pts
            ),
            "invalid vertices at " + name,
        )
        ends = tube_features(reference, name)
        repairs = []
        for end, binding in ends.items():
            post = binding["socket"]
            indices = binding["indices"]
            actual = cap_center(candidate, name, indices)
            target = binding["position_m"]
            world_delta = [b - a for a, b in zip(actual, target)]
            distance = math.hypot(*world_delta)
            local = local_shift(obj, world_delta)
            # Never overwrite a change in shape, orientation or radius as if
            # it were just a loose end. The matched contour must be rigid.
            for idx in indices:
                predicted = [x + d for x, d in zip(pts[idx], local)]
                same(
                    math.dist(predicted, ref["v"][idx]) < 1e-7,
                    f"deformed section at {name}.{end}",
                )
            if round(distance, 12) <= tol:
                continue
            faults.append(
                {
                    "part": name,
                    "end": end,
                    "socket": post,
                    "kind": "pipe_end_offset",
                    "observed": distance,
                    "target": 0,
                    "unit": "m",
                    "center": actual,
                    "seat": target,
                    "original_ring": [pts[i] for i in indices],
                    "feature": binding["id"],
                }
            )
            if not repair:
                continue
            for idx in indices:
                pts[idx] = ref["v"][idx].copy()
            same(
                math.dist(cap_center(candidate, name, indices), target) <= tol,
                "residual at " + name,
            )
            repairs.append(
                {
                    "part": name,
                    "field": "pipe_end",
                    "end": end,
                    "socket": post,
                    "delta_world_m": world_delta,
                    "vertices": len(indices),
                }
            )
        if repairs:
            # Rejoin only when every face, material and vertex matches.
            linked = tube == ref
            if linked:
                candidate["instances"][name]["mesh"] = proto
                del meshes[tag]
            corrections.extend({**item, "relinked": linked} for item in repairs)
    return candidate, faults, corrections
