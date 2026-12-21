# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate, inspect and revise editable Meldor assemblies in an open Blender scene."""

from copy import deepcopy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import bpy

from . import asset_library, choose, diagnose, features, fit, inspection, links, modeler, parts
from .dispatch import KERNEL, available
from .modeler import generate, VERSION
from .project import extract, open_project, save

from .fillet import bevel, FilletError
from .mesh_object import bevel_object, mesh_report
from .reduction import reduce
from .mesh_object import reduce_object
from .subdivision import refine
from .mesh_object import subdivide_object
from .shading import smooth_normals, tangent_frame, to_tangent, bake_normal_map
from .normal_image import bake_object, save_normal
from . import measures
from .audit_mesh import audit_mesh
from . import lod
from . import shots
from .mesh_lod import lod_object
from .uv_packing import pack_uv
from .uv_object import uv_object
from .uv_review import uv_review
from .editing import edit_mesh
from .edit_object import edit_object
from .curve_budget import arc_segments
from .surface_quality import map_quality
from .bake_check import baked_normal_quality
from .adaptive import auto_reduce
from .remeshing import remesh
from .remesh_object import remesh_object
from .weighting import weighted_normals
from .weighted_object import weighted_object
from .batch_editing import edit_mesh_batch
from .edit_object import edit_object_batch
from .baking import bake_texture, fit_bake_band
from .bake_texture_object import bake_texture_object
from .glb_validation import check_glb
from .generating import mirror_mesh, array_mesh, solidify_mesh, split_edges
from .generating_objects import mirror_object, array_object, solidify_object, split_edges_object
from .mesh_cleanup import cleanup_mesh
from .cleanup_object import cleanup_object
from .mesh_material import bake_materials
from .material_nodes import graph_for_material
from .material_object import bake_material_object
from .material_apply import bake_material_copy
from .mesh_light import lighting_report, light_irradiance, three_point_lights, rescale_lights
from .mesh_bloom import bloom_image
from .light_object import plan_object_lights, apply_object_lights
from .mesh_curve import evaluate_spline, resample_spline, sample_spline, spline_frames, sweep_spline
from .mesh_curve_shape import bevel_curve, curve_profile, sample_curve_taper, curve_bevel_list
from .mesh_curve_shape import curve_path, sample_curve_path, fit_curve, deform_curve
from .curve_object import evaluate_curve_object, sweep_curve_object, bevel_curve_object
from .object_curve_path import deform_curve_object, fit_curve_object, taper_curve_object
from .recipe import command_preview, create_recipe, replace_recipe, recipe_text, append_command
from .editing import select_mesh, mark_mesh
from .edit_object import select_object, mark_object
from .shader_samples import sample_material
__version__ = VERSION
_MAX_INPUT = 4 * 1024 * 1024


def examples():
    """Bundled design IDs, including the examples with intentional assembly faults."""
    base = asset_library.DESIGNS
    return [p.relative_to(base).with_suffix("").as_posix() for p in sorted(base.rglob("*.pma"))]


def catalog(library=None):
    return asset_library.inventory(Path(library) if library else None)


def register(path, key, library):
    asset_library.register(Path(path), key, Path(library), lambda data: evaluate(data))
    return Path(library) / (key + ".pma")


def _checked(data):
    if not isinstance(data, dict) or data.get("format") != "Polaris.Model/1":
        raise ValueError("Expected a Polaris.Model/1 design")
    if len(parts.pack(data).encode("utf-8")) > _MAX_INPUT:
        raise ValueError("The design exceeds 4 MiB")
    for key in ("meshes", "solids", "layout", "hulls"):
        if len(data.get(key, ())) > 2048:
            raise ValueError("Too many items in " + key)
    # The line-based kernel must never interpret an identifier as a second operation.
    def tokens(item):
        if isinstance(item, str):
            if any(c in item for c in "\x00\r\n"):
                raise ValueError("Line breaks are not allowed in design tokens")
        elif isinstance(item, dict):
            for key, value in item.items():
                tokens(key)
                tokens(value)
        elif isinstance(item, (list, tuple)):
            for v in item:
                tokens(v)

    tokens(data)
    count = 0
    for placement in data.get("layout", ()):
        count += placement[2] if placement[0] in ("ring", "row") else 2 if placement[0] == "pair" else 1
    if count > 32768:
        raise ValueError("Too many placements for one assembly")
    return data


def load(source, *, library=None, length=None, scale=None, dimensions=None):
    """Read a path, a bundled design, a registered @name, or an independent dictionary."""
    if isinstance(source, dict):
        data = asset_library.resize(deepcopy(source), length=length, scale=scale)
    else:
        key = str(source)
        library = Path(library) if library is not None else None
        if key.startswith("@"):
            key = asset_library._id(key[1:])
            if key in asset_library.BUILTIN:
                path = asset_library.DESIGNS / (asset_library.BUILTIN[key] + ".pma")
            elif library:
                path = library / (key + ".pma")
            else:
                raise ValueError("Unknown asset ID: " + key)
        elif key in examples():
            path = asset_library.DESIGNS / (key + ".pma")
        else:
            path = Path(bpy.path.abspath(key))
        if (path.suffix.lower() != ".pma" or path.is_symlink() or not path.is_file()
                or path.stat().st_size > _MAX_INPUT):
            raise ValueError("Expected a local .pma file up to 4 MiB")
        data = asset_library.load_design(path, length=length, scale=scale)
    for key, value in (dimensions or {}).items():
        if not isinstance(key, str) or not key or any(not s or s.startswith("-") for s in key.split(".")):
            raise ValueError("Invalid dimension path")
        modeler.override_number(data, key + "=" + json.dumps(value, allow_nan=False))
    return _checked(data)


def evaluate(source, *, repair=True, **options):
    """Run the geometry and measurement passes without creating any Blender data."""
    design = load(source, **options)
    try:
        return generate(design, KERNEL, repair=repair)
    except (KeyError, IndexError, TypeError, ArithmeticError) as exc:
        raise ValueError("Invalid design field: " + str(exc)) from exc


def _valid(report):
    if not report["valid"]:
        faults = report["topology_errors"] or report["out_of_tolerance"]
        raise ValueError("Geometry check failed: " + str(faults[:1]))


def _revision(label, source, resolved, report, action):
    return {"label": str(label), "source": source, "design": resolved,
            "action": action, "summary": {key: report.get(key) for key in
            ("meshes", "instances", "triangles", "triangles_unique", "repairs", "valid")}}


def create(source, *, context=None, label=None, repair=True, **options):
    """Add one local collection. Leave pre-existing objects and the view alone."""
    original = load(source, **options)
    geo, resolved, report = evaluate(original, repair=repair)
    _valid(report)
    if not label:
        label = "Assembly" if isinstance(source, dict) else Path(str(source)).stem.lstrip("@")
    revision = _revision(label, original, resolved, report, {"type": "create"})
    group, _ = parts.commit(context or bpy.context, None, geo, [revision], 0)
    return group


def design(group):
    state = parts.read(group)
    return state["revisions"][state["cursor"]]["design"]


def history(group):
    state = parts.read(group)
    return {"current": state["cursor"], "steps": [
        {"step": i, "label": step["label"], "action": step["action"], **step["summary"]}
        for i, step in enumerate(state["revisions"])]}


def objects(group):
    return parts.members(group)


def _candidate(state, request):
    entry = state["revisions"][state["cursor"]]
    base = entry["design"]
    action = request["type"]
    if action == "edit":
        session = links.Session.start(base, KERNEL)
        updated, record = session.apply(session.preview(request["edit"]), KERNEL)
        return updated.scene, updated.design, updated.report, record
    if action == "resize":
        source = load(base, **request["options"])
    elif action == "replace":
        source = request["design"]
    elif action == "restore":
        step = request["step"]
        if type(step) is not int or not 0 <= step < len(state["revisions"]):
            raise ValueError("No such assembly revision")
        source = state["revisions"][step]["design"]
    elif action == "fit":
        source, decision = fit.decide(base, request["rule"], KERNEL)
        if decision["decision"] != "repair":
            raise ValueError("No safe repair required or available: " + str(decision["reason"]))
        source = links.protect_fit(source, decision)
    else:
        raise ValueError("Unknown update type")
    geo, resolved, report = evaluate(source)
    return geo, resolved, report, decision if action == "fit" else None


def _prepare(state, request):
    geo, resolved, report, record = _candidate(state, request)
    _valid(report)
    plan = {"request": request, "source": parts.digest(state), "result": parts.digest(resolved),
            "changes": parts.plan(geo, state), "triangles": report["triangles"], "detail": record}
    return plan, geo, resolved, report


def preview(group, *, edit=None, source=None, step=None, rule=None, **sizes):
    """Compute a complete proposed edit, including any dependent parts. No scene mutations."""
    state = parts.read(group)
    if sum((edit is not None, source is not None, step is not None, rule is not None, bool(sizes))) != 1:
        raise ValueError("Choose one edit, replacement, history step, joint rule or set of dimensions")
    if edit is not None:
        request = {"type": "edit", "edit": deepcopy(edit)}
    elif source is not None:
        request = {"type": "replace", "design": load(source)}
    elif step is not None:
        request = {"type": "restore", "step": step}
    elif rule is not None:
        request = {"type": "fit", "rule": deepcopy(rule)}
    else:
        request = {"type": "resize", "options": sizes}
    plan, _, _, _ = _prepare(state, request)
    plan["modified"] = parts.differences(group, state)
    plan["blocked"] = sorted(set(plan["modified"]) &
                             set(plan["changes"]["remove"] + plan["changes"]["update"]))
    return plan


def apply(group, proposal, *, context=None):
    """Only a fresh, complete proposal can change a collection."""
    state = parts.read(group)
    if proposal.get("source") != parts.digest(state):
        raise ValueError("Stale revision. Preview the change again")
    current, geo, resolved, report = _prepare(state, proposal["request"])
    current["modified"] = parts.differences(group, state)
    current["blocked"] = sorted(set(current["modified"]) &
                                set(current["changes"]["remove"] + current["changes"]["update"]))
    if parts.digest(current) != parts.digest(proposal):
        raise ValueError("The preview or scene has changed")
    if current["blocked"]:
        raise ValueError("Hand-edited part protected: " + current["blocked"][0])
    request = current["request"]
    steps, cursor = state["revisions"], state["cursor"]
    if request["type"] == "restore":
        cursor = request["step"]
    else:
        steps = steps[:cursor + 1]
        steps.append(_revision(steps[-1]["label"], request.get("design", resolved), resolved,
                               report, request))
        cursor += 1
    _, changes = parts.commit(context or bpy.context, group, geo, steps, cursor, current["source"])
    return {"current": cursor, "changes": changes, "report": report, "detail": current["detail"]}


def update(group, *, context=None, **options):
    return apply(group, preview(group, **options), context=context)


def restore(group, step, *, context=None):
    return update(group, step=step, context=context)


def inspect(group, *, context=None):
    """Inspect the actual evaluated objects, including downstream Blender modifiers."""
    ctx = context or bpy.context
    state = parts.read(group)
    data = state["revisions"][state["cursor"]]["design"]
    geo, _, report = evaluate(data)
    stored = parts.members(group, state)
    changed = parts.differences(group, state, stored)
    ctx.view_layer.update()
    graph = ctx.evaluated_depsgraph_get()
    realized = []
    for key, obj in stored.items():
        evaluated = obj.evaluated_get(graph)
        if evaluated.type != 'MESH' or not evaluated.data.polygons:
            raise ValueError("No evaluated mesh for " + key)
        realized.append(SimpleNamespace(name=key, data=evaluated.data, matrix_world=evaluated.matrix_world))
    measured = inspection.inspect(realized, geo["joints"], "Hull" in geo["instances"])
    return {"design": report, "modified": changed, "actual": measured}


def save_design(group, path):
    """Write only the editable design, never replace another file."""
    path = Path(path)
    if path.suffix.lower() != ".pma":
        raise ValueError("A design file needs the .pma extension")
    text = json.dumps(design(group), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path
