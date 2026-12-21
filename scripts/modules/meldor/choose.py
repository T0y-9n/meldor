# SPDX-License-Identifier: GPL-3.0-or-later
"""Choose a construction by testing resized bodies against their mating fixtures."""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from .construction import METHODS, check_recipe, construct, resize
from .fitting import gauge, rank
from .links import Session, differences
from .modeler import dump, generate, number, require


def partial(before, design, kernel):
    """Rebuild changed solid definitions only. Placement and material stay local."""
    before.verify_unchanged()
    old = before.design
    for k in ("format", "layout", "materials", "joints"):
        require(old.get(k) == design.get(k), "fixture layout changed")
    known = {s["name"]: s for s in old["solids"]}
    changed = [s for s in design["solids"] if s != known.get(s["name"])]
    names = {s["name"] for s in changed}
    require(set(known) == {s["name"] for s in design["solids"]}, "fixture set changed")
    scene = deepcopy(before.scene)
    if changed:
        pieces = {
            "format": design["format"],
            "materials": design["materials"],
            "solids": changed,
            "layout": [row for row in design["layout"] if row[2] in names],
        }
        new, _, report = generate(pieces, kernel, repair=False)
        require(report["valid"], "invalid changed solid")
        scene["meshes"].update(new["meshes"])
    return scene, sorted(names)


def evaluate(spec, method, kernel, base=None):
    design, fixtures = construct(spec, method)
    session = Session.start(design, kernel)
    report = session.report["solids"]["body"]
    matches = {}
    for name, axis in fixtures.items():
        rule = {
            "datum": "part",
            "part": name,
            "axis": axis,
            "tolerance_m": 1e-6,
            "clearance_m": 0,
        }
        fit = gauge(session.scene, rule, kernel)
        require(
            fit["action"] == "keep"
            and fit["contact_area_m2"] > 0
            and not fit["possible_interference"],
            name + " has no safe seat",
        )
        matches[name] = fit
    route = report["routes"][0] if report["routes"] else report["insertion"]
    require(route["open"], "blocked passage")
    steps = design["solids"][0]["steps"]
    # Each numeric field is an input the designer would have to maintain in
    # the expanded recipe. Fixed inspection fixtures are identical for both.
    count = sum(len(s) - 3 for s in steps)
    triangles = len(session.scene["meshes"]["body"]["f"])
    row = {
        "name": method,
        "fields": count,
        "triangles": triangles,
        "wall": report["wall"],
        "joints": matches,
        "clearance_m": route["clearance_m"],
        "required_radius_m": route["required_radius_m"],
        "valid": True,
    }
    if base is not None:
        local, generated = partial(base, design, kernel)
        require(
            local == session.scene, "partial rebuild differs from full construction"
        )
        row.update(
            rebuilt=generated,
            changed=differences(base.scene, session.scene),
            matches_full=True,
        )
    return row, session


def select(spec, kernel, factors=(0.8, 1.0, 1.2)):
    tag = check_recipe(spec)
    require(len(factors) > 0, "need at least one size")
    proposals = []
    accepted = {}
    rows = {}
    for method in METHODS[tag]:
        tests = []
        rows[method] = tests
        try:
            base_spec = resize(spec, 1.0)
            initial, base = evaluate(base_spec, method, kernel)
        except ValueError as err:
            tests.append({"factor": 1.0, "valid": False, "error": str(err)})
            continue
        for factor in factors:
            scaled = resize(spec, factor)
            try:
                if factor == 1.0:
                    item = {
                        **initial,
                        "rebuilt": [],
                        "changed": [],
                        "matches_full": True,
                    }
                else:
                    item, _ = evaluate(scaled, method, kernel, base)
                item["value_m"] = scaled["dimensions_m"][spec["vary"]]
            except ValueError as err:
                item = {"valid": False, "error": str(err)}
            tests.append({"factor": factor, **item})
        if all(r["valid"] for r in tests):
            proposals.append(
                {
                    "id": method,
                    "purpose": tag,
                    "cost": [initial["fields"], 0.0, initial["triangles"]],
                }
            )
            accepted[method] = base.design
    winner = rank(proposals, kernel)
    reason = "no_safe_method"
    if winner in accepted:
        if len(accepted) == 1:
            reason = "only_safe_method"
        elif len({p["cost"][0] for p in proposals}) > 1:
            reason = "fewer_numeric_fields"
        elif len({p["cost"][2] for p in proposals}) > 1:
            reason = "fewer_triangles"
        else:
            reason = "equivalent_cost"
    return {
        "part": tag,
        "vary": spec["vary"],
        "methods": rows,
        "chosen": winner,
        "reason": reason,
        "costs": proposals,
    }, accepted.get(winner)
