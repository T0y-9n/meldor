# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate joint footprints and rank safe attempts using the Rattle kernel."""

from itertools import combinations
import math
from .dispatch import run as run_native

from .features import world
from .modeler import encode_value, require


def query(kernel, lines):
    out = run_native(
        kernel,
        input="\n".join(lines) + "\n",
        capture_output=True,
        check=False,
        timeout=180,
        encoding="utf-8",
    )
    require(out.returncode == 0, out.stderr[-800:] or "measurement kernel failed")
    rows = [line.split() for line in out.stdout.splitlines()]
    require(rows and rows[-1] == ["end"], "truncated measurement")
    return rows[:-1]


def encode_body(scene, name):
    mesh = scene["meshes"][scene["instances"][name]["mesh"]]
    return encode_geometry(mesh, (world(scene, name, p) for p in mesh["v"]))


def encode_geometry(mesh, points):
    numbers = ["body", str(len(mesh["v"])), str(len(mesh["f"]))]
    for point in points:
        numbers.extend(encode_value(float(x)) for x in point)
    for f in mesh["f"]:
        numbers.extend(map(str, [len(f), *f]))
    return " ".join(numbers)


def gauge(scene, rule, kernel):
    names = sorted(scene["instances"])
    a, b = rule["datum"], rule["part"]
    require(a != b and a in names and b in names, "missing or repeated joint member")
    axis = rule["axis"]
    tol = rule["tolerance_m"]
    desired = rule["clearance_m"]
    rows = [encode_body(scene, n) for n in names]
    args = [
        "gauge",
        names.index(a),
        names.index(b),
        *axis,
        int(desired is not None),
        desired if desired is not None else 0,
        tol,
    ]
    rows.append(" ".join(encode_value(x) for x in args))
    rows.extend(f"clash {i} {j}" for i, j in combinations(range(len(names)), 2))
    fit, *risks = query(kernel, rows)
    require(
        fit[0] == "fit" and len(fit) == 7 and fit[1] in ("adjust", "keep", "defer"),
        "missing footprint",
    )
    gap, surface, *point = map(float, fit[2:])
    require(
        all(math.isfinite(x) for x in (gap, surface, *point)) and surface >= 0,
        "invalid measurement",
    )
    require(
        all(len(row) == 3 and row[0] == "risk" for row in risks),
        "unexpected kernel output",
    )
    return {
        "action": fit[1],
        "gap_m": round(gap, 12),
        "contact_area_m2": round(surface, 16),
        "position_m": [round(x, 12) for x in point] if surface else None,
        "possible_interference": [[names[int(i)], names[int(j)]] for _, i, j in risks],
    }


def rank(candidates, kernel):
    """Resolve a semantic tie explicitly. Equivalent names have a stable order."""
    rows = sorted(candidates, key=lambda c: c["id"])
    names = [c["id"] for c in rows]
    purposes = sorted({c["purpose"] for c in rows})
    require(
        len(names) == len(set(names)) and not {"none", "ambiguous"}.intersection(names),
        "reserved or duplicate plan name",
    )
    args = ["choose"]
    for i, item in enumerate(rows):
        count, distance, triangles = item["cost"]
        require(
            type(count) is int
            and count > 0
            and type(triangles) is int
            and triangles >= 0
            and math.isfinite(distance)
            and 0 <= distance < 1e8,
            "invalid repair cost",
        )
        args.extend(
            map(
                str,
                (
                    i,
                    purposes.index(item["purpose"]),
                    count,
                    round(distance * 1e9),
                    triangles,
                ),
            )
        )
    (result,) = query(kernel, [" ".join(args)])
    require(len(result) == 2 and result[0] == "choice", "missing repair selection")
    choice = result[1]
    return choice if choice in ("none", "ambiguous") else names[int(choice)]
