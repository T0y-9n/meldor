# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate ship hull designs and encode rows for the modeling kernel."""

# Sampled-ring and face limits are checked by the loft kernel after resampling.
MAX_SECTIONS = 1_024
MAX_POINTS = 4_096
MAX_COORD = 1_000_000
MAX_LANDMARK = 1_000_000

HULL_FIELDS = {"name", "material", "mirror", "sections"}
SECTION_FIELDS = {"id", "x", "points", "fixed", "width", "corners", "seam", "landmarks"}


def _require(test, message):
    if not test:
        raise ValueError(message)


def _coordinate(value, number):
    _require(
        type(value) in (int, float) and abs(value) <= MAX_COORD,
        "hull coordinate out of range",
    )
    return number(value)


def _index(value, size):
    return type(value) is int and 0 <= value < size


def _section_fields(section, number):
    fixed = section.get("fixed", False)
    _require(type(fixed) is bool, "hull section fixed must be a boolean")
    width = number(section.get("width", 1))
    _require(width > 0, "hull section width must be positive")
    points = section.get("points")
    _require(
        isinstance(points, list) and 3 <= len(points) <= MAX_POINTS, "hull point count"
    )
    size = len(points)
    fields = [int(fixed), width, size]
    for point in points:
        _require(
            isinstance(point, list) and len(point) == 2, "hull point needs y and z"
        )
        fields.extend(_coordinate(value, number) for value in point)

    corners = section.get("corners", [])
    _require(isinstance(corners, list) and len(corners) <= size, "hull corner count")
    _require(all(_index(corner, size) for corner in corners), "hull corner index")
    _require(len(set(corners)) == len(corners), "duplicate hull corner")
    fields.extend([len(corners), *corners])

    seam = 0
    if "seam" in section:
        index = section["seam"]
        _require(_index(index, size), "hull seam index")
        seam = index + 1
    fields.append(seam)

    landmarks = section.get("landmarks", [])
    _require(
        isinstance(landmarks, list) and len(landmarks) <= size, "hull landmark count"
    )
    fields.append(len(landmarks))
    labels = set()
    positions = set()
    for landmark in landmarks:
        _require(
            isinstance(landmark, list) and len(landmark) == 2,
            "hull landmark needs an id and point index",
        )
        label, point = landmark
        _require(
            _index(label, MAX_LANDMARK + 1) and _index(point, size),
            "hull landmark id or index",
        )
        _require(
            label not in labels and point not in positions,
            "duplicate hull landmark id or point",
        )
        labels.add(label)
        positions.add(point)
        fields.extend(landmark)
    return fields


def hull_rows(design, token, number):
    """Yield one hull row per prototype in design order."""
    hulls = design.get("hulls", [])
    _require(isinstance(hulls, list), "hulls must be a list")
    if not hulls:
        return

    used = {mesh[0] for mesh in design.get("meshes", [])}
    used.update(solid["name"] for solid in design.get("solids", []))
    materials = design.get("materials", {})
    for hull in hulls:
        _require(
            isinstance(hull, dict) and hull.keys() <= HULL_FIELDS,
            "unknown or invalid hull property",
        )
        name = hull.get("name")
        material = hull.get("material")
        _require(
            isinstance(name, str) and token.fullmatch(name) and name not in used,
            "duplicate or invalid hull name",
        )
        _require(
            isinstance(material, str)
            and token.fullmatch(material)
            and material in materials,
            "unknown or invalid hull material",
        )
        used.add(name)

        mirror = hull.get("mirror", False)
        _require(type(mirror) is bool, "hull mirror must be a boolean")
        sections = hull.get("sections")
        _require(
            isinstance(sections, list) and 2 <= len(sections) <= MAX_SECTIONS,
            "hull section count",
        )
        row = ["hull", name, material, int(mirror), len(sections)]
        ids = set()
        previous = float("-inf")
        for section in sections:
            _require(
                isinstance(section, dict) and section.keys() <= SECTION_FIELDS,
                "unknown or invalid hull section property",
            )
            key = section.get("id")
            _require(
                isinstance(key, str) and token.fullmatch(key) and key not in ids,
                "duplicate or invalid hull section id",
            )
            ids.add(key)
            station = _coordinate(section.get("x"), number)
            _require(station > previous, "hull section x must increase")
            previous = station
            row.extend([key, station])
            row.extend(_section_fields(section, number))
        yield row
