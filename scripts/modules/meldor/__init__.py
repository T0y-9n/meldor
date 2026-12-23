# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate, inspect and revise editable Meldor assemblies in an open Blender scene."""

from copy import deepcopy
from importlib import import_module as _import_module
import json
import math
from pathlib import Path
import sys as _sys
from types import ModuleType as _ModuleType, SimpleNamespace

import bpy

from .dispatch import KERNEL, available

VERSION = Path(__file__).with_name("VERSION").read_text(encoding="ascii").strip()
__version__ = VERSION

# Resolve the real functions on demand, preserving signatures, exceptions and documentation.
_CALLS = {
    "adaptive": "auto_reduce",
    "audit_mesh": "audit_mesh",
    "bake_check": "baked_normal_quality",
    "bake_texture_object": "bake_texture_object",
    "baking": "bake_texture fit_bake_band",
    "batch_editing": "edit_mesh_batch",
    "cleanup_object": "cleanup_object",
    "curve_budget": "arc_segments",
    "curve_object": "evaluate_curve_object sweep_curve_object bevel_curve_object",
    "displacement": "displace_material displace_modifier",
    "displacement_object": "inspect_displacement displace_object",
    "edit_object": "edit_object edit_object_batch select_object mark_object",
    "editing": "edit_mesh select_mesh mark_mesh",
    "fillet": "bevel FilletError",
    "generating": "mirror_mesh array_mesh solidify_mesh split_edges",
    "generating_objects": "mirror_object array_object solidify_object split_edges_object",
    "glb_validation": "check_glb",
    "light_object": "plan_object_lights apply_object_lights",
    "material_apply": "bake_material_copy",
    "material_nodes": "graph_for_material",
    "material_object": "bake_material_object",
    "mesh_bloom": "bloom_image",
    "mesh_cleanup": "cleanup_mesh",
    "mesh_curve": "evaluate_spline resample_spline sample_spline spline_frames sweep_spline",
    "mesh_curve_shape": "bevel_curve curve_profile sample_curve_taper curve_bevel_list curve_path sample_curve_path fit_curve deform_curve",
    "mesh_light": "lighting_report light_irradiance three_point_lights rescale_lights",
    "mesh_lod": "lod_object",
    "mesh_material": "bake_materials",
    "mesh_object": "bevel_object mesh_report reduce_object subdivide_object",
    "modeler": "generate",
    "motion_action": ("extract_humanoid extract_humanoid_actions humanoid_action_timing "
                      "related_humanoid_actions retarget_action"),
    "motion_names": "humanoid_map",
    "normal_image": "bake_object save_normal",
    "object_curve_path": "deform_curve_object fit_curve_object taper_curve_object",
    "project": "extract open_project save",
    "recipe": "command_preview create_recipe replace_recipe recipe_text append_command",
    "reduction": "reduce",
    "remesh_object": "remesh_object",
    "remeshing": "remesh",
    "shader_samples": "sample_material",
    "shading": "smooth_normals tangent_frame to_tangent bake_normal_map",
    "skin": "skin SkinError",
    "skin_object": "skin_object",
    "skin_motion": "fit_skin_marker skin_gaps",
    "skin_repair": "fill_skin_gaps",
    "skin_refine": "refine_skin_motion",
    "subdivision": "refine",
    "surface_quality": "map_quality",
    "uv_object": "uv_object",
    "uv_packing": "pack_uv",
    "uv_review": "uv_review",
    "weighted_object": "weighted_object",
    "weighting": "weighted_normals",
    "wireframe": "wireframe",
    "wireframe_object": "wireframe_object",
}
_SOURCE = {name: module for module, group in _CALLS.items() for name in group.split()}
_MODULES = frozenset(_CALLS) | frozenset("""
    asset_library choose curve_object diagnose dispatch features fit
    inspection links lod lod_views measures modeler object_curve_path
    parts recipe shots
""".split())


class _Package(_ModuleType):
    def __setattr__(self, key, value):
        # Python binds a submodule on the package even on a direct submodule import.
        # Preserve the public callable when the module has the same name.
        if (_SOURCE.get(key) == key and isinstance(value, _ModuleType)
                and value.__name__ == __name__ + "." + key):
            value = getattr(value, key)
        super().__setattr__(key, value)


_sys.modules[__name__].__class__ = _Package


def __getattr__(name):
    module = _SOURCE.get(name)
    if module is not None:
        value = getattr(_import_module("." + module, __name__), name)
    elif name in _MODULES:
        value = _import_module("." + name, __name__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_SOURCE) | _MODULES)


def _has_operation(name):
    """Check the callable registry without loading tools while menus register."""
    if name in globals():
        return callable(globals()[name])
    return name in _SOURCE


_MAX_INPUT = 4 * 1024 * 1024


def examples():
    """Bundled design IDs, including the examples with intentional assembly faults."""
    from . import asset_library

    base = asset_library.DESIGNS
    return [p.relative_to(base).with_suffix("").as_posix() for p in sorted(base.rglob("*.pma"))]


def catalog(library=None):
    from . import asset_library

    return asset_library.inventory(Path(library) if library else None)


def register(path, key, library):
    from . import asset_library

    asset_library.register(Path(path), key, Path(library), lambda data: evaluate(data))
    return Path(library) / (key + ".pma")


def _checked(data):
    from . import parts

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
    from . import asset_library, modeler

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
    from .modeler import generate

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
    from . import parts

    original = load(source, **options)
    geo, resolved, report = evaluate(original, repair=repair)
    _valid(report)
    if not label:
        label = "Assembly" if isinstance(source, dict) else Path(str(source)).stem.lstrip("@")
    revision = _revision(label, original, resolved, report, {"type": "create"})
    group, _ = parts.commit(context or bpy.context, None, geo, [revision], 0)
    return group


def design(group):
    from . import parts

    state = parts.read(group)
    return state["revisions"][state["cursor"]]["design"]


def history(group):
    from . import parts

    state = parts.read(group)
    return {"current": state["cursor"], "steps": [
        {"step": i, "label": step["label"], "action": step["action"], **step["summary"]}
        for i, step in enumerate(state["revisions"])]}


def objects(group):
    from . import parts

    return parts.members(group)


def _candidate(state, request):
    from . import fit, links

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
    from . import parts

    geo, resolved, report, record = _candidate(state, request)
    _valid(report)
    plan = {"request": request, "source": parts.digest(state), "result": parts.digest(resolved),
            "changes": parts.plan(geo, state), "triangles": report["triangles"], "detail": record}
    return plan, geo, resolved, report


def preview(group, *, edit=None, source=None, step=None, rule=None, **sizes):
    """Compute a complete proposed edit, including any dependent parts. No scene mutations."""
    from . import parts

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
    return _proposal(group, state, request)[0]


def _proposal(group, state, request):
    """Keep the same evaluated geometry for the interactive preview and its report."""
    from . import parts

    plan, geo, resolved, report = _prepare(state, request)
    plan["modified"] = parts.differences(group, state)
    touched = set(plan["changes"]["remove"]) | set(plan["changes"]["update"])
    plan["blocked"] = sorted(touched.intersection(plan["modified"]))
    return plan, geo, resolved, report


def _recheck(group, proposal):
    from . import parts

    state = parts.read(group)
    if proposal.get("source") != parts.digest(state):
        raise ValueError("Stale revision. Preview the change again")
    current, geo, resolved, report = _proposal(group, state, proposal["request"])
    if parts.digest(current) != parts.digest(proposal):
        raise ValueError("The preview or scene has changed")
    return state, current, geo, resolved, report


def review(group, proposal, *, context=None):
    """Show a pending proposal in the 3D view. Only the user can confirm it there."""
    if bpy.app.background:
        raise RuntimeError("An interactive Meldor window is required")
    from bl_operators.meldor_studio import show_proposal
    return show_proposal(context or bpy.context, group, proposal)


def apply(group, proposal, *, context=None):
    """Only a fresh, complete proposal can change a collection."""
    from . import parts

    state, current, geo, resolved, report = _recheck(group, proposal)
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
    from . import inspection, parts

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

# Star imports remain explicit requests to load the public operations.
__all__ = sorted({key for key in globals() if not key.startswith("_")} | set(_SOURCE) | _MODULES)
