# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed polygon meshes in metres. Keep the source face for every result face."""

import math

from .fitting import query
from .modeler import encode_value, require

ERRORS = (
    "none", "settings", "count", "non_finite", "range", "index", "face",
    "non_manifold", "open", "self_intersection", "attribute", "numeric",
    "classify", "contact", "degenerate", "flipped", "topology", "duplicate",
    "intersection", "volume",
)
RELATIONS = ("disjoint", "touching", "overlapping", "a_in_b", "b_in_a", "equal")


def _coords(p, n):
    require(len(p) == n, "invalid coordinate count")
    for x in p:
        require(type(x) in (int, float) and abs(x) <= 1e7, "invalid coordinate")
        yield encode_value(float(x))


def _operand(m):
    vertices, faces = m["v"], m["f"]
    materials, uv = m.get("materials", []), m.get("uv", [])
    parts = ["operand", *(str(len(x)) for x in (vertices, faces, materials, uv))]
    for p in vertices:
        parts.extend(_coords(p, 3))
    for face in faces:
        require(all(type(i) is int and 0 <= i < len(vertices) for i in face), "bad index")
        parts.extend(map(str, (len(face), *face)))
    require(all(type(i) is int and 0 <= i < 2**31 for i in materials), "bad material")
    parts.extend(map(str, materials))
    for p in uv:
        parts.extend(_coords(p, 2))
    return " ".join(parts)


def _point(row, tag, n):
    require(row[0] == tag and len(row) == n + 1, "invalid point")
    p = list(map(float, row[1:]))
    require(all(map(math.isfinite, p)), "non-finite point")
    return p


def combine(kernel, a, b, operation):
    """Leave both operands intact. A rejected operation never supplies a mesh."""
    require(operation in ("union", "difference", "intersection"), "invalid operation")
    rows = query(kernel, [_operand(a), _operand(b), "boolean " + operation])
    require(rows, "missing boolean result")
    header = rows[0]
    if header[0] == "rejected":
        require(len(rows) == 1 and len(header) == 5, "invalid rejection")
        error, operand, face, vertex = map(int, header[1:])
        require(0 < error < len(ERRORS), "unknown error")
        result = dict(status="rejected", error=ERRORS[error])
        for key, value in (("operand", operand), ("face", face), ("vertex", vertex)):
            if value != 1_000_000_000_000:
                result[key] = value
        return result
    require(header[0] == "result" and len(header) == 11, "unexpected boolean result")
    relation, components, openings = map(int, header[1:4])
    volume = float(header[4])
    points, edges, nv, nf, nm, nuv = map(int, header[5:])
    require(
        0 <= relation < len(RELATIONS) and math.isfinite(volume)
        and openings == 0 and min(nv, nf, nuv, components) >= 0
        and len(rows) == 1 + nv + nf + nuv and nm in (0, nf),
        "invalid closed mesh report",
    )
    vertices = [_point(row, "v", 3) for row in rows[1:1 + nv]]
    faces, materials, sources = [], [], []
    for row in rows[1 + nv:1 + nv + nf]:
        require(row[0] == "f" and len(row) >= 6 + bool(nm), "invalid result face")
        side, index = map(int, row[1:3])
        require(side in (0, 1) and 0 <= index < len((a, b)[side]["f"]), "invalid face source")
        sources.append([side, index])
        if nm:
            materials.append(int(row[3]))
        face = list(map(int, row[3 + bool(nm):]))
        require(all(0 <= i < nv for i in face), "invalid result index")
        faces.append(face)
    uv = [_point(row, "uv", 2) for row in rows[1 + nv + nf:]]
    require(nuv in (0, sum(map(len, faces))), "incomplete UV layer")
    return dict(
        status="ok", relation=RELATIONS[relation], components=components,
        openings=openings, volume_m3=volume, point_contacts=points,
        edge_contacts=edges, source_faces=sources,
        mesh=dict(v=vertices, f=faces, materials=materials, uv=uv),
    )
