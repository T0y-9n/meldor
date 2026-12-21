# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the actual triangle boundary retained by the interchange formats."""

from collections import Counter
from math import fsum, hypot, isclose
from struct import Struct

from .modeler import mesh_check, number, require
from .passages import inspect_passages
from .solids import geometry


def world_points(objects):
    # Apply the stored binary32 transform in double precision. Multiplying
    # in binary32 first could round a narrow gap away at large world offsets.
    result = {}
    for name, obj in objects.items():
        basis = [tuple(row) for row in obj.matrix_world][:3]
        result[name] = [
            tuple(fsum([row[3], *(x * y for x, y in zip(row, v.co))]) for row in basis)
            for v in obj.data.vertices
        ]
    return result


def outward_step(position, axis, deficit_mm, permitted):
    """Find a representable translation along one world component, within 2 µm."""
    require(permitted is True, "no permission to round the part outward")
    size = hypot(*axis)
    require(size > 0 and 0 < deficit_mm <= 0.002, "rounding limit exceeded")
    f32, bits = Struct("<f"), Struct("<I")
    options = []
    for i, (value, n) in enumerate(zip(position, axis)):
        n /= size
        if abs(n) < 1e-12:
            continue
        old = f32.unpack(f32.pack(value))[0]
        desired = old + (deficit_mm + 1e-9) * 0.001 / n
        new = f32.unpack(f32.pack(desired))[0]
        if (new - desired) * n < 0:
            # Round toward the safe side. The bit order reverses below zero.
            if new == 0:
                raw = 1 if n > 0 else 0x80000001
            else:
                raw = bits.unpack(f32.pack(new))[0] + (1 if n * new > 0 else -1)
            new = f32.unpack(bits.pack(raw))[0]
        delta = new - old
        if abs(delta) <= 2e-6 and delta * n * 1000 >= deficit_mm:
            # For the same travel, leave as little clearance as possible.
            options.append((abs(delta), delta * n, i, delta))
    require(options, "no safe rounding within 2 micrometres")
    _, _, index, delta = min(options)
    move = [0.0] * 3
    move[index] = delta
    return move


def joint_gaps(probes, points, *, preview=False):
    """Independent readback in mm. Project the actual vertices onto each joint axis."""
    require(isinstance(probes, list) and probes, "empty probes")
    results = {}
    for request in probes:
        require(
            isinstance(request, dict)
            and request.keys() - {"round_outward"}
            == {"id", "datum", "part", "axis", "gap_mm"}
            and type(request.get("round_outward", False)) is bool,
            "unexpected probe",
        )
        name = request["id"]
        a, b = request["datum"], request["part"]
        require(
            all(isinstance(k, str) and k for k in (name, a, b)) and name not in results,
            "invalid probe name",
        )
        require(
            a != b and a in points and b in points and points[a] and points[b],
            "invalid probe members",
        )
        normal = request["axis"]
        require(isinstance(normal, list) and len(normal) == 3, "invalid probe normal")
        size = hypot(*(number(x) for x in normal))
        require(size > 1e-12, "empty normal")
        axis = [n / size for n in normal]

        def project(p):
            return fsum(x * n for x, n in zip(p, axis))

        observed = (min(map(project, points[b])) - max(map(project, points[a]))) * 1000
        target = number(request["gap_mm"])
        require(target >= 0, "negative requested gap")
        if not preview:
            require(observed >= -1e-9, f"{name}: penetration of {-observed} mm")
        error = abs(observed - target)
        require(error <= 0.002, f"{name}: gap changed by {error} mm")
        results[name] = dict(
            expected_mm=target, observed_mm=round(observed, 9), error_mm=round(error, 9)
        )
    return results


def recover_mesh(vertices, triangles):
    # GLB splits corners at UV and normal seams. A spatial tolerance could
    # bridge a genuine gap. Only equal positions in a single part are joined.
    indices = {}
    remap = [indices.setdefault(tuple(v), len(indices)) for v in vertices]
    return {"v": list(indices), "f": [[remap[i] for i in f] for f in triangles]}


def oriented_faces(mesh):
    # Both file formats store positions as binary32. Compare coordinates
    # in that precision, admitting only cyclic changes of each triangle.
    xyz = Struct("<3f")
    pts = [xyz.unpack(xyz.pack(*v)) for v in mesh["v"]]
    return Counter(
        min((a, b, c), (b, c, a), (c, a, b))
        for a, b, c in ([pts[i] for i in f] for f in mesh["f"])
    )


def check_solid(mesh, source, spec, expected):
    name = spec["name"]
    check = mesh_check(name, mesh)
    for key in ("non_manifold_edges", "broken_vertex_fans", "loose", "degenerate"):
        require(check[key] == 0, f"{name}: {key}")
    require(check["volume_m3"] > 0, f"{name}: inverted volume")
    intent = spec.get("intent", {})
    if intent.get("ports") or "wall" in intent:
        check.update(inspect_passages(mesh, intent))
        if "wall" in intent:
            actual = check["wall"]
            require(
                actual["valid"]
                and abs(actual["measured_m"] - expected["wall"]["measured_m"]) <= 1e-6,
                f"{name}: wall thickness",
            )
        require(all(p["valid"] for p in check["ports"]), f"{name}: port")
        require(all(r["open"] for r in check["routes"]), f"{name}: passage")
    check.update(geometry(mesh))
    for key in ("components", "genus"):
        require(check[key] == expected[key], f"{name}: {key}")
    for key in ("low", "high"):
        require(
            all(abs(a - b) <= 1e-5 for a, b in zip(check[key], expected[key])),
            f"{name}: {key}",
        )
    require(
        isclose(check["volume_m3"], expected["volume_m3"], rel_tol=1e-5),
        f"{name}: volume",
    )
    require(oriented_faces(mesh) == oriented_faces(source), f"{name}: changed surface")
    return check
