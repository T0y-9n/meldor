# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, replayable measurements tied to parts, named features and operations."""

from copy import deepcopy
from hashlib import sha256
import argparse
import json
import math
from pathlib import Path

from .features import catalog, local_shift, locate, tube_features, world
from .modeler import TOL, dump, generate, mesh_check, number, require
from .passages import EPS as BORE_TOL
from .pipe_repair import reconcile

LIMIT = 2048


def encode_source(source):
    return json.dumps(
        source,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def compact(record):
    raw = encode_source(record)
    require(len(raw) <= LIMIT, "diagnostic exceeds 2048 bytes")
    return raw


def clean_point(p):
    return [round(n, 12) for n in p]


def baseline(source, kernel):
    scene, _, initial = generate(source, kernel, repair=False)
    require(initial["valid"], "a conforming baseline design is required")
    return scene, catalog(scene, source), sha256(encode_source(source)).hexdigest()


def record(
    digest,
    event,
    part,
    feature,
    at,
    condition,
    target,
    observed,
    tolerance,
    suggestion,
    *,
    known=True,
    **detail,
):
    # Retain a compact edit, never the source mesh, file names or vertex numbers.
    issue = {
        "format": "Polaris.Diagnosis/1",
        "part": part,
        "feature": feature,
        "frame": "world",
        "position_m": clean_point(at),
        "condition": condition,
        "unit": "m",
        "expected": round(target, 12),
        "observed": round(observed, 12),
        "deviation": round(abs(observed - target), 12),
        "tolerance": tolerance,
        "cause": (
            {"operation": event["operation"], "target": event["target"]}
            if known
            else {"status": "unknown"}
        ),
        "suggestion": suggestion,
        "replay": {
            "design_sha256": digest,
            "edit": event,
            "basis": "edit" if known else "measurement",
        },
        **detail,
    }
    compact(issue)
    return issue


def outward_limit(scene, design, name):
    """Measure the most exposed point against the designed frustum or end face."""
    s = design["station"]
    index = int(name[1 : name.index("_")]) - 1
    z0, z1, r0, r1 = s["levels"][index][:4]
    ox, oy, oz = s["origin"]
    height = (z1 - z0) * s["height"] * s["scale"]
    zbase = oz + z0 * s["height"] * s["scale"]
    vertices = scene["meshes"][scene["instances"][name]["mesh"]]["v"]
    excess = -math.inf
    witness = None
    for p in vertices:
        x, y, z = world(scene, name, p)
        h = z - zbase
        radius = (r0 + (r1 - r0) * h / height) * s["radius"] * s["scale"]
        amount = max(math.hypot(x - ox, y - oy) - radius, -h, h - height)
        if amount > excess or (amount == excess and (x, y, z) < witness):
            excess, witness = amount, (x, y, z)
    return max(0.0, excess), witness


def move_copy(scene, event, binding):
    # Share unmodified geometry read-only. Detach just one instance if an
    # individual end is moved, so edits never leak into linked siblings.
    part = binding["part"]
    original = scene["instances"][part]
    current = {**original}
    moved = {**scene, "instances": {**scene["instances"], part: current}}
    vector = event["offset_m"]
    if "/port/" in event["target"]:
        end = event["target"].rsplit("/", 1)[1]
        ring = tube_features(scene, part)[end]["indices"]
        local = local_shift(original, vector)
        mesh = deepcopy(scene["meshes"][original["mesh"]])
        for i in ring:
            mesh["v"][i] = [a + b for a, b in zip(mesh["v"][i], local)]
        slot = "Edit." + part
        require(slot not in scene["meshes"], "duplicate edit mesh")
        moved["meshes"] = {**scene["meshes"], slot: mesh}
        current["mesh"] = slot
        topo = mesh_check(slot, mesh)
        require(
            not any(
                topo[k]
                for k in (
                    "non_manifold_edges",
                    "broken_vertex_fans",
                    "degenerate",
                    "loose",
                )
            )
            and topo["volume_m3"] > 0,
            "invalid edited surface",
        )
    else:
        current["position"] = [a + b for a, b in zip(original["position"], vector)]
    return moved


def inspect_move(source, base, scene, event, known=True):
    pristine, book, digest = base
    key = event["target"]
    binding = locate(book, key)
    part = binding["part"]
    target = binding["position_m"]
    extra = {}
    if "/port/" in key:
        end = key.rsplit("/", 1)[1]
        port = tube_features(scene, part)[end]
        require(port["socket"] == binding["socket"], "changed receiving socket")
        at = port["position_m"]
        measured = math.dist(at, target)
        condition = "tube_end_at_socket"
        extra["socket"] = binding["socket"]
        repair = {
            "operation": "translate",
            "target": key,
            "offset_m": clean_point([a - b for a, b in zip(target, at)]),
        }
    elif key.endswith("/seat/bottom"):
        from .features import support_datum

        at = support_datum(scene, part)
        measured = math.dist(at, target)
        condition = "support_on_datum"
        repair = {
            "operation": "translate",
            "target": key,
            "offset_m": clean_point([a - b for a, b in zip(target, at)]),
        }
    elif key.endswith("/envelope/outer"):
        measured, at = outward_limit(scene, source, part)
        condition = "armor_within_envelope"
        actual = scene["instances"][part]["position"]
        origin = pristine["instances"][part]["position"]
        repair = {
            "operation": "translate",
            "target": key,
            "offset_m": clean_point([a - b for a, b in zip(origin, actual)]),
        }
        target = [x + d for x, d in zip(at, repair["offset_m"])]
    else:
        raise ValueError("a named station port, seat or envelope is required")
    if round(measured, 12) <= TOL:
        return []
    return [
        record(
            digest,
            event,
            part,
            key,
            at,
            condition,
            0.0,
            measured,
            TOL,
            repair,
            known=known,
            expected_position_m=clean_point(target),
            **extra,
        )
    ]


def inspect_cut(source, kernel, base, event):
    scene, book, digest = base
    binding = locate(book, event["target"])
    require(
        binding.get("operation") == "difference" and binding["tool"] == "cylinder",
        "a named cylinder cut is required",
    )
    tag = binding["prototype"]
    revised = deepcopy(source)
    body = next(s for s in revised["solids"] if s["name"] == tag)
    cut = next(step for step in body["steps"] if step[1] == binding["step"])
    suggestion = {
        "operation": "set_cut",
        "target": event["target"],
        "center_m": cut[3:6],
        "height_m": cut[10],
    }
    cut[3:6] = event["center_m"]
    cut[10] = event["height_m"]
    _, _, report = generate(revised, kernel, repair=False)
    require(not report["topology_errors"], "cut damaged the boundary")
    if report["valid"]:
        return []
    results = []
    for name, obj in scene["instances"].items():
        if obj["mesh"] != tag:
            continue
        groups = {}
        for route in report["solids"][tag].get("routes", []):
            for span in route["obstructions"]:
                ends = sorted(
                    tuple(clean_point(world(scene, name, span[k])))
                    for k in ("start", "end")
                )
                key = tuple(ends)
                issue = groups.setdefault(
                    key, {"routes": [], "length": span["length_m"]}
                )
                issue["routes"].append([route["from"], route["to"]])
        for (a, b), values in groups.items():
            mid = [(x + y) / 2 for x, y in zip(a, b)]
            results.append(
                record(
                    digest,
                    event,
                    name,
                    event["target"],
                    mid,
                    "passage_without_partition",
                    0.0,
                    values["length"],
                    BORE_TOL,
                    suggestion,
                    routes=sorted(values["routes"]),
                    wall_m=[list(a), list(b)],
                )
            )
    require(results, "invalid cut without a measured partition")
    return results


def audit_change(source, kernel, event, *, base=None):
    require(
        isinstance(event, dict) and isinstance(event.get("target"), str),
        "expected a named edit",
    )
    op = event.get("operation")
    require(op in ("translate", "set_cut"), "unknown operation")
    fields = {"offset_m"} if op == "translate" else {"center_m", "height_m"}
    require(set(event) == {"operation", "target"} | fields, "invalid edit fields")
    coords = event["offset_m"] if op == "translate" else event["center_m"]
    require(isinstance(coords, list) and len(coords) == 3, "three coordinates required")
    for x in coords:
        number(x)
    if base is None:
        base = baseline(source, kernel)
    require(base[2] == sha256(encode_source(source)).hexdigest(), "wrong design")
    if op == "set_cut":
        require(number(event["height_m"]) > 0, "positive height required")
        return inspect_cut(source, kernel, base, event)
    binding = locate(base[1], event["target"])
    require("position_m" in binding and "station" in source, "expected station feature")
    moved = move_copy(base[0], event, binding)
    return inspect_move(source, base, moved, event)


def diagnose_scene(source, base, edited):
    """Report rigid, detached pipe ends. An offset alone cannot prove its cause."""
    require(
        "station" in source and base[2] == sha256(encode_source(source)).hexdigest(),
        "wrong design",
    )
    checked, faults, _ = reconcile(edited, base[0], TOL, repair=False)
    results = []
    for fault in faults:
        event = {
            "operation": "translate",
            "target": fault["feature"],
            "offset_m": clean_point(
                [c - s for c, s in zip(fault["center"], fault["seat"])]
            ),
        }
        actual = inspect_move(source, base, checked, event, known=False)
        if not actual:
            continue
        # Canonicalize sub-picometre differences introduced by a world/local
        # round trip. Reject any change the small replay cannot account for.
        binding = locate(base[1], event["target"])
        rebuilt = move_copy(base[0], event, binding)
        simulated = inspect_move(source, base, rebuilt, event, known=False)
        require(
            len(simulated) == 1
            and math.dist(actual[0]["position_m"], simulated[0]["position_m"]) <= 1e-10
            and abs(simulated[0]["deviation"] - fault["observed"]) <= 1e-10,
            "measured end cannot be replayed",
        )
        results.extend(simulated)
    return sorted(results, key=lambda i: i["feature"])


def replay(source, kernel, diagnosis, *, base=None):
    compact(diagnosis)
    require(diagnosis["format"] == "Polaris.Diagnosis/1", "unknown replay format")
    recipe = diagnosis["replay"]
    require(
        sha256(encode_source(source)).hexdigest() == recipe["design_sha256"],
        "replay design mismatch",
    )
    event = recipe["edit"]
    require(isinstance(event, dict), "invalid replay event")
    if event.get("operation") == "measure_joint":
        from .fit import replay_joint

        return replay_joint(source, kernel, event, diagnosis)
    if base is None:
        base = baseline(source, kernel)
    issues = audit_change(source, kernel, event, base=base)
    if recipe.get("basis") == "measurement":
        require(
            event["operation"] == "translate" and "/port/" in event["target"],
            "invalid measured replay",
        )
        rebuilt = move_copy(base[0], event, locate(base[1], event["target"]))
        issues = inspect_move(source, base, rebuilt, event, known=False)
    require(
        any(compact(item) == compact(diagnosis) for item in issues), "replay mismatch"
    )
    return diagnosis
