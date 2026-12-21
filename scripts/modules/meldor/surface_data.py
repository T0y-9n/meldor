# SPDX-License-Identifier: GPL-3.0-or-later
"""Read surface-operation reports emitted by the modeling kernel."""

import re


# Enum names and skip-counter order follow decimate.rt and bevel.rt.
MODES = ("collapse", "unsubdivide", "planar")
AFFECTS = ("edges", "vertices")
STATUSES = ("done", "partial")
STOPS = ("target", "blocked", "complete", "no_grid", "invalid", "safety")
SKIPS = (
    "protected",
    "attribute",
    "material",
    "uv",
    "open",
    "guard",
    "symmetry",
    "local_limit",
    "cost",
    "irregular",
    "angle",
    "delimit_normal",
    "delimit_material",
    "delimit_seam",
    "delimit_sharp",
    "delimit_uv",
    "hole",
    "self_intersect",
    "uv_fold",
)
ERROR_ACTIONS = {"reduce", "fillet", "triangulate"}
ERROR_REASONS = {
    "selection",
    "invalid",
    "safety",
    "pin",
    "topology",
    "budget",
    "rejected",
}
FIELD_COUNTS = {"reduced": 11 + len(SKIPS), "filleted": 10, "surface_error": 5}
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,54}")
UINT = re.compile(r"[0-9]+")
REAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _uint(value):
    if not UINT.fullmatch(value):
        raise ValueError(f"invalid surface integer: {value!r}")
    return int(value)


def _choice(names, code, field):
    if code >= len(names):
        raise ValueError(f"invalid surface {field}: {code}")
    return names[code]


def _decimate(args):
    mode, status, stop, invalid, before, after, target, done, pinned, edges, *skips = (
        map(_uint, args)
    )
    mode = _choice(MODES, mode, "mode")
    status = _choice(STATUSES, status, "status")
    stop = _choice(STOPS, stop, "stop")
    if invalid or not 0 < after <= before or target > before:
        raise ValueError("invalid reduced triangle counts or error code")
    if stop == "safety":
        valid = status == "partial" and after == before and done == 0
    elif mode == "collapse":
        valid = (status, stop) == (
            ("done", "target") if after <= target else ("partial", "blocked")
        )
    else:
        valid = target == before and (
            (status, stop) == ("done", "complete")
            or (mode == "unsubdivide" and (status, stop) == ("partial", "no_grid"))
        )
    if not valid:
        raise ValueError("inconsistent reduced mode, status or stop")
    return {
        "op": "decimate",
        "mode": mode,
        "status": status,
        "stop": stop,
        "invalid": invalid,
        "triangles_before": before,
        "triangles_after": after,
        "target_triangles": target,
        "done": done,
        "pinned": pinned,
        "protected_edges": edges,
        "skipped": dict(zip(SKIPS, skips, strict=True)),
    }


def _bevel(args):
    affect, status, before, after = map(_uint, args[:4])
    beveled, strip, patch, skipped = map(_uint, args[5:])
    affect = _choice(AFFECTS, affect, "affect")
    status = _choice(STATUSES, status, "status")
    if not REAL.fullmatch(args[4]):
        raise ValueError("invalid filleted clamp")
    clamp = float(args[4])
    if not 0 < clamp <= 1:
        raise ValueError("invalid filleted clamp")
    if not before or not after or (status == "partial") != bool(skipped):
        raise ValueError("inconsistent filleted counts or status")
    return {
        "op": "bevel",
        "affect": affect,
        "status": status,
        "triangles_before": before,
        "triangles_after": after,
        "clamp": clamp,
        "beveled": beveled,
        "strip_faces": strip,
        "patch_faces": patch,
        "skipped": skipped,
    }


def read_surface(op, args):
    """Return the part name and decoded report, or raise on a kernel error."""
    if op not in FIELD_COUNTS:
        raise ValueError(f"unknown surface row: {op!r}")
    if (
        not isinstance(args, (list, tuple))
        or len(args) != FIELD_COUNTS[op]
        or not all(isinstance(value, str) for value in args)
        or not TOKEN.fullmatch(args[0])
    ):
        raise ValueError(f"invalid {op} row")
    name, *fields = args
    if op == "reduced":
        return name, _decimate(fields)
    if op == "filleted":
        return name, _bevel(fields)
    action, reason, code, item = fields
    if action not in ERROR_ACTIONS or reason not in ERROR_REASONS:
        raise ValueError(f"{name}: invalid surface error action or reason")
    raise ValueError(
        f"{name}: {action} {reason} (code {_uint(code)}, item {_uint(item)})"
    )
