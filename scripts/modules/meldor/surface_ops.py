# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate solid surface operations and encode them as kernel rows."""

REDUCE_MODE = {"collapse": 0, "unsubdivide": 1, "planar": 2}
AXIS = {"X": 0, "Y": 1, "Z": 2}
KIND = {"min": 0, "max": 1, "at": 2, "radius": 3}
AFFECT = {"edges": 0, "vertices": 1}
WIDTH_MODE = {"offset": 0, "width": 1, "depth": 2, "percent": 3, "absolute": 4}


def require(valid, message):
    if not valid:
        raise ValueError(message)


def _selection_rows(items, label, number):
    require(isinstance(items, list), f"{label} must be an array")
    require(len(items) <= 64, f"too many {label} selectors")
    flat = []
    for index, item in enumerate(items):
        where = f"{label}[{index}]"
        require(isinstance(item, dict), f"{where} must be an object")
        axis = item.get("axis")
        require(isinstance(axis, str) and axis in AXIS, f"{where} has an invalid axis")
        has_at, has_radius = "at" in item, "radius" in item
        require(has_at != has_radius, f"{where} must have exactly one of at or radius")
        allowed = {"axis", "at" if has_at else "radius"}
        if "tolerance" in item:
            allowed.add("tolerance")
        require(set(item) == allowed, f"{where} has unknown or incompatible fields")
        tol = number(item.get("tolerance", 1e-6))
        require(tol >= 0, f"{where} tolerance must be non-negative")
        if has_radius:
            value = number(item["radius"])
            require(value >= 0, f"{where} radius must be non-negative")
            kind = KIND["radius"]
        else:
            target = item["at"]
            if target in ("min", "max"):
                kind = KIND[target]
                value = 0
            else:
                value = number(target)
                kind = KIND["at"]
        flat.extend((AXIS[axis], kind, value, tol))
    return flat


def _decimate(item, number):
    require(isinstance(item.get("mode"), str), "decimate mode is required")
    mode = item["mode"]
    require(mode in REDUCE_MODE, "unknown decimate mode")
    parameter = {
        "collapse": "ratio",
        "unsubdivide": "iterations",
        "planar": "angle_deg",
    }[mode]
    allowed = {"op", "mode", parameter, "keep"}
    if mode == "collapse":
        allowed.add("symmetry")
    require(
        set(item) <= allowed and {"op", "mode", parameter} <= set(item),
        "invalid decimate fields",
    )
    if mode == "collapse":
        value = number(item["ratio"])
        require(0 <= value <= 1, "collapse ratio must be in [0, 1]")
        if "symmetry" in item:
            symmetry = item["symmetry"]
            require(
                isinstance(symmetry, str) and symmetry in AXIS,
                "symmetry must be X, Y, or Z",
            )
            symmetry_index = AXIS[symmetry]
        else:
            symmetry_index = 3
    elif mode == "unsubdivide":
        value = item["iterations"]
        require(
            type(value) is int and 1 <= value <= 32,
            "iterations must be an integer in [1, 32]",
        )
        symmetry_index = 3
    else:
        value = number(item["angle_deg"])
        require(0 <= value <= 180, "angle_deg must be in [0, 180]")
        symmetry_index = 3
    selected = _selection_rows(item.get("keep", []), "keep", number)
    count = len(selected) // 4
    yield ["reduce", REDUCE_MODE[mode], value, symmetry_index, count, *selected]


def _bevel(item, number):
    allowed = {
        "op",
        "amount",
        "segments",
        "profile",
        "clamp",
        "affect",
        "width_mode",
        "select",
    }
    require(set(item) <= allowed and "amount" in item, "invalid bevel fields")
    amount = number(item["amount"])
    require(amount > 0, "bevel amount must be positive")
    segments = item.get("segments", 3)
    require(
        type(segments) is int and 1 <= segments <= 64,
        "segments must be an integer in [1, 64]",
    )
    profile = number(item.get("profile", 0.5))
    require(0 <= profile <= 1, "profile must be in [0, 1]")
    clamp = item.get("clamp", True)
    require(type(clamp) is bool, "clamp must be a boolean")
    affect = item.get("affect", "edges")
    require(
        isinstance(affect, str) and affect in AFFECT, "affect must be edges or vertices"
    )
    width_mode = item.get("width_mode", "offset")
    require(
        isinstance(width_mode, str) and width_mode in WIDTH_MODE, "unknown width_mode"
    )
    require("select" not in item or item["select"], "empty bevel selection")
    require(width_mode != "percent" or amount <= 100, "percent exceeds 100")
    require(
        affect != "vertices" or width_mode not in ("width", "depth"),
        "unsupported vertex width mode",
    )
    selected = _selection_rows(item.get("select", []), "select", number)
    count = len(selected) // 4
    yield [
        "fillet",
        AFFECT[affect],
        amount,
        segments,
        profile,
        int(clamp),
        WIDTH_MODE[width_mode],
        count,
        *selected,
    ]


def _mounts(intent):
    """Protect both rims of every declared axis-aligned port before reducing."""
    ports = list(intent.get("ports", []))
    if "mouth" in intent.get("wall", {}):
        ports.append(intent["wall"]["mouth"])
    for port in ports:
        active = [i for i, c in enumerate(port["normal"]) if c != 0]
        if len(active) == 1:
            i = active[0]
            yield {"axis": "XYZ"[i], "at": port["at"][i]}


def surface_rows(stack, number, intent=None):
    """Yield encoded rows from a solid's `surface` array.

    `number` is the numeric converter used by the surrounding modeler. The
    default empty surface stack produces no rows. Every operation is validated
    lazily as it is yielded, matching the other row encoders in solids.py.
    """
    require(
        isinstance(stack, list) and len(stack) <= 8,
        "surface must be an array of at most 8 operations",
    )
    require(callable(number), "number converter must be callable")
    for index, item in enumerate(stack):
        require(isinstance(item, dict), f"surface[{index}] must be an object")
        op = item.get("op")
        if op == "decimate":
            keep = item.get("keep", [])
            require(isinstance(keep, list), "keep must be an array")
            protect = list(keep)
            for plane in _mounts(intent or {}):
                if plane not in protect:
                    protect.append(plane)
            yield from _decimate({**item, "keep": protect}, number)
        elif op == "bevel":
            yield from _bevel(item, number)
        else:
            raise ValueError(f"surface[{index}] has an unknown op")
