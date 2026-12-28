# SPDX-License-Identifier: GPL-3.0-or-later
"""Mesh tool options in the order read by edit_tools.rt."""

import math

_REQUIRED = object()
_MAX_VERTICES = 250_000
_COORD = 1_000_000
_MAX_STEPS = 4096
_MAX_CUTS = 100
_MAX_INDEX = _MAX_VERTICES
_MAX_ANGLE = 64.0


def _spin_fields(offset: float) -> tuple[tuple, ...]:
    return (
        ("steps", "int", 12, 1, _MAX_STEPS),
        ("angle", "real_nonzero", math.tau, -_MAX_ANGLE, _MAX_ANGLE),
        ("center", "vector", (0.0, 0.0, 0.0)),
        ("axis", "vector_nonzero", (0.0, 0.0, 1.0)),
        ("offset", "real", offset, -_COORD, _COORD),
        ("duplicate", "bool", False),
        ("merge_ends", "bool", True),
        ("merge_axis", "bool", True),
        ("axis_distance", "real", 1e-9, 0.0, 1.0),
        ("keep_outward", "bool", True),
        ("allow_damage", "bool", False),
    )


OPERATIONS = {
    "spin": _spin_fields(0.0),
    "screw": _spin_fields(1.0),
    "bisect": (
        ("point", "vector", (0.0, 0.0, 0.0)),
        ("normal", "vector_nonzero", (0.0, 0.0, 1.0)),
        ("threshold", "real", 0.0001, 0.0, 1.0),
        ("clear_inner", "bool", False),
        ("clear_outer", "bool", False),
        ("fill", "bool", False),
        ("allow_damage", "bool", False),
    ),
    "symmetrize": (
        ("direction", "enum", 0, 5),
        ("center", "vector", (0.0, 0.0, 0.0)),
        ("threshold", "real", 0.0001, 0.0, 1.0),
        ("allow_damage", "bool", False),
    ),
    "triangulate": (
        ("quad", "enum", 0, 4),
        ("ngon", "enum", 0, 1),
        ("allow_damage", "bool", False),
    ),
    "poke": (
        ("offset", "real", 0.0, -_COORD, _COORD),
        ("relative", "bool", False),
        ("center", "enum", 0, 2),
        ("allow_damage", "bool", False),
    ),
    "subdivide_edges": (
        ("cuts", "int", 1, 1, _MAX_CUTS),
        ("allow_damage", "bool", False),
    ),
    "tris_to_quads": (
        ("face_angle", "real", math.radians(40.0), 0.0, math.pi),
        ("shape_angle", "real", math.radians(40.0), 0.0, math.pi),
        ("compare_materials", "bool", False),
        ("allow_damage", "bool", False),
    ),
    "edge_rotate": (
        ("ccw", "bool", False),
        ("allow_damage", "bool", False),
    ),
    "beautify_fill": (
        ("angle_limit", "real", math.pi, 0.0, math.pi),
        ("allow_damage", "bool", False),
    ),
    "grid_fill": (
        ("span", "int", 0, 0, _MAX_INDEX),
        ("offset", "int", 0, 0, _MAX_INDEX),
        ("allow_damage", "bool", False),
    ),
    "circle": (
        ("factor", "real", 1.0, 0.0, 1.0),
        ("fit", "enum", 0, 1),
        ("regular", "bool", True),
        ("angle", "real", 0.0, -64.0, 64.0),
        ("radius", "real", 0.0, 0.0, _COORD),
        ("allow_damage", "bool", False),
    ),
    "relax": (
        ("iterations", "int", 1, 1, 100),
        ("even_spacing", "bool", True),
        ("interpolation", "enum", 0, 1),
        ("allow_damage", "bool", False),
    ),
    "space": (
        ("factor", "real", 1.0, 0.0, 1.0),
        ("interpolation", "enum", 0, 1),
        ("allow_damage", "bool", False),
    ),
    "flatten": (
        ("factor", "real", 1.0, 0.0, 1.0),
        ("method", "enum", 0, 2),
        ("allow_damage", "bool", False),
    ),
    "select_loop": (("delimit", "mask", 32, 51),),
    "select_ring": (("delimit", "mask", 8, 15),),
    "select_region_border": (),
    "grow": (
        ("mode", "enum", _REQUIRED, 2),
        ("face_step", "bool", False),
    ),
    "shrink": (
        ("mode", "enum", _REQUIRED, 2),
        ("face_step", "bool", False),
    ),
    "select_linked": (("delimit", "mask", 1, 7),),
    "select_sharp": (("sharpness", "real", math.pi / 6.0, 0.0, math.pi),),
    "select_non_manifold": (("kinds", "mask", 31, 31),),
    "select_similar": (
        ("kind", "enum", _REQUIRED, 15),
        ("compare", "enum", 0, 2),
        ("threshold", "real", 0.001, 0.0, _COORD),
    ),
    "shortest_path": (
        ("start", "index", _REQUIRED, 0, _MAX_VERTICES - 1),
        ("end", "index", _REQUIRED, 0, _MAX_VERTICES - 1),
        ("topology", "bool", False),
        ("fill", "bool", False),
    ),
    "mark": (
        ("kind", "enum", _REQUIRED, 2),
        ("clear", "bool", False),
        ("value", "real", 1.0, 0.0, 1.0),
    ),
    "sharp_by_angle": (
        ("angle", "real", math.pi / 6.0, 0.0, math.pi),
        ("extend", "bool", False),
    ),
    "seams_from_islands": (
        ("mark_seams", "bool", True),
        ("mark_sharp", "bool", False),
    ),
    "shrink_fatten": (
        ("value", "real", _REQUIRED, -_COORD, _COORD),
        ("even", "bool", False),
        ("allow_damage", "bool", False),
    ),
    "edge_slide": (
        ("value", "real", _REQUIRED, -1.0, 1.0),
        ("flip", "bool", False),
        ("allow_damage", "bool", False),
    ),
    "vertex_slide": (
        ("pairs", "pairs", _REQUIRED, 0, _MAX_VERTICES - 1),
        ("value", "real", _REQUIRED, 0.0, 1.0),
        ("allow_damage", "bool", False),
    ),
    "edge_split": (("allow_damage", "bool", False),),
    "rip": (
        ("flip", "bool", False),
        ("allow_damage", "bool", False),
    ),
}


_MASK_BITS = {
    "select_loop": {"SEAM": 1, "SHARP": 2, "INNER_CORNERS": 16, "OUTER_CORNERS": 32},
    "select_ring": {"SEAM": 1, "SHARP": 2, "MATERIAL": 4, "NGONS": 8},
    "select_linked": {"SEAM": 1, "SHARP": 2, "MATERIAL": 4},
    "select_non_manifold": {
        "WIRE": 1, "BOUNDARY": 2, "MULTI_FACE": 4, "NON_CONTIGUOUS": 8, "VERTICES": 16,
    },
}


SELECT = frozenset((
    "select_loop", "select_ring", "select_region_border", "grow", "shrink",
    "select_linked", "select_sharp", "select_non_manifold", "select_similar", "shortest_path",
))
MARK = frozenset(("mark", "sharp_by_angle", "seams_from_islands"))
ORDERED_EDITS = frozenset(("edge_rotate", "beautify_fill"))
EDIT = frozenset(OPERATIONS) - SELECT - MARK


def _invalid(en, ja):
    from .editing import _text
    return ValueError(_text(en, ja))


def tokens(operation, options):
    """Validate the given options before encoding mesh data."""
    from .editing import _coords, _float_token, _integer, _real

    options = dict(options)
    fields = OPERATIONS[operation]
    names = {field[0] for field in fields}
    unknown = set(options) - names
    if unknown:
        name = next(iter(unknown))
        raise _invalid(f"Unknown setting {name!r}", f"不明な設定 {name!r} です")
    missing = [field[0] for field in fields if field[2] is _REQUIRED and field[0] not in options]
    if missing:
        joined = ", ".join(missing)
        raise _invalid(f"Provide a value for {joined}", f"{joined} を指定してください")

    result: list[str] = []
    for field in fields:
        name, kind, default, *limits = field
        value = options[name] if name in options else default
        if kind in ("int", "enum", "index"):
            low, high = (0, limits[0]) if kind == "enum" else limits
            value = _integer(value, name, high)
            if value < low:
                raise _invalid(f"{name} must be in {low}..{high}", f"{name} は {low}～{high} にしてください")
            result.append(str(value))
        elif kind == "mask":
            allowed = limits[0]
            if isinstance(value, (list, tuple)):
                names_by_bit = _MASK_BITS[operation]
                mask = 0
                for flag in value:
                    if not isinstance(flag, str) or flag not in names_by_bit:
                        raise _invalid(f"Unknown {name} flag {flag!r}", f"{name} の指定に不明なフラグ {flag!r} があります")
                    mask |= names_by_bit[flag]
                value = mask
            value = _integer(value, name, allowed)
            if value & ~allowed:
                raise _invalid(f"{name} contains unknown bits", f"{name} に未定義のビットがあります")
            result.append(str(value))
        elif kind in ("real", "real_nonzero"):
            low, high = limits
            value = _real(value, name, low, high)
            if kind == "real_nonzero" and value == 0:
                raise _invalid(f"{name} must not be zero", f"{name} は 0 以外にしてください")
            result.append(_float_token(value))
        elif kind in ("vector", "vector_nonzero"):
            encoded = _coords(value, name, 3)
            if kind == "vector_nonzero" and all(component == 0 for component in value):
                raise _invalid(f"{name} must not be the zero vector", f"{name} は零ベクトルにできません")
            result.extend(encoded)
        elif kind == "bool":
            if type(value) is not bool:
                raise _invalid(f"{name} must be a bool", f"{name} は真偽値にしてください")
            result.append("1" if value else "0")
        elif kind == "pairs":
            low, high = limits
            if not isinstance(value, (list, tuple)) or not value or len(value) > _MAX_VERTICES:
                raise _invalid("pairs must be a bounded list of index pairs", "pairs は上限内の頂点番号ペア一覧にしてください")
            encoded = []
            moving = set()
            for i, pair in enumerate(value):
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise _invalid(f"pairs[{i}] must contain two indices", f"pairs[{i}] は頂点番号2個にしてください")
                vertex = _integer(pair[0], f"pairs[{i}][0]", high)
                neighbour = _integer(pair[1], f"pairs[{i}][1]", high)
                if vertex < low or neighbour < low:
                    raise _invalid("pair indices must be nonnegative", "ペアの頂点番号は0以上にしてください")
                if vertex == neighbour:
                    raise _invalid("a vertex cannot slide toward itself", "頂点の移動先には別の頂点を指定してください")
                if vertex in moving:
                    raise _invalid("each vertex may be moved once", "動かす頂点番号を重複させないでください")
                moving.add(vertex)
                encoded.extend((str(vertex), str(neighbour)))
            result.append(str(len(value)))
            result.extend(encoded)
        else:
            raise RuntimeError(f"unsupported internal setting kind {kind!r}")

    if operation == "seams_from_islands" and not options.get("mark_seams", True) and not options.get("mark_sharp", False):
        raise _invalid("Choose seams or sharp edges", "シームかシャープのどちらかを指定してください")
    return result
