# SPDX-License-Identifier: GPL-3.0-or-later
"""Polaris Model/1. Exchange ordinary JSON designs with the Rattle mesh kernel."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
from .dispatch import run as run_native
import sys
import time
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from . import asset_library
from .features import catalog
from .hull_data import measure_hull, read_hull
from .hulls import hull_rows
from .measure import measure_station, point
from .pipe_repair import reconcile
from .solids import inspect_solids, solid_rows
from .surface_data import read_surface

VERSION = Path(__file__).with_name("VERSION").read_text(encoding="ascii").strip()
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,54}$")
TOL = 0.00005


def require(valid, message):
    if not valid:
        raise ValueError(message)


def dump(path, data):
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def number(v):
    require(
        type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e7,
        f"invalid dimension {v!r}",
    )
    return v


def validate_design(d):
    require(d["format"] == "Polaris.Model/1", "unsupported format")
    unknown = set(d) - {
        "format",
        "materials",
        "station",
        "meshes",
        "solids",
        "hulls",
        "layout",
        "joints",
        "separate",
        "anchors",
    }
    require(not unknown, f"unknown design keys {unknown}")
    for name, material in d["materials"].items():
        require(
            TOKEN.fullmatch(name) and len(material) == 6,
            "material needs RGB, metallic, roughness, emission",
        )
        require(
            all(0 <= number(c) <= 1 for c in material[:5]) and number(material[5]) >= 0,
            name,
        )
    if "station" in d:
        s = d["station"]
        require(
            set(s)
            <= {
                "origin",
                "scale",
                "height",
                "radius",
                "phase",
                "seam",
                "segments",
                "tube_segments",
                "detail",
                "terminals",
                "thickness",
                "levels",
                "adjust",
                "mounts",
            },
            "unknown station property",
        )
        require(
            set(s["adjust"]) == {"level", "angle", "edge", "lift", "trim"},
            "unknown adjustment",
        )
        require(
            len(s["origin"]) == 3 and 2 <= len(s["levels"]) <= 64, "invalid station"
        )
        for field in ("scale", "radius", "height", "thickness", "seam"):
            require(number(s[field]) > 0, field)
        require(8 <= s["segments"] <= 512 and type(s["segments"]) is int, "segments")
        tier = s.get("detail", 0)
        require(
            type(tier) is int and 0 <= tier <= 2, "station.detail must be 0, 1 or 2"
        )
        sides = s.get("tube_segments", 8)
        require(type(sides) is int and 3 <= sides <= 128, "tube_segments")
        require(type(s["terminals"]) is bool, "terminals")
        used = set()
        for name, dx, dy, dz in s.get("mounts", []):
            match = re.fullmatch(r"L([1-9][0-9]*)_Armor\.[012]", name)
            require(
                match and int(match[1]) <= len(s["levels"]) and name not in used,
                "invalid armor mount",
            )
            used.add(name)
            for a in [dx, dy, dz]:
                number(a)
        for lo, hi, r0, r1, n, style in s["levels"]:
            for dim in (lo, hi, r0, r1):
                number(dim)
            require(
                type(n) is int and type(style) is int, "invalid bay or lens selector"
            )
            require(
                hi > lo
                and min(r0, r1) > 0
                and (n == 0 or 6 <= n <= 180 and n % 3 == 0),
                "invalid level",
            )
            require(style in (0, 1, 2, 3), "unknown port style")
        fit = s["adjust"]
        require(type(fit["level"]) is int, "level must be an integer")
        idx = fit["level"] - 1
        require(
            type(idx) is int and 0 <= idx < len(s["levels"]),
            "adjust.level is one-based",
        )
        if any(fit[x] for x in ("trim", "angle", "lift")):
            require(
                s["levels"][idx][4] > 0 and idx + 1 < len(s["levels"]),
                "no support bay here",
            )
        require(
            s["levels"][-1][4] == 0, "terminal level cannot have a support bay above it"
        )
        require(
            len(s["origin"]) == 3 and all(abs(number(a)) < 1e7 for a in s["origin"]),
            "origin",
        )
        for key in ("angle", "edge", "trim", "lift"):
            number(fit[key])
    for m in d.get("meshes", []):
        name, mat, kind, *args = m
        require(
            TOKEN.fullmatch(name) and mat in d["materials"], "mesh name or material"
        )
        sizes = {"sphere": 2, "box": 4, "cylinder": 5, "curve": 15}
        require(
            (kind in sizes and len(args) == sizes[kind])
            or (kind == "extrude" and 7 <= len(args) <= 4097 and len(args) % 2 == 1)
            or (kind == "shell" and 7 <= len(args) <= 263 and len(args) % 4 == 3),
            "bad shape parameters",
        )
        for a in args:
            number(a)
        # The stage0 protocol encodes sizes separately from binary64 lengths.
        # Reject fractional counts before starting the external process.
        for index, lower, upper in {
            "sphere": [(1, 6, 512)],
            "cylinder": [(4, 3, 1024)],
            "curve": [(1, 3, 512), (2, 2, 512)],
            "shell": [(6, 2, 4096)],
        }.get(kind, ()):
            n = args[index]
            require(
                type(n) is int and lower <= n <= upper,
                f"{name}: invalid subdivision count",
            )
    for action in d.get("layout", []):
        op = action[0]
        require(
            len(action) == {"pair": 6, "place": 8, "row": 10, "ring": 10}.get(op),
            "bad placement",
        )
        if op == "place":
            require(
                type(action[-1]) is int and action[-1] in (0, 1),
                "mirror must be 0 or 1",
            )
        if op in ("ring", "row"):
            require(
                type(action[2]) is int and 1 <= action[2] <= 2048,
                "invalid instance count",
            )
        for x in action[3 if op == "place" else 2 :]:
            number(x)


def encode_value(v):
    # Decimal integers for counts; exact IEEE bits avoid float parsing in stage 0.
    return (
        "~" + str(struct.unpack("<Q", struct.pack("<d", v))[0])
        if type(v) is float
        else str(v)
    )


def commands(d):
    validate_design(d)
    rows = []
    if "station" in d:
        s = d["station"]
        k = s["scale"]
        for lo, hi, r0, r1, n, style in s["levels"]:
            rows.append(
                [
                    "level",
                    lo * k * s["height"],
                    hi * k * s["height"],
                    r0 * k * s["radius"],
                    r1 * k * s["radius"],
                    n,
                    style,
                ]
            )
        fit = s["adjust"]
        rows.append(
            [
                "station",
                *s["origin"],
                s["thickness"] * k,
                s["seam"] * k,
                number(s["phase"]) % 360,
                s["segments"],
                int(s["terminals"]),
                fit["level"] - 1,
                fit["edge"],
                math.radians(math.remainder(fit["angle"], 360)),
                fit["trim"],
                fit["lift"],
                s.get("tube_segments", 8),
                s.get("detail", 0),
            ]
        )
    rows.extend(["mesh", *row] for row in d.get("meshes", []))
    rows.extend(solid_rows(d, TOKEN, number))
    rows.extend(hull_rows(d, TOKEN, number))
    for action in d.get("layout", []):
        row = list(action)
        idx = -2 if row[0] == "place" else -1
        row[idx] = row[idx] % 360
        rows.append(row)
    rows.extend(["joint", *row] for row in d.get("joints", []))
    for row in rows:
        for v in row:
            if isinstance(v, str):
                require(TOKEN.fullmatch(v), f"invalid token {v!r}")
            else:
                number(v)

    return "".join(" ".join(map(encode_value, row)) + "\n" for row in rows)


def read_mesh(text, materials):
    scene = {
        "meshes": {},
        "instances": {},
        "materials": materials,
        "joints": [],
        "checks": [],
    }
    require(text.rstrip().endswith("\nend"), "truncated kernel stream")
    mesh = None
    pending = {}
    for raw in text.splitlines():
        op, *args = raw.split()
        if op == "M":
            name, mat = args
            require(
                name not in scene["meshes"] and mat in materials,
                f"duplicate mesh or missing material {name}/{mat}",
            )
            mesh = {"v": [], "f": [], "smooth": [], "material": mat}
            scene["meshes"][name] = mesh
            if name in pending:
                mesh["surface"] = pending.pop(name)
        elif op in ("reduced", "filleted", "surface_error"):
            part, row = read_surface(op, args)
            require(part not in scene["meshes"], "misplaced surface record")
            pending.setdefault(part, []).append(row)
        elif op == "v":
            p = list(map(float, args))
            require(
                len(p) == 3 and all(math.isfinite(x) for x in p), "non-finite vertex"
            )
            mesh["v"].append(p)
        elif op in ("f", "s"):
            f = list(map(int, args))
            require(min(f) >= 0 and max(f) < len(mesh["v"]), "bad face indices")
            mesh["f"].append(f)
            mesh["smooth"].append(op == "s")
        elif op in ("ring", "hv", "uv", "hull_error"):
            read_hull(mesh, op, args)
        elif op == "relief":
            require(mesh is not None and len(args) == 5, "invalid relief record")
            start, end, x, y, z = map(float, args)
            rows = mesh.setdefault("relief", [])
            require(
                start == (rows[-1][1] if rows else 0)
                and start < end <= 1
                and z > 0
                and abs(x) < 1e-9
                and abs(math.hypot(x, y, z) - 1) < 1e-9,
                "invalid relief section",
            )
            rows.append([start, end, x, y, z])
        elif op == "crossing":
            indices = list(map(int, args))
            require(
                len(indices) == 2 and 0 <= indices[0] < indices[1] < len(mesh["f"]),
                "invalid crossing witness",
            )
            mesh["crossing"] = indices
        elif op == "i":
            key, tag, x, y, z, a, s = args
            require(
                key not in scene["instances"] and tag in scene["meshes"],
                f"duplicate or invalid instance {key}",
            )
            require(
                s in ("-1", "1") and all(math.isfinite(float(t)) for t in [x, y, z, a]),
                "invalid transform",
            )
            scene["instances"][key] = {
                "mesh": tag,
                "position": list(map(float, (x, y, z))),
                "angle": float(a),
                "mirror": int(s),
            }
        elif op == "j":
            scene["joints"].append(args)
        elif op == "q":
            key, kind, obs, target, unit = args
            require(
                unit in ("m", "rad")
                and all(math.isfinite(float(n)) for n in (obs, target)),
                "invalid measurement",
            )
            scene["checks"].append(
                {
                    "part": key,
                    "kind": kind,
                    "observed": float(obs),
                    "target": float(target),
                    "unit": unit,
                }
            )
        elif op != "end" or args:
            raise ValueError(f"unexpected kernel output {op}")
    require(not pending, "unmatched surface records")
    require(scene["instances"], "empty design")
    for item in scene["meshes"].values():
        if "relief" in item:
            require(item["relief"][-1][1] == 1, "incomplete relief")
    require(
        set(scene["meshes"]) == {v["mesh"] for v in scene["instances"].values()},
        "unplaced mesh",
    )
    for a, b, why in scene["joints"]:
        require(
            a != b
            and a in scene["instances"]
            and b in scene["instances"]
            and why in ("seat", "socket", "rebate", "lens", "mount"),
            f"bad joint {a}/{b}/{why}",
        )
    return scene


def mesh_check(name, m):
    edges = Counter()
    vertices = set()
    degenerate = 0
    volume = 0.0
    points = m["v"]
    fans = defaultdict(list)
    for f in m["f"]:
        if len(f) < 3 or len(set(f)) != len(f):
            degenerate += 1
            continue
        vertices.update(f)
        for i, v in enumerate(f):
            other = f[(i + 1) % len(f)]
            edges[v, other] += 1
            fans[v].append((f[i - 1], other))
        u, v, w = points[f[0]]
        nx = ny = nz = 0.0
        for i in range(1, len(f) - 1):
            a, b, c = points[f[i]]
            x, y, z = points[f[i + 1]]
            a -= u
            b -= v
            c -= w
            x -= u
            y -= v
            z -= w
            nx += b * z - c * y
            ny += c * x - a * z
            nz += a * y - b * x
        if nx * nx + ny * ny + nz * nz < 1e-20:
            degenerate += 1
        volume += (u * nx + v * ny + w * nz) / 6
    bad_edges = sum(1 for a, b in edges if edges[a, b] != 1 or edges[b, a] != 1)
    bad_fans = 0
    for star in fans.values():
        nxt = dict(star)
        start = star[0][0]
        key = start
        for _ in star:
            key = nxt.pop(key, None)
            if key is None:
                break
        if nxt or key != start:
            bad_fans += 1
    return {
        "mesh": name,
        "vertices": len(points),
        "triangles": sum(len(f) - 2 for f in m["f"]),
        "non_manifold_edges": bad_edges,
        "broken_vertex_fans": bad_fans,
        "degenerate": degenerate,
        "loose": len(points) - len(vertices),
        "volume_m3": volume,
    }


def tolerance(q):
    return 1e-10 if q["unit"] == "rad" else TOL


def check(scene, reuse=None):
    # An editor revision can reuse topology readings from its unchanged meshes.
    reuse = {} if reuse is None else reuse
    results = {
        name: reuse[name] if name in reuse else mesh_check(name, m)
        for name, m in scene["meshes"].items()
    }
    broken = [
        v
        for v in results.values()
        if v["non_manifold_edges"]
        or v["broken_vertex_fans"]
        or v["degenerate"]
        or v["loose"]
        or not v["volume_m3"] > 0
    ]
    issues = [
        q for q in scene["checks"] if abs(q["observed"] - q["target"]) > tolerance(q)
    ]
    return {
        "meshes": len(results),
        "instances": len(scene["instances"]),
        "triangles_unique": sum(v["triangles"] for v in results.values()),
        "triangles": sum(
            results[obj["mesh"]]["triangles"] for obj in scene["instances"].values()
        ),
        "topology_errors": broken,
        "out_of_tolerance": issues,
        "measurement_count": len(scene["checks"]),
        "topology": list(results.values()),
    }


def solve(scene, design):
    # Signed residuals are measured against generated vertices, never against a preset.
    corrections = []
    if "station" in design:
        fit = design["station"]["adjust"]
        for q in scene["checks"]:
            error = q["observed"] - q["target"]
            if abs(error) <= tolerance(q):
                continue
            kind = q["kind"]
            if kind in ("mount_x", "mount_y", "mount_z"):
                for mount in design["station"].get("mounts", []):
                    if mount[0] == q["part"]:
                        axis = "xyz".index(kind[-1]) + 1
                        mount[axis] = round(mount[axis] - error, 10)
                        corrections.append(
                            {"part": q["part"], "field": kind, "delta": -error}
                        )
                continue
            if kind in ("armor_overlap", "armor_gap"):
                field, amount = "edge", error
            elif kind == "post_phase":
                field, amount = "angle", -math.degrees(error)
            elif kind == "post_seat":
                field, amount = "lift", -error
            elif kind == "tube_trim":
                field, amount = "trim", -error
            else:
                continue
            fit[field] = round(fit[field] + amount, 10)
            corrections.append({"part": q["part"], "field": field, "delta": amount})
    for anchor in design.get("anchors", []):
        fixed, moving, offset = anchor
        require(len(offset) == 3 and fixed[0] != moving[0], "bad anchor")
        for name, index in (fixed, moving):
            require(
                type(index) is int
                and name in scene["instances"]
                and 0
                <= index
                < len(scene["meshes"][scene["instances"][name]["mesh"]]["v"]),
                "invalid anchor",
            )
        a = point(scene, fixed)
        b = point(scene, moving)
        diff = [p + number(d) - q for p, d, q in zip(a, offset, b)]
        mesh = moving[0]
        scene["checks"].append(
            {
                "part": mesh,
                "kind": "anchor_gap",
                "observed": math.hypot(*diff),
                "target": 0,
                "unit": "m",
            }
        )
        if math.hypot(*diff) > TOL:
            target = next(
                (op for op in design["layout"] if op[:2] == ["place", mesh]), None
            )
            require(target is not None, "anchor needs movable place")
            for i, d in enumerate(diff):
                target[3 + i] += d
            corrections.append({"part": mesh, "field": "position", "delta": diff})
    return corrections


def generate(source, kernel, repair=True):
    if "edits" in source:
        from .links import Session

        session = Session.start(source, kernel)
        return session.scene, session.design, session.report
    current = deepcopy(source)
    passes = []
    for _ in range(6):
        run = run_native(
            kernel,
            check=False,
            input=commands(current),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        require(run.returncode == 0, run.stderr[-1800:] or "kernel failed")
        scene = read_mesh(run.stdout, current["materials"])
        for part, *shift in current.get("station", {}).get("mounts", []):
            o = scene["instances"][part]
            o["position"] = [v + e for v, e in zip(o["position"], shift)]
        metrics = (
            measure_station(scene, current["station"]) if "station" in current else {}
        )
        proposal = deepcopy(current)
        changes = solve(scene, proposal)
        report = check(scene)
        report["assembly"] = metrics
        if (
            not report["out_of_tolerance"]
            or report["topology_errors"]
            or not changes
            or not repair
        ):
            break
        passes.append({"errors": report["out_of_tolerance"], "corrections": changes})
        current = proposal
    else:
        raise ValueError("constraint solver did not converge")
    report["repairs"] = passes
    report["valid"] = not report["topology_errors"] and not report["out_of_tolerance"]
    inspect_solids(scene, current, report, kernel)
    if current.get("hulls"):
        report["hulls"] = {
            h["name"]: measure_hull(scene["meshes"][h["name"]], h)
            for h in current["hulls"]
        }
    return scene, current, report


def audit_scene(edited, reference, design, repair):
    require("station" in design, "pipe inspection requires a station")
    scene, issues, corrections = reconcile(edited, reference, TOL, repair)
    # Separate measurements from the clean kernel's diagnostic stream.
    measured = {**scene, "checks": []}
    metrics = measure_station(measured, design["station"])
    if scene["meshes"] != reference["meshes"] or not repair:
        scene["checks"] = measured["checks"]
        if not repair:
            scene["checks"].extend(issues)
    report = check(scene)
    report["assembly"] = metrics
    report["repairs"] = (
        [{"errors": issues, "corrections": corrections}] if corrections else []
    )
    report["valid"] = not report["topology_errors"] and not report["out_of_tolerance"]
    inspect_solids(scene, design, report)
    return scene, report


def override_number(design, item):
    """Apply one dimension override, keeping protected hull sections unchanged."""
    key, raw = item.split("=", 1)
    if key in ("station.tube_segments", "station.detail") and "station" in design:
        design["station"].setdefault(
            key.split(".")[1], 8 if key.endswith("segments") else 0
        )
    parts = key.split(".")
    ptr = design
    for step, part in enumerate(parts[:-1]):
        ptr = ptr[int(part) if isinstance(ptr, list) else part]
        if step == 3 and parts[0] == "hulls" and parts[2] == "sections":
            require(not ptr.get("fixed"), "fixed section: " + ptr["id"])
            if parts[4:] == ["width"]:
                ptr.setdefault("width", 1)
    idx = int(parts[-1]) if isinstance(ptr, list) else parts[-1]
    number(ptr[idx])
    ptr[idx] = number(json.loads(raw))
