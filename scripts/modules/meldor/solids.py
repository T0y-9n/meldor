# SPDX-License-Identifier: GPL-3.0-or-later
"""Constructive designs and independent checks of their finished meshes."""

import math

from .profiles import check_shape
from .surface_ops import surface_rows


def require(test, message):
    if not test:
        raise ValueError(message)


def vector(x, number):
    require(isinstance(x, list) and len(x) == 3, "expected three coordinates")
    return [number(v) for v in x]


def validate_intent(intent, token, number):
    require(
        isinstance(intent, dict)
        and not (intent.keys() - {"components", "ports", "routes", "wall"}),
        "invalid solid intent",
    )
    count = intent.get("components", 1)
    require(type(count) is int and 1 <= count <= 128, "invalid component count")
    ids = set()
    if "wall" in intent:
        wall = intent["wall"]
        need_mouth = not intent.get("ports")
        fields = {"minimum_m", "mouth"} if need_mouth else {"minimum_m"}
        require(
            isinstance(wall, dict)
            and set(wall) == fields
            and number(wall["minimum_m"]) > 0,
            "wall needs a minimum and either ports or one open mouth",
        )
        if need_mouth:
            mouth = wall["mouth"]
            require(
                isinstance(mouth, dict)
                and set(mouth) in ({"at", "normal"}, {"at", "normal", "probe"}),
                "invalid wall mouth",
            )
            vector(mouth["at"], number)
            if "probe" in mouth:
                probe = mouth["probe"]
                require(
                    isinstance(probe, dict)
                    and set(probe) == {"end", "radius"}
                    and number(probe["radius"]) > 0,
                    "invalid insertion probe",
                )
                vector(probe["end"], number)
            require(
                abs(math.hypot(*vector(mouth["normal"], number)) - 1) <= 1e-8,
                "unit mouth normal required",
            )
    for p in intent.get("ports", []):
        require(set(p) == {"id", "at", "normal", "radius", "min_wall"}, "port fields")
        key = p["id"]
        require(token.fullmatch(key) and key not in ids, "duplicate or invalid port")
        ids.add(key)
        vector(p["at"], number)
        require(
            abs(math.hypot(*vector(p["normal"], number)) - 1) <= 1e-8,
            "unit normal required",
        )
        require(
            number(p["radius"]) > 0 and number(p["min_wall"]) > 0,
            "positive radius and rim thickness required",
        )
    pairs = set()
    for r in intent.get("routes", []):
        require(set(r) == {"from", "to", "via", "radius"}, "route fields")
        pair = frozenset((r["from"], r["to"]))
        require(
            len(pair) == 2 and pair <= ids and pair not in pairs, "invalid port pair"
        )
        pairs.add(pair)
        require(number(r["radius"]) > 0 and len(r["via"]) <= 64, "invalid passage")
        for p in r["via"]:
            vector(p, number)


def modifier_rows(stack, number):
    """Encode operations in prototype space, using degrees in the design."""

    def point(value):
        p = vector(value, number)
        require(max(map(abs, p)) <= 1e6, "modifier point out of range")
        return p

    require(isinstance(stack, list) and len(stack) <= 32, "modifier list")
    for row in stack:
        require(isinstance(row, list) and row, "empty modifier")
        op = row[0]
        if op == "cast":
            require(len(row) == 4, "sphere projection arguments")
            center = point(row[1])
            radius, factor = map(number, row[2:])
            require(0 < radius <= 1e6 and 0 <= factor <= 1, "sphere radius or factor")
            yield ["modify", op, *center, radius, factor]
            continue
        if op == "lattice":
            require(len(row) == 4, "lattice arguments")
            lower, upper = map(point, row[1:3])
            require(all(b - a >= 1e-6 for a, b in zip(lower, upper)), "lattice extent")
            require(isinstance(row[3], list) and len(row[3]) == 8, "lattice corners")
            corners = [v for p in row[3] for v in point(p)]
            yield ["modify", op, *lower, *upper, *corners]
            continue
        require(op in ("twist", "taper", "bend", "swell", "smooth"), "unknown modifier")
        size = 6 if op in ("swell", "smooth") else 5
        require(len(row) == size and row[1] in ("X", "Y", "Z"), "modifier axis or size")
        start, end, amount = map(number, row[2:5])
        require(
            max(abs(start), abs(end)) <= 1e6 and end - start >= 1e-6,
            "modifier interval",
        )
        if op == "taper":
            require(0.01 <= amount <= 100, "end scale must be in [0.01, 100]")
        elif op == "swell":
            require(
                abs(amount) <= 0.5 and type(row[5]) is int and 1 <= row[5] <= 8,
                "swell amplitude or period count",
            )
        elif op == "smooth":
            require(
                0 <= amount <= 1 and type(row[5]) is int and 1 <= row[5] <= 16,
                "smoothing weight or iterations",
            )
        else:
            limit = 720 if op == "twist" else 180
            require(abs(amount) <= limit, "angle out of range")
            amount = math.radians(amount)
        yield ["modify", op, "XYZ".index(row[1]), start, end, amount, *row[5:]]


def solid_rows(design, token, number):
    used = {m[0] for m in design.get("meshes", [])}
    for solid in design.get("solids", []):
        require(
            set(solid)
            <= {
                "name",
                "material",
                "steps",
                "intent",
                "subdivisions",
                "modifiers",
                "surface",
            },
            "unknown solid property",
        )
        name, mat, steps = solid["name"], solid["material"], solid["steps"]
        require(
            token.fullmatch(name) and name not in used and mat in design["materials"],
            "solid name or material",
        )
        used.add(name)
        require(1 <= len(steps) <= 128, "solid step count")
        validate_intent(solid.get("intent", {}), token, number)
        rounds = solid.get("subdivisions", 0)
        require(type(rounds) is int and 0 <= rounds <= 3, "subdivision count")
        require(all(isinstance(s, list) and len(s) >= 9 for s in steps), "solid step")
        pieces = all(s[0] == "island" for s in steps[1:])
        require(pieces or not rounds, "subdivide closed cages before any boolean steps")
        if len(steps) > 1 and pieces:
            require(
                len(steps) == solid.get("intent", {}).get("components", 1),
                "declare all independent islands",
            )
        limit = 0
        surface = list(
            surface_rows(solid.get("surface", []), number, solid.get("intent"))
        )
        yield ["solid", name, mat]
        keys = set()
        for i, step in enumerate(steps):
            op, key, kind, *params = step
            require(
                op
                in (
                    ("base",)
                    if not i
                    else ("island",)
                    if pieces
                    else ("union", "difference", "intersection")
                ),
                "solid operation order",
            )
            require(
                token.fullmatch(key) and key not in keys,
                "duplicate or invalid step name",
            )
            keys.add(key)
            values = [number(v) for v in params]
            args = values[6:]
            limit += check_shape(kind, args, boolean=not pieces) * 4**rounds
            require(limit <= 131072, "section budget exceeded")
            values[3:6] = [v % 360 for v in values[3:6]]
            if kind == "arc":
                span = args[3] - args[2]
                args[2] = math.remainder(args[2], 360)
                args[3] = args[2] + span
            if pieces and surface:
                yield ["cage", rounds, key, *values[:6], kind, *args]
            elif pieces and (
                rounds or len(steps) > 1 or kind not in ("box", "cylinder")
            ):
                yield ["piece", rounds, key, *values[:6], kind, *args]
            else:
                yield ["step", op, key, *values[:6], kind, *args]
        if surface:
            yield from surface
            yield ["triangulate"]
        yield from modifier_rows(solid.get("modifiers", []), number)
        yield ["finish"]


def geometry(mesh):
    """Count independent surface components and total genus from actual incidence."""
    vertices = mesh["v"]
    edges = set()
    neighbours = [set() for _ in vertices]
    for face in mesh["f"]:
        for i, a in enumerate(face):
            b = face[i - 1]
            edges.add((min(a, b), max(a, b)))
            neighbours[a].add(b)
            neighbours[b].add(a)
    left = set(range(len(vertices)))
    components = 0
    while left:
        components += 1
        stack = [left.pop()]
        while stack:
            new = neighbours[stack.pop()] & left
            left.difference_update(new)
            stack.extend(new)
    chi = len(vertices) - len(edges) + len(mesh["f"])
    return {
        "components": components,
        "genus": components - chi / 2,
        "low": list(map(min, zip(*vertices))),
        "high": list(map(max, zip(*vertices))),
    }


def inspect_solids(scene, design, report, kernel=None):
    if design.get("separate"):
        # Separate objects may share a prototype, but neither may disappear,
        # become a joint, or be replaced with its neighbor during a repair.
        seen = {frozenset((a, b)) for a, b, _ in scene["joints"]}
        for pair in design["separate"]:
            require(isinstance(pair, list) and len(pair) == 2, "separate pair")
            names = frozenset(pair)
            require(
                len(names) == 2
                and names <= scene["instances"].keys()
                and names not in seen,
                "missing, duplicate or joined separate pair",
            )
            seen.add(names)
        report["separate"] = [list(pair) for pair in design["separate"]]
    if not design.get("solids"):
        return
    topology = {item["mesh"]: item for item in report["topology"]}
    report["solids"] = {}
    for item in design["solids"]:
        name = item["name"]
        mesh = scene["meshes"][name]
        data = geometry(mesh)
        operations = item.get("surface", [])
        history = mesh.get("surface", [])
        require(
            len(history) == len(operations), f"missing surface operations for {name}"
        )
        for step, row in zip(operations, history):
            require(row["op"] == step["op"], f"surface order changed for {name}")
            if row["op"] == "decimate":
                require(row["mode"] == step["mode"], "wrong reduction mode")
            else:
                require(
                    row["affect"] == step.get("affect", "edges"),
                    "wrong bevel selection",
                )
        if history:
            require(
                history[-1]["triangles_after"] == len(mesh["f"]),
                "surface triangle count",
            )
            data["surface"] = history
        data["volume_m3"] = topology[name]["volume_m3"]
        intended = item.get("intent", {})
        data["valid"] = data["components"] == intended.get("components", 1)
        if "crossing" in mesh:
            data["crossing_faces"] = mesh["crossing"]
            data["valid"] = False
        if intended.get("ports") or "wall" in intended:
            from .passages import inspect_passages

            data.update(inspect_passages(mesh, intended, kernel))
            if "wall" in intended:
                data["valid"] &= data["wall"]["valid"]
            data["valid"] &= all(p["valid"] for p in data["ports"])
            data["valid"] &= all(r["open"] for r in data["routes"])
        report["solids"][name] = data
        report["valid"] &= data["valid"]
