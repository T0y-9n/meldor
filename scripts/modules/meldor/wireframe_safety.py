# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the tessellated copy before linking it to the user's scene."""

from math import isfinite

import bpy

from .audit_mesh import _intersection
from .generating import _MAX_CORNERS, _MAX_VERTICES
from .generating_objects import _text


def _check_frame(raw):
    points, faces = raw["vertices"], raw["faces"]
    if (not faces or len(points) > _MAX_VERTICES or sum(map(len, faces)) > _MAX_CORNERS):
        raise ValueError(_text("No frame faces were created or the mesh exceeds the copy limits.",
                               "枠の面を作れないか、複製の上限を超える形状です。"))
    # Use the same triangulation and float storage as the editable result.
    # A fan gives incorrect answers at concave corners.
    probe = bpy.data.meshes.new("Wireframe check")
    try:
        probe.from_pydata(points, (), faces, shade_flat=False)
        probe.calc_loop_triangles()
        coords = [tuple(v.co) for v in probe.vertices]
        triangles = [tuple(t.vertices) for t in probe.loop_triangles]
        collapsed = sum(t.area == 0.0 for t in probe.loop_triangles)
        if len(triangles) != sum(len(f) - 2 for f in faces):
            raise ValueError(_text("The frame could not be triangulated.",
                                   "枠の面を三角形に分割できませんでした。"))
    finally:
        bpy.data.meshes.remove(probe)

    check = raw["checks"]
    overlap = _intersection(coords, triangles)
    # The exact limit leaves coincident corners. Keep a margin below it.
    limit = check["max_safe_thickness"]
    pinched = check["worst_overlap"] >= 1.0 - 1e-7
    conflict = bool(collapsed or pinched or check["overlapping_edges"] or overlap["pairs"])
    complete = overlap["status"] == "checked"
    return {
        "status": "issues" if conflict or check["spikes"] else ("checked" if complete else "incomplete"),
        "intersection": overlap,
        "collapsed": collapsed,
        "pinched": pinched,
        "overlapping_edges": check["overlapping_edges"],
        "overlap_face": check["overlap_face"],
        "spikes": check["spikes"],
        "limit": limit if isfinite(limit) else None,
        "try_narrower": conflict and not check["spikes"],
    }


def choose_width(generate, width, fit):
    """Return the chosen geometry. Keep the requested width unless fitting was enabled."""
    raw = generate(width)
    initial = _check_frame(raw)
    info = {
        "requested_thickness": width, "applied_thickness": width,
        "recommended_thickness": None, "requested_check": initial,
        "frame_check": initial, "attempts": [],
    }
    if not initial["try_narrower"]:
        return raw, info
    # A local edge bound is only a starting point. Unrelated bars can still cross.
    candidate = min(width * 0.9, (initial["limit"] or width) * 0.9)
    for _ in range(4):
        if candidate <= 0.0 or candidate >= width:
            break
        trial = generate(candidate)
        check = _check_frame(trial)
        info["attempts"].append({"thickness": candidate, "check": check})
        if check["status"] == "checked":
            info["recommended_thickness"] = candidate
            if fit:
                info["frame_check"] = check
                info["applied_thickness"] = candidate
                raw = trial
            break
        if not check["try_narrower"]:
            break
        candidate *= 0.75
    return raw, info
