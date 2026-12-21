# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve design names to the measured surface of the current generation.

面を分割し直しても、宇宙ステーションの部品名から同じ接続口を探せます。
"""

import math
import re
from statistics import fmean

from .passages import port_rims

PIPE = re.compile(r"(L[1-9][0-9]*)_(Supply|Return)\.([0-9]+)")


def world(scene, name, local):
    obj = scene["instances"][name]
    x, y, z = local
    a = obj["angle"]
    y *= obj["mirror"]
    return [
        t + p
        for t, p in zip(
            obj["position"],
            (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a), z),
        )
    ]


def local_shift(obj, vector):
    x, y, z = vector
    c, s = math.cos(obj["angle"]), math.sin(obj["angle"])
    return (x * c + y * s, (y * c - x * s) * obj["mirror"], z)


def mean(points):
    return [fmean(a) for a in zip(*points)]


def cap_center(scene, part, indices):
    vertices = scene["meshes"][scene["instances"][part]["mesh"]]["v"]
    return world(scene, part, mean(vertices[i] for i in indices))


def tube_caps(mesh):
    """The swept sides are smooth. The two planar caps point in opposite
    directions along the station's local positive azimuth. Their face order,
    corner order and number of vertices are irrelevant to the address.
    """
    caps = {}
    if len(mesh["smooth"]) != len(mesh["f"]):
        raise ValueError("missing tube face metadata")
    for face, smooth in zip(mesh["f"], mesh["smooth"]):
        if smooth:
            continue
        points = [mesh["v"][i] for i in face]
        if len(face) < 3 or len(set(face)) != len(face):
            raise ValueError("invalid tube cap")
        cx, cy, cz = mean(points)
        # Dot the oriented area vector with the tangent (-cy, cx, 0).
        area = 0.0
        for j, (x, y, z) in enumerate(points):
            u, v, w = points[j - 1]
            nx = (v - cy) * (z - cz) - (w - cz) * (y - cy)
            ny = (w - cz) * (x - cx) - (u - cx) * (z - cz)
            area += cx * ny - cy * nx
        end = "out" if area > 0 else "in"
        if abs(area) <= 1e-12 or end in caps:
            raise ValueError("ambiguous tube cap")
        caps[end] = sorted(face)
    if (
        set(caps) != {"in", "out"}
        or len(caps["in"]) != len(caps["out"])
        or set(caps["in"]) & set(caps["out"])
    ):
        raise ValueError("missing or inconsistent tube caps")
    return caps


def tube_sockets(scene, part):
    """Choose both named seats from the declared joints, never by proximity."""
    m = PIPE.fullmatch(part)
    if not m:
        raise ValueError("not a station tube: " + part)
    level, _, piece = m.groups()
    inlet = f"{level}_Post.{piece}"
    peers = [
        b if a == part else a
        for a, b, kind in scene["joints"]
        if kind == "socket" and part in (a, b)
    ]
    if (
        len(peers) != 2
        or len(set(peers)) != 2
        or inlet not in peers
        or any(p not in scene["instances"] for p in peers)
    ):
        raise ValueError("missing design socket for " + part)
    outlet = next(p for p in peers if p != inlet)
    prefix = part.rsplit(".", 1)[0] + "."
    lane = {name for name in scene["instances"] if name.startswith(prefix)}
    posts = {name for name in scene["instances"] if name.startswith(level + "_Post.")}
    if (
        lane != {prefix + str(i) for i in range(len(lane))}
        or posts != {f"{level}_Post.{i}" for i in range(len(lane))}
        or len(lane) < 2
    ):
        raise ValueError("incomplete socket ring for " + part)
    if outlet != f"{level}_Post.{(int(piece) + 1) % len(lane)}":
        raise ValueError("unexpected design socket for " + part)
    return {"in": inlet, "out": outlet}


def tube_features(scene, name):
    obj = scene["instances"][name]
    caps = tube_caps(scene["meshes"][obj["mesh"]])
    sockets = tube_sockets(scene, name)
    return {
        end: {
            "part": name,
            "id": name + "/port/" + end,
            "position_m": cap_center(scene, name, caps[end]),
            "socket": sockets[end],
            "indices": caps[end],
        }
        for end in ("in", "out")
    }


def locate(index, key):
    if key not in index:
        raise ValueError("missing feature: " + key)
    return index[key]


def support_datum(scene, part, *, upper=False):
    """Centroid of a planar end of the support, independent of face indices."""
    mesh = scene["meshes"][scene["instances"][part]["mesh"]]
    z = (max if upper else min)(p[2] for p in mesh["v"])
    bottom = [p for p in mesh["v"] if abs(p[2] - z) < 1e-8]
    if len(bottom) < 3:
        raise ValueError("missing support foot: " + part)
    return world(scene, part, mean(bottom))


def catalog(scene, design):
    """Addresses are semantic. The vertex indices used in a single run stay private."""
    book = {}
    solids = {s["name"]: s for s in design.get("solids", [])}
    for tag, solid in solids.items():
        for op, key, kind, *_ in solid["steps"]:
            book[f"{tag}/step/{key}"] = {
                "prototype": tag,
                "step": key,
                "operation": op,
                "tool": kind,
            }
    for name, item in scene["instances"].items():
        tag = item["mesh"]
        book[name] = {"part": name, "prototype": tag}
        mesh = scene["meshes"][tag]
        for section, ring in mesh.get("rings", {}).items():
            first = ring["start"]
            points = mesh["v"][first : first + ring["count"]]
            ys = [p[1] for p in points]
            book[f"{name}/section/{section}"] = {
                "part": name,
                "section": section,
                "position_m": world(scene, name, [points[0][0], 0, 0]),
                "width_m": max(ys) - min(ys),
            }
        if tag in solids:
            for port in solids[tag].get("intent", {}).get("ports", []):
                mesh = scene["meshes"][tag]
                measurement, _, _ = port_rims(mesh["v"], mesh["f"], port)
                if not measurement["valid"]:
                    continue
                key = port["id"]
                book[f"{name}/port/{key}"] = {
                    "part": name,
                    "port": key,
                    "position_m": world(scene, name, port["at"]),
                    "radius_m": port["radius"],
                    "min_wall_m": port["min_wall"],
                }
        if "station" not in design:
            continue
        if PIPE.fullmatch(name):
            for port in tube_features(scene, name).values():
                book[port["id"]] = {k: v for k, v in port.items() if k != "indices"}
        elif re.fullmatch(r"L[1-9][0-9]*_Post\.[0-9]+", name):
            book[name + "/seat/bottom"] = {
                "part": name,
                "position_m": support_datum(scene, name),
            }
        elif re.fullmatch(r"L[1-9][0-9]*_Armor\.[0-2]", name):
            book[name + "/envelope/outer"] = {
                "part": name,
                "position_m": item["position"],
            }
    return dict(sorted(book.items()))
