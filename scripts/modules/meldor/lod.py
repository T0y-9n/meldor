# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare independent geometry for the distance levels of a local assembly.

The returned design, scene and validation report are in-memory output. The
caller owns the choice of destination, material baking and any saved export.
"""

from copy import deepcopy
from pathlib import Path
import os

import bpy

from . import parts

# Projected height (pixels), outer contour tolerance (pixels), maximum percentage
# of the original placed triangles.
LEVELS = {0: (None, None, 100), 1: (360, 1, 60), 2: (120, 2, 30)}


def _snapshot(group):
    state = parts.read(group)
    if group.library or group.override_library:
        raise ValueError("Choose a local assembly")
    objects = parts.members(group, state)
    changed = parts.differences(group, state, objects)
    if changed:
        raise ValueError("The assembly contains hand edits or changed mesh sharing: " + changed[0])
    for name, obj in objects.items():
        if obj.library or obj.data.library or obj.override_library or obj.parent:
            raise ValueError("The assembly contains an externally controlled part: " + name)
    return state


def _design_at(source, detail):
    design = deepcopy(source)
    if detail or "detail" in design["station"]:
        design["station"]["detail"] = detail
    return design


def _unchanged_design(expected, resolved, detail):
    if resolved.get("station", {}).get("detail", 0) != detail:
        raise ValueError("The generated design returned a different detail level")
    original = deepcopy(expected)
    candidate = deepcopy(resolved)
    for data in (original, candidate):
        data["station"].pop("detail", None)
    if candidate != original:
        raise ValueError("The generated design changed a field other than detail")


def _generate(source, detail):
    from . import evaluate

    requested = _design_at(source, detail)
    scene, resolved, report = evaluate(requested, repair=False)
    if not report.get("valid") or report.get("repairs"):
        raise ValueError(f"Invalid geometry at detail level {detail}")
    _unchanged_design(requested, resolved, detail)
    return {"detail": detail, "design": resolved, "scene": scene, "report": report}


def check_current(group, prepared):
    """Check the captured revision and live meshes before consuming its output."""
    if parts.digest(_snapshot(group)) != prepared["revision"]:
        raise ValueError("The source revision changed. Prepare the distance levels again.")


def prepare(group, levels=(0, 1, 2)):
    """Generate station levels from the active near design without scene writes.

    Level 0 is always returned as the reference, even when only another
    level was requested. Geometry errors and protected-part changes block
    preparation. Use the per-level comparison before consuming a candidate.
    """
    from .lod_views import compare_geometry

    levels = tuple(levels)
    if not levels or any(type(level) is not int or level not in LEVELS for level in levels):
        raise ValueError("Choose detail levels 0, 1 or 2")
    if len(set(levels)) != len(levels):
        raise ValueError("Detail levels must be distinct")

    state = _snapshot(group)
    source = state["revisions"][state["cursor"]]["design"]
    station = source.get("station")
    if not isinstance(station, dict) or station.get("detail", 0) != 0:
        raise ValueError("Select the near revision of a station assembly")

    reference = _generate(source, 0)
    changes = parts.plan(reference["scene"], state)
    if changes["add"] or changes["remove"] or changes["update"]:
        raise ValueError("The generated near design differs from the live assembly revision")

    protected = set(source.get("edits", {}).get("protected", ()))
    variants = {0: reference}
    for level in sorted(set(levels) - {0}):
        variant = _generate(source, level)
        changes = parts.plan(variant["scene"], state)
        blocked = protected.intersection(changes["remove"] + changes["update"])
        if blocked:
            raise ValueError("A protected part would change: " + min(blocked))
        variant["geometry"] = compare_geometry(reference, variant)
        variants[level] = variant

    result = {"revision": parts.digest(state), "levels": variants}
    check_current(group, result)
    return result


def _save_design(path, variant):
    payload = (parts.pack(variant["design"]) + "\n").encode("utf-8")
    created = None
    try:
        with path.open("xb") as stream:
            created = os.fstat(stream.fileno())
            if stream.write(payload) != len(payload):
                raise OSError("Incomplete file write")
    except OSError:
        if created is not None:
            try:
                if os.path.samestat(created, path.stat(follow_symlinks=False)):
                    path.unlink()
            except OSError:
                pass
        raise


def _save_project(context, path, variant):
    """Use the built-in project writer with a separate, short-lived assembly."""
    baseline_meshes = set(bpy.data.meshes)
    baseline_materials = set(bpy.data.materials)
    scratch = bpy.data.scenes.new("LOD Export")
    scratch.unit_settings.system = 'METRIC'
    scratch.unit_settings.scale_length = 1.0
    group = None
    try:
        with context.temp_override(scene=scratch, view_layer=scratch.view_layers[0]):
            # The override usually resolves the mode from the scratch view
            # layer. Mask the original active object for context lookups too.
            with context.temp_override(active_object=None, object=None):
                design = variant["design"]
                report = variant["report"]
                revision = {
                    "label": f"LOD {variant['detail']}", "source": design, "design": design,
                    "action": {"type": "create"},
                    "summary": {key: report.get(key) for key in (
                        "meshes", "instances", "triangles", "triangles_unique", "repairs", "valid",
                    )},
                }
                group, _ = parts.commit(context, None, variant["scene"], [revision], 0)
                from .project import save
                save(group, path, context=context)
    finally:
        if group is None:
            bpy.data.scenes.remove(scratch)
        else:
            objects = tuple(group.objects)
            meshes = {obj.data for obj in objects if obj.data not in baseline_meshes}
            materials = {mat for mesh in meshes for mat in mesh.materials
                         if mat is not None and mat not in baseline_materials}
            bpy.data.scenes.remove(scratch)
            bpy.data.batch_remove(ids=(group, *objects, *meshes, *materials))


def inspect_level(group, detail):
    """Inspect a station variant without adding it to the current scene."""
    from .lod_views import compare_views
    prepared = prepare(group, levels=(detail,))
    reference, item = prepared["levels"][0], prepared["levels"][detail]
    report = item["report"]
    views = compare_views(reference, item) if detail else None
    return {
        "passed": detail == 0 or (item["geometry"]["within_budget"] and views["passed"]),
        "revision": prepared["revision"], "detail": detail,
        "triangles": report["triangles"], "triangles_unique": report["triangles_unique"],
        "near_triangles": reference["report"]["triangles"],
        "geometry": item.get("geometry"), "views": views,
    }


def export_level(group, detail, path, *, context=None, revision=None, max_triangles=None):
    """Rebuild from the current source, check the limits and save only the requested level."""
    from .lod_views import compare_views
    context = context or bpy.context
    path = Path(path).expanduser()
    if path.suffix.lower() not in {".pma", ".pmz"}:
        raise ValueError("Choose a .pma or .pmz destination")
    if os.path.lexists(path):
        raise FileExistsError(path)
    if group not in context.scene.collection.children_recursive or context.mode != 'OBJECT':
        raise ValueError("Choose a local assembly in Object Mode")
    if max_triangles is not None and (type(max_triangles) is not int or max_triangles < 1):
        raise ValueError("Choose a positive triangle limit")
    prepared = prepare(group, levels=(detail,))
    if revision is not None and prepared["revision"] != revision:
        raise ValueError("Assembly changed since measurement")
    item = prepared["levels"][detail]
    if max_triangles is not None and item["report"]["triangles"] > max_triangles:
        raise ValueError("Triangle limit exceeded")
    if detail and not (item["geometry"]["within_budget"] and
                       compare_views(prepared["levels"][0], item)["passed"]):
        raise ValueError("The mesh exceeds its budget or changes the silhouette")
    check_current(group, prepared)
    if path.suffix.lower() == ".pma":
        _save_design(path, item)
    else:
        _save_project(context, path, item)
    return path
