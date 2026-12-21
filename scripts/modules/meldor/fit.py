# SPDX-License-Identifier: GPL-3.0-or-later
"""Try joint repairs on independent designs and return a reversible decision."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path

from .diagnose import compact, encode_source, record
from .features import world
from .fitting import gauge, rank
from .modeler import TOKEN, dump, generate, number, require

MEASURE = {"datum", "part", "axis", "clearance_m", "tolerance_m"}
REQUIRED = MEASURE | {"format", "protected", "plans"}
OPTIONAL = {"max_travel_m", "pin_far_end", "joint"}
ACTIONS = {"slide", "datum", "split", "extend"}


def digest(data):
    return sha256(encode_source(data)).hexdigest()


def vector(v):
    require(isinstance(v, list) and len(v) == 3, "expected three coordinates")
    return [number(x) for x in v]


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def valid_name(s):
    return isinstance(s, str) and TOKEN.fullmatch(s)


def validate(rule, scene):
    require(
        isinstance(rule, dict) and REQUIRED <= rule.keys() <= REQUIRED | OPTIONAL,
        "unknown or missing joint fields",
    )
    require(rule["format"] == "Polaris.Joint/1", "unsupported joint format")
    names = scene["instances"]
    a, b = rule["datum"], rule["part"]
    locked = rule["protected"]
    require(
        isinstance(locked, list)
        and all(valid_name(x) and x in names for x in (a, b, *locked))
        and a != b
        and len(locked) == len(set(locked)),
        "invalid joint member or protection",
    )
    normal = vector(rule["axis"])
    length = math.hypot(*normal)
    require(length > 1e-12, "zero axis")
    axis = [v / length for v in normal]
    require(
        rule["clearance_m"] is None or number(rule["clearance_m"]) >= 0,
        "negative clearance",
    )
    require(
        number(rule["tolerance_m"]) >= 0 and number(rule.get("max_travel_m", 0)) >= 0,
        "negative tolerance or travel",
    )
    require(type(rule.get("pin_far_end", False)) is bool, "invalid pin")
    require(
        rule.get("joint", "seat") in ("seat", "socket", "rebate", "lens", "mount"),
        "unknown joint",
    )
    require(
        isinstance(rule["plans"], list) and len(rule["plans"]) <= 64, "invalid plans"
    )
    ids = {"none", "ambiguous"}
    for step in rule["plans"]:
        fields = {"id", "purpose", "action"}
        require(
            isinstance(step, dict)
            and fields <= step.keys() <= fields | {"segments", "tangent_m"},
            "invalid plan fields",
        )
        require(
            valid_name(step["id"])
            and step["id"] not in ids
            and valid_name(step["purpose"]),
            "reserved or duplicate plan name or missing purpose",
        )
        ids.add(step["id"])
        require(
            isinstance(step["action"], str) and step["action"] in ACTIONS,
            "unknown action",
        )
        if "segments" in step:
            n = step["segments"]
            require(
                type(n) is int
                and 3 <= n <= 1024
                and step["action"] in ("slide", "extend"),
                "invalid segments",
            )
        if "tangent_m" in step:
            t = vector(step["tangent_m"])
            require(
                step["action"] == "slide" and abs(dot(t, axis)) <= 1e-12,
                "not tangential",
            )
    return axis


def diagnosis(source, rule, m):
    if m["action"] != "adjust":
        return None
    feature = rule["part"] + "/seat/" + rule["datum"]
    event = {k: rule[k] for k in MEASURE}
    event.update(operation="measure_joint", target=feature)
    return record(
        digest(source),
        event,
        rule["part"],
        feature,
        m["position_m"],
        "signed_gap",
        rule["clearance_m"],
        m["gap_m"],
        rule["tolerance_m"],
        {
            "operation": "try_plans",
            "correction_m": round(rule["clearance_m"] - m["gap_m"], 12),
        },
        known=False,
        contact_area_m2=m["contact_area_m2"],
    )


def replay_joint(source, kernel, event, original):
    require(
        event.keys() == MEASURE | {"operation", "target"}, "invalid joint measurement"
    )
    rule = {k: event[k] for k in MEASURE}
    rule.update(format="Polaris.Joint/1", protected=[], plans=[])
    scene, _, report = generate(source, kernel, repair=False)
    require(report["valid"], "invalid baseline")
    validate(rule, scene)
    rebuilt = diagnosis(source, rule, gauge(scene, rule, kernel))
    require(rebuilt and compact(rebuilt) == compact(original), "joint replay mismatch")
    return original


def position(design, name):
    place = next(
        (op for op in design.get("layout", []) if op[:2] == ["place", name]), None
    )
    require(place is not None, "unsupported_placement")
    return place


def single_user(design, scene, place):
    tag = place[2]
    mesh = next((m for m in design.get("meshes", []) if m[0] == tag), None)
    require(mesh is not None, "unsupported_mesh")
    if sum(item["mesh"] == tag for item in scene["instances"].values()) > 1:
        mesh = deepcopy(mesh)
        i = 1
        while f"Fit.{i}" in scene["meshes"]:
            i += 1
        mesh[0] = place[2] = f"Fit.{i}"
        design["meshes"].append(mesh)
    return mesh


def shift(row, vector):
    for i, d in enumerate(vector):
        if d:
            row[3 + i] = number(row[3 + i] + d)


def propose(source, scene, rule, axis, step, delta):
    draft = deepcopy(source)
    action = step["action"]
    a, b = rule["datum"], rule["part"]
    along = [delta * n for n in axis]
    scale = 0.5 if action == "split" else 1.0
    if action in ("datum", "split"):
        shift(position(draft, a), [-scale * d for d in along])
    if action != "datum":
        place = position(draft, b)
        if action == "extend" or "segments" in step:
            mesh = single_user(draft, scene, place)
            kind = mesh[2]
            if "segments" in step:
                require(kind == "cylinder", "unsupported_mesh")
                mesh[7] = step["segments"]
            if action == "extend":
                require(axis == [0, 0, 1], "unsupported_axis")
                require(
                    kind in ("cylinder", "box", "extrude", "shell"), "unsupported_mesh"
                )
                if kind == "shell":
                    require(len(mesh) == 10 and mesh[3] == mesh[4], "unsupported_mesh")
                index = {"box": 5, "cylinder": 4, "extrude": 3, "shell": 5}[kind]
                mesh[index] -= delta
                require(mesh[index] > 0, "invalid_length")
                # Shell vertices start at z=0. The others pivot about mid-height.
                scale = 1.0 if kind == "shell" else 0.5
        tangent = step.get("tangent_m", [0, 0, 0])
        shift(place, [scale * d + t for d, t in zip(along, tangent)])
    target = {a, b}
    if not rule["clearance_m"] and not any(
        {x, y} == target for x, y, _ in scene["joints"]
    ):
        draft.setdefault("joints", []).append([a, b, rule.get("joint", "seat")])
    return draft


def surface(scene, name):
    item = scene["instances"][name]
    mesh = scene["meshes"][item["mesh"]]
    return item, mesh, scene["materials"][mesh["material"]]


def end_points(scene, name, axis):
    points = [world(scene, name, p) for p in surface(scene, name)[1]["v"]]
    extreme = max(dot(p, axis) for p in points)
    return sorted(
        tuple(round(n, 10) for n in p) for p in points if extreme - dot(p, axis) <= 1e-9
    )


def inspect_attempt(source, scene, initial, rule, axis, step, delta, kernel, attempt):
    draft = propose(source, scene, rule, axis, step, delta)
    try:
        result, _, report = generate(draft, kernel, repair=False)
    except ValueError as error:
        raise ValueError("invalid_geometry") from error
    require(not report["topology_errors"], "invalid_topology")
    require(report["valid"], "design_constraint")
    require(result["instances"].keys() == scene["instances"].keys(), "changed_members")
    changed = sorted(
        n for n in scene["instances"] if surface(scene, n) != surface(result, n)
    )
    require(changed, "no_motion")
    attempt["changed"] = changed
    require(not set(changed).intersection(rule["protected"]), "protected")
    b = rule["part"]
    if rule.get("pin_far_end"):
        require(end_points(scene, b, axis) == end_points(result, b, axis), "pinned_end")
    # A second joint on a moved member needs its own constraints. Do not
    # silently break it while solving a different pair.
    for x, y, _ in scene["joints"]:
        if {x, y} != {rule["datum"], b}:
            require(not {x, y}.intersection(changed), "other_joint")
    travel = math.fsum(
        math.dist(scene["instances"][n]["position"], result["instances"][n]["position"])
        for n in changed
    )
    if step["action"] == "extend":
        # Count the stroke of the mating face, not half the stroke at the pivot.
        travel = abs(delta)
    cost = [
        len(changed),
        round(travel, 12),
        max(0, report["triangles"] - initial["triangles"]),
    ]
    attempt["cost"] = cost
    if "max_travel_m" in rule:
        require(cost[1] <= rule["max_travel_m"], "travel_limit")
    measured = gauge(result, rule, kernel)
    attempt["gap_m"] = measured["gap_m"]
    if measured["possible_interference"]:
        attempt["risk"] = measured["possible_interference"]
        raise ValueError("interference")
    require(measured["position_m"] is not None, "no_footprint")
    require(measured["action"] == "keep", "wrong_clearance")
    return draft, measured


def inverse(before, after):
    patch = {}
    for key in ("layout", "meshes", "joints"):
        old = before.get(key, [])
        new = after.get(key, [])
        if old != new:
            patch[key] = {
                "length": len(old) if key in before else None,
                "rows": [[i, row] for i, row in enumerate(old) if row != new[i]],
            }
    return deepcopy(patch)


def undo(current, report):
    require(
        report["format"] == "Polaris.Fit/1"
        and digest(current) == report["result_sha256"],
        "design changed since fit",
    )
    restored = deepcopy(current)
    for key, edit in report["undo"].items():
        require(key in ("layout", "meshes", "joints"), "invalid reverse patch")
        length = edit["length"]
        if length is None:
            del restored[key]
        else:
            require(
                type(length) is int and 0 <= length <= len(restored[key]), "bad length"
            )
            del restored[key][length:]
            for i, row in edit["rows"]:
                require(type(i) is int and 0 <= i < length, "bad row")
                restored[key][i] = deepcopy(row)
    require(digest(restored) == report["source_sha256"], "reverse patch mismatch")
    return restored


def rejection(cost, best):
    for value, base, reason in zip(
        cost, best, ("more_parts", "more_travel", "more_triangles")
    ):
        if value != base:
            return reason
    return "equivalent"


def decide(source, rule, kernel):
    scene, _, initial = generate(source, kernel, repair=False)
    require(initial["valid"], "resolve baseline constraints before fitting")
    axis = validate(rule, scene)
    before = gauge(scene, rule, kernel)
    report = {
        "format": "Polaris.Fit/1",
        "source_sha256": digest(source),
        "before": before,
        "diagnosis": diagnosis(source, rule, before),
        "attempts": [],
        "winner": None,
    }

    def finish(decision, reason, final=source, after=before):
        report.update(
            decision=decision,
            reason=reason,
            after=after,
            result_sha256=digest(final),
            undo=inverse(source, final),
        )
        return deepcopy(final), deepcopy(report)

    if rule["clearance_m"] is None:
        return finish("defer", "unknown_clearance")
    if before["position_m"] is None:
        return finish("defer", "no_footprint")
    if rule["clearance_m"] > 0 and any(
        {a, b} == {rule["datum"], rule["part"]} for a, b, _ in scene["joints"]
    ):
        return finish("defer", "design_constraint")
    if before["action"] == "keep":
        if before["possible_interference"]:
            return finish("defer", "interference")
        return finish("keep", "within_tolerance")
    delta = rule["clearance_m"] - before["gap_m"]
    valid = []
    choices = {}
    for step in rule["plans"]:
        attempt = {k: step[k] for k in ("id", "action", "purpose")}
        report["attempts"].append(attempt)
        try:
            choices[step["id"]] = inspect_attempt(
                source, scene, initial, rule, axis, step, delta, kernel, attempt
            )
        except ValueError as error:
            attempt["reason"] = str(error)
        else:
            valid.append(attempt)
    winner = rank(valid, kernel)
    if winner == "none":
        return finish("defer", "no_safe_plan")

    def key(item):
        count, distance, extra = item["cost"]
        return count, round(distance * 1e9), extra

    best = min(map(key, valid))
    for item in valid:
        reason = rejection(key(item), best)
        if item["id"] == winner:
            reason = "selected"
        elif winner == "ambiguous" and reason == "equivalent":
            reason = "ambiguous_purpose"
        item["reason"] = reason
    if winner == "ambiguous":
        return finish("defer", "ambiguous_purpose")
    report["winner"] = winner
    return finish("repair", "selected", *choices[winner])
