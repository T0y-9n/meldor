# SPDX-License-Identifier: GPL-3.0-or-later
"""Check distance-level geometry, shared-frame coverage and saved evidence."""

from collections import Counter
from math import atan2, hypot, isfinite, sqrt
import re

from .lod import LEVELS

_WIDTH, _HEIGHT = 1920, 1080
_VIEWS = {
    "front": ((1, 0, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, 0, 1)),
    "left": ((0, -1, 0), (0, 0, 1)),
    "right": ((0, 1, 0), (0, 0, 1)),
    "top": ((1, 0, 0), (0, 1, 0)),
    "bottom": ((1, 0, 0), (0, -1, 0)),
}
_PLATE = re.compile(r"L[0-9]+_Armor")
_WINDOW = re.compile(r"(L[0-9]+_Armor)_(well|lens)([0-9]+)")
_PORTS = ("Dock", "DockLight")


class _Components:
    def __init__(self, count=0):
        self.parent = list(range(count))
        self.size = [1] * count

    def add(self):
        i = len(self.parent)
        self.parent.append(i)
        self.size.append(1)
        return i

    def root(self, i):
        while i != self.parent[i]:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, a, b):
        a, b = self.root(a), self.root(b)
        if a != b:
            if self.size[a] < self.size[b]:
                a, b = b, a
            self.parent[b] = a
            self.size[a] += self.size[b]


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _tier(detail):
    _require(type(detail) is int and detail in (1, 2), "Expected detail level 1 or 2")
    return LEVELS[detail]


def _edges(face):
    return zip(face, (*face[1:], face[0]))


def _closed_genera(mesh):
    # The generation report checks the face loops and vertex fans. Here the
    # Euler characteristic measures the number of independent through holes.
    connected = _Components(len(mesh["v"]))
    directed = Counter(edge for face in mesh["f"] for edge in _edges(face))
    undirected = [edge for edge in directed if edge[0] < edge[1]]
    _require(len(undirected) * 2 == len(directed) and all(
        directed[a, b] == directed[b, a] == 1 for a, b in undirected
    ), "An opening surface has a boundary or overlapping faces")
    for a, b in undirected:
        connected.join(a, b)
    v = Counter(connected.root(i) for i in range(len(mesh["v"])))
    e = Counter(connected.root(a) for a, _ in undirected)
    f = Counter(connected.root(face[0]) for face in mesh["f"])
    values = [2 - (v[k] - e[k] + f[k]) for k in v]
    _require(v and v.keys() == f.keys() and all(n >= 0 and n % 2 == 0 for n in values),
             "Unsupported opening surface topology")
    return tuple(sorted(n // 2 for n in values))


def _window_corners(mesh):
    # The boundary of the smooth skin follows the aperture while its sample
    # count may vary. Compare changes of direction in angle/height coordinates.
    edge_counts = Counter(
        edge for face, smooth in zip(mesh["f"], mesh["smooth"], strict=True) if smooth
        for edge in _edges(face)
    )
    _require(all(n == 1 for n in edge_counts.values()), "Overlapping window skin")
    edges = [(a, b) for a, b in edge_counts if (b, a) not in edge_counts]
    previous = {b: a for a, b in edges}
    following = dict(edges)
    _require(edges and len(edges) == len(previous) == len(following)
             and previous.keys() == following.keys(), "A window outline is open or branches")
    points = {}
    for i in following:
        x, y, z = mesh["v"][i]
        points[i] = (round(atan2(y, x), 10), round(z, 7))

    def direction(a, b):
        delta = tuple((q > p) - (q < p) for p, q in zip(points[a], points[b]))
        _require(sum(map(abs, delta)) == 1, "A window outline has a skewed edge")
        return delta

    result = Counter()
    for i in following:
        before = direction(previous[i], i)
        after = direction(i, following[i])
        if before != after:
            result[points[i], before, after] += 1
    return result


def _bounds(points):
    low = [float("inf")] * 3
    high = [-float("inf")] * 3
    for p in points:
        _require(len(p) == 3 and all(isfinite(x) for x in p), "Invalid mesh coordinates")
        for i, x in enumerate(p):
            low[i] = min(x, low[i])
            high[i] = max(x, high[i])
    _require(all(isfinite(x) for x in low), "Missing geometry")
    return tuple(zip(low, high))


def _match_bounds(a, b, tolerance):
    return all(abs(x - y) <= tolerance for p, q in zip(_bounds(a["v"]), _bounds(b["v"]))
               for x, y in zip(p, q))


def _bore_radius(mesh):
    minimum = float("inf")
    for face in mesh["f"]:
        for i, j in _edges(face):
            x, y, _ = mesh["v"][i]
            u, v, _ = mesh["v"][j]
            dx, dy = u - x, v - y
            length2 = dx * dx + dy * dy
            along = max(0, min(1, -(x * dx + y * dy) / length2)) if length2 else 0
            minimum = min(minimum, hypot(x + along * dx, y + along * dy))
    _require(isfinite(minimum) and minimum > 0, "A radial clearance closed")
    return minimum


def _openings(reference, candidate, terminals):
    a, b = reference["meshes"], candidate["meshes"]
    base = {name: mesh.get("base_mesh", name) for name, mesh in a.items()}
    _require(all(mesh.get("base_mesh", name) == base[name] for name, mesh in b.items()),
             "A prototype changed its source")
    plates = sorted(name for name, tag in base.items() if _PLATE.fullmatch(tag))
    _require(plates, "No window-bearing surfaces")
    wells, lenses = set(), set()
    for name in a:
        match = _WINDOW.fullmatch(base[name])
        if match:
            plate, role, index = match.groups()
            (wells if role == "well" else lenses).add((plate, index))
            _require(_match_bounds(a[name], b[name], 0.25), "A window moved: " + name)
    plate_types = {base[plate] for plate in plates}
    _require(wells == lenses and all(plate in plate_types for plate, _ in wells),
             "A window fixture is missing its counterpart")
    counts = Counter(plate for plate, _ in wells)
    for plate in plates:
        count = counts[base[plate]]
        _require(_closed_genera(a[plate]) == _closed_genera(b[plate]) == (count,),
                 "A through opening changed: " + plate)
        before = _window_corners(a[plate])
        _require(before == _window_corners(b[plate]) and sum(before.values()) == 2 * (8 + 4 * count),
                 "A cutout or window contour changed: " + plate)
    radii = {}
    if terminals:
        ports = [name for name, tag in base.items() if tag in _PORTS]
        _require({base[name] for name in ports} == set(_PORTS), "A radial passage is missing")
        for name in ports:
            _require(_closed_genera(a[name]) == _closed_genera(b[name]) == (1,),
                     "A radial passage changed topology: " + name)
            _require(_match_bounds(a[name], b[name], 0.25), "A radial passage moved: " + name)
            radii[name] = _bore_radius(b[name])
            _require(abs(_bore_radius(a[name]) - radii[name]) <= 1e-8,
                     "A radial clearance changed: " + name)
    return {"windows": len(wells), "radius_m": radii}


def _triangles(scene):
    per_mesh = {name: sum(len(f) - 2 for f in mesh["f"])
                for name, mesh in scene["meshes"].items()}
    instances = scene["instances"]
    _require(instances and per_mesh and all(n > 0 for n in per_mesh.values())
             and all(p["mesh"] in per_mesh for p in instances.values()), "Missing mesh or placement")
    return {
        "objects": len(instances),
        "linked_meshes": len(per_mesh),
        "triangles_unique": sum(per_mesh.values()),
        "triangles": sum(per_mesh[p["mesh"]] for p in instances.values()),
    }


def compare_geometry(reference, candidate):
    """Compare the evaluated near and candidate output, including placed costs."""
    detail = candidate["detail"]
    _, _, budget = _tier(detail)
    _require(reference["detail"] == 0, "Expected the near reference")
    _require(all(level["report"].get("valid") and not level["report"].get("repairs")
                 for level in (reference, candidate)), "Generation reported a geometry anomaly")
    a, b = reference["scene"], candidate["scene"]
    for field in ("instances", "materials", "joints"):
        _require(a[field] == b[field], "Changed " + field)
    _require(a["meshes"].keys() == b["meshes"].keys(), "Prototype set changed")
    _require(all(m["material"] == b["meshes"][tag]["material"] for tag, m in a["meshes"].items()),
             "A prototype changed material")
    base, current = _triangles(a), _triangles(b)
    for level, stats in ((reference, base), (candidate, current)):
        report = level["report"]
        _require(all(report[k] == stats[field] for k, field in (
            ("instances", "objects"), ("meshes", "linked_meshes"),
            ("triangles", "triangles"), ("triangles_unique", "triangles_unique"),
        )), "Generation and placed mesh counts disagree")
    percent = 100 * current["triangles"] / base["triangles"]
    return {
        "reference": base, "candidate": current, "percent": percent,
        "budget_percent": budget, "within_budget": current["triangles"] * 100 <= base["triangles"] * budget,
        "openings": _openings(a, b, reference["design"]["station"]["terminals"]),
    }

def _world_bounds(scene):
    from .features import world

    return _bounds(world(scene, name, p)
                   for name, obj in scene["instances"].items()
                   for p in scene["meshes"][obj["mesh"]]["v"])


def _axis_range(bounds, axis):
    i = next(i for i, val in enumerate(axis) if val)
    low, high = bounds[i]
    return (low, high) if axis[i] == 1 else (-high, -low)


def _cameras(source_bounds, candidate_bounds, pixels, *, longest=False):
    result = {}
    for name, (right, up) in _VIEWS.items():
        x0, x1 = _axis_range(source_bounds, right)
        y0, y1 = _axis_range(source_bounds, up)
        extent = max(x1 - x0, y1 - y0) if longest else y1 - y0
        _require(extent > 0 and (longest or x1 > x0), "A reference projection has no area: " + name)
        scale = pixels / extent
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        for bounds in (source_bounds, candidate_bounds):
            xlo, xhi = _axis_range(bounds, right)
            ylo, yhi = _axis_range(bounds, up)
            _require(max(cx - xlo, xhi - cx) * scale < _WIDTH / 2
                     and max(cy - ylo, yhi - cy) * scale < _HEIGHT / 2,
                     "The common projection would clip geometry: " + name)
        result[name] = (*right, *up, cx, cy, scale)
    return result


def _decode_frames(text, names, *, edge_on=False):
    lines = iter(text.splitlines())
    frames = {}
    for name in names:
        _require(next(lines, None) == f"frame {_WIDTH} {_HEIGHT}", "Missing coverage frame")
        rows = [[] for _ in range(_HEIGHT)]
        last = (-1, 0)
        for line in lines:
            if line == "frame_end":
                break
            fields = line.split()
            _require(len(fields) == 4 and fields[0] == "span", "Unexpected coverage reply")
            y, left, right = map(int, fields[1:])
            _require(0 <= y < _HEIGHT and 0 <= left < right <= _WIDTH and (y, left) >= last,
                     "Invalid coverage span")
            _require(not rows[y] or left > rows[y][-1][1], "Adjacent coverage spans were not merged")
            rows[y].append((left, right))
            last = (y, right)
        else:
            raise ValueError("Incomplete coverage frame")
        _require(edge_on or any(rows), "Coverage frame is empty: " + name)
        frames[name] = rows
    _require(next(lines, None) is None, "Unexpected additional coverage data")
    return frames


def _coverage(scene, cameras, *, edge_on=False):
    from .dispatch import query
    from .fitting import encode_geometry
    from .modeler import encode_value

    pool = scene["meshes"]
    indices = {tag: i for i, tag in enumerate(pool)}
    lines = [encode_geometry(mesh, mesh["v"]) for mesh in pool.values()]
    for obj in scene["instances"].values():
        pose = (indices[obj["mesh"]], *obj["position"], obj["angle"], obj["mirror"])
        lines.append("pose " + " ".join(map(encode_value, pose)))
    for camera in cameras.values():
        lines.append(f"silhouette {_WIDTH} {_HEIGHT} " + " ".join(map(encode_value, camera)))
    return _decode_frames(query("\n".join(lines)), cameras, edge_on=edge_on)


def _complement(rows):
    for row in rows:
        uncovered = []
        end = 0
        for left, right in row:
            if end < left:
                uncovered.append((end, left))
            end = right
        if end < _WIDTH:
            uncovered.append((end, _WIDTH))
        yield uncovered


def _count_regions(rows, diagonal):
    connected = _Components()
    border = []
    prev = []
    margin = int(diagonal)
    for y, spans in enumerate(rows):
        first = 0
        current = []
        for left, right in spans:
            run = connected.add()
            current.append((left, right, run))
            if y in (0, _HEIGHT - 1) or left == 0 or right == _WIDTH:
                border.append(run)
            while first < len(prev) and prev[first][1] + margin <= left:
                first += 1
            i = first
            while i < len(prev) and prev[i][0] < right + margin:
                connected.join(run, prev[i][2])
                i += 1
        prev = current
    roots = {connected.root(i) for i in range(len(connected.parent))}
    outside = {connected.root(i) for i in border}
    return len(roots), len(roots - outside)


def _mask_pair(a, b):
    rows = [y for y in range(_HEIGHT) if a[y] or b[y]]
    spans = [span for y in rows for row in (a[y], b[y]) for span in row]
    x0 = max(0, min(left for left, _ in spans) - 1)
    x1 = min(_WIDTH, max(right for _, right in spans) + 1)
    y0, y1 = max(0, rows[0] - 1), min(_HEIGHT, rows[-1] + 2)
    width, height = x1 - x0, y1 - y0

    def mask(frame):
        pixels = bytearray(width * height)
        for y in range(y0, y1):
            for left, right in frame[y]:
                start = (y - y0) * width + left - x0
                pixels[start:start + right - left] = b"\x01" * (right - left)
        return pixels

    return width, height, (x0, y0), mask(a), mask(b)


def compare_views(reference, candidate):
    """Compare the two results at six common orthographic views and one scale."""
    pixels, limit, _ = _tier(candidate["detail"])
    _require(reference["detail"] == 0, "Expected the near reference")
    a, b = reference["scene"], candidate["scene"]
    cameras = _cameras(_world_bounds(a), _world_bounds(b), pixels)
    return _compare_frames(_coverage(a, cameras), _coverage(b, cameras), pixels, limit)


def _single_scene(mesh):
    pose = dict(mesh="surface", position=(0, 0, 0), angle=0, mirror=1)
    return dict(meshes={"surface": mesh}, instances={"surface": pose})


def _reference_views(original, pixels):
    bounds = _bounds(original["v"])
    cameras = _cameras(bounds, bounds, pixels, longest=True)
    return bounds, _coverage(_single_scene(original), cameras, edge_on=True)


def compare_mesh_views(original, reduced, detail=None, *, pixels=None, limit=None, reference=None):
    """Compare static meshes at equal projected long-side lengths per direction."""
    if detail is not None:
        pixels, limit, _ = _tier(detail)
    elif (type(pixels) is not int or not 16 <= pixels <= 1024
          or type(limit) not in (int, float) or not 0 < limit <= 32):
        raise ValueError("Specify a projected size of 16–1024 pixels and a positive error up to 32 pixels")
    if reference is None:
        reference = _reference_views(original, pixels)
    bounds, near = reference
    cameras = _cameras(bounds, _bounds(reduced["v"]), pixels, longest=True)
    far = _coverage(_single_scene(reduced), cameras, edge_on=True)
    result = _compare_frames(near, far, pixels, limit)
    result["projected_long_side_px"] = result.pop("projected_height_px")
    return result


def _compare_frames(near, detail, pixels, limit):
    from .measures import silhouette

    views = {}
    for name in near:
        original, reduced = near[name], detail[name]
        if not any(original) or not any(reduced):
            # Flat geometry may be exactly edge-on. Never let a vanished
            # surface pass by treating two different projections as empty.
            _require(not any(original) and not any(reduced), "A projection vanished: " + name)
            views[name] = dict(outer_max_distance_px=0.0, directed={}, components=[0, 0],
                               holes=[0, 0], edge_on=True, passed=True)
            continue
        width, height, (x0, y0), left, right = _mask_pair(original, reduced)
        distances = silhouette(width, height, left, right)
        for direction in distances.values():
            direction["x"] += x0
            direction["y"] += y0
        squared = max(value["distance_squared"] for value in distances.values())
        components = [_count_regions(frame, True)[0] for frame in (original, reduced)]
        holes = [_count_regions(_complement(frame), False)[1] for frame in (original, reduced)]
        views[name] = {
            "outer_max_distance_px": sqrt(squared), "directed": distances,
            "components": components, "holes": holes,
            "passed": squared <= limit * limit and components[0] == components[1] and holes[0] == holes[1],
        }
    _require(any(v["directed"] for v in views.values()), "No measurable projection")
    return {
        "projected_height_px": pixels, "limit_px": limit,
        "maximum_px": max(row["outer_max_distance_px"] for row in views.values()),
        "passed": all(row["passed"] for row in views.values()), "views": views,
    }


def compare(reference, candidate):
    """Report numeric geometry and view gates without saving or modifying a scene."""
    geometry = compare_geometry(reference, candidate)
    views = compare_views(reference, candidate)
    return {
        "passed": geometry["within_budget"] and views["passed"],
        "geometry": geometry, "silhouettes": views, "saved_output": "unverified",
    }
