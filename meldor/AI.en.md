# Using Meldor from an AI agent

[日本語](AI.ja.md) · [User guide](GUIDE.en.md)

## Convert Bézier curves to NURBS

Select Bézier curves and change the spline type to NURBS. When converting all splines with at least 4,096 control points in total, Meldor can write positions and attributes directly to the destination if the only extra point attributes to transfer are radius and tilt. Partial selections and custom point attributes use the standard conversion. No extra controls are required.

Keep a copy before conversion. Compare point counts, positions, radius, tilt and the resampled shape. Ignore Bézier handle types on converted NURBS splines. Check both handle types on Bézier splines that remain unchanged.

## Check a displacement before making a copy

Select a static mesh in Object Mode. Meldor reads a single Displace modifier. On a mesh without modifiers, it reads the displacement connected to the material output on each face. This example inspects the source and allows subdivision only if the material needs more detail. It leaves the scene unchanged.

```python
import bpy
import meldor

source = bpy.context.active_object
info = meldor.inspect_displacement(source)
options = {"detail_tolerance": 0.005}
if info["source"] == "material" and info["checks"]["worst_detail"] > 0.005:
    options["max_levels"] = 4

_, preview = meldor.displace_object(source, dry_run=True, **options)
report = preview["report"]
check = report["displacement_check"]
print(report["steps"], report["stop"])
print(check["status"], check["checks"], check["intersection"])
```

The initial call to `inspect_displacement` returns numerical results. Calling `displace_object` with `dry_run=True` also checks for collapsed triangles and intersections at the precision of the editable mesh. A status of `checked` means the requested checks passed. For `issues`, inspect the flip counts and seam offsets in `checks` and the pair count in `intersection`. A status of `not_checked` means the intersection check could not finish.

Continue with the following code to make a copy only after the checks pass. The API preserves the current selection. The copy stores the source name and report as JSON in `meldor_report`.

```python
if check["status"] == "checked":
    copy, result = meldor.displace_object(source, beside=True, **options)
    print(copy.name, result["report"]["changed"])
```

Read `worst_detail` for the largest sampled deviation and `coarse_edge` for the two vertex indices. For seams, read `worst_seam` and `seam_vertex`. Distances use local units and indices start at zero. Use `result["face_source"]` to trace each subdivided face back to its original face.

### Try strengths and face counts without creating an object

Both examples use one panel. The first pushes the left vertices to the right. The second bends the panel by setting the height to the square of the horizontal UV coordinate.

```python
from meldor import displace_material, displace_modifier

panel = {
    "positions": [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
    "faces": [(0, 1, 2, 3)],
    "uvs": [[(0, 0), (1, 0), (1, 1), (0, 1)]],
}
trial = displace_modifier(
    panel, direction="x", strength=3.0, weights=[1, 0, 0, 1], adjust=True
)
print(trial["before"]["flipped_faces"], trial["factor"], trial["checks"]["passed"])

nodes = [
    {"kind": "texcoord"},
    {"kind": "separate_xyz", "inputs": {0: {"link": (0, 2)}}},
    {"kind": "math_full", "params": [2, 0],
     "inputs": {0: {"link": (1, 0)}, 1: {"link": (1, 0)}}},
]
surface = {"nodes": nodes, "height": {"link": (2, 0)}, "midlevel": 0}
curve = displace_material(panel, [surface], max_levels=4, detail_tolerance=0.005)
print(curve["levels"], [step["worst_detail"] for step in curve["steps"]])
```

In the first example one face flips. With `adjust=True`, Meldor tries up to ten lower strengths and returns a multiplier of 0.666015625 for this panel. In the second example the largest deviation falls from 0.25 to 0.0625, then 0.015625, then 0.00390625. The third level meets the tolerance. If a face or work budget prevents further refinement, `stop` reads `face_limit` or `work_limit`.

For multiple materials, pass one material index per face in `face_material`. To use an image for height, set `height` to a value such as `{"image": 0, "channel": "red"}`. Each entry in `images` needs `width`, `height` and linear RGBA `pixels` in row order, starting at the bottom left. Tangent-space vectors require triangles or quads with UVs.

Neither numerical function tests triangle intersections. Edge checks sample five interior points and can miss relief inside a face. The object-level intersection check skips triangle pairs that share a vertex and can miss coplanar overlaps.

## Inspect a chain before creating a surface

Select a mesh with no faces in Object Mode. A dry run returns the checks and any suggested radius changes without adding an object to the scene.

```python
import bpy
from meldor import skin_object

source = bpy.context.active_object
_, preview = skin_object(source, dry_run=True)
report = preview["report"]
print(report["skin_check"])
print(report["recommended_radii"])
```

A `skin_check.status` of `checked` means the checks passed. For `issues`, inspect the ring order, vertical threshold, collapsed triangles and intersections. An `incomplete` result means the intersection check could not finish. It skips triangles with shared vertices and can miss coplanar overlaps.

To allow a local adjustment, continue with the following call. Each change records the vertex index, both radii before and after, and the scale factor. Creation stops if the checks still fail.

```python
copy, result = skin_object(source, fit_radius=True, beside=True)
print(result["report"]["applied_radii"])
```

The default for `beside` is `False`. Set it to `True` to move the copy along world X. The report records the distance in `offset_x`. The copy stores `meldor_report` as a JSON string. Point attributes `skin_vertex_source` and `skin_edge_source` identify the source vertex or edge. The unused index is −1.

For arrays alone, pass positions, edge indices and a pair of radii per vertex. This example produces 16 vertices and 14 faces.

```python
from meldor import skin

result = skin(
    [(0, 0, 0), (1, 0, 0)],
    [(0, 1)],
    [(0.25, 0.25)] * 2,
)
print(len(result["positions"]), len(result["corners"]) // 4)
```

Omit `roots` to start each chain at the endpoint with the lower index. To specify roots, supply a Boolean per vertex and mark exactly one endpoint of each chain. When a branch, loop or misplaced root stops the calculation, inspect `SkinError.reason` and `vertex`.

Input is limited to 100,000 vertices and 100,000 edges. Output is limited to 200,000 vertices. Set `max_vertices` to impose a lower limit. For arrays, `checks.passed` covers ring order and orientation. Use `skin_object` to check the surface for intersections.

## Check a frame’s thickness and UVs

Start in Object Mode with an active mesh that has faces. This example encloses the rim, allows a narrower frame if bars intersect, and unwraps the copy. The source mesh and selection stay unchanged.

```python
import bpy
from meldor import wireframe_object

frame, result = wireframe_object(
    bpy.context.active_object, thickness=0.02, boundary=True,
    fit_thickness=True, frame_uv=True,
)
report = result["report"]
check = report["frame_check"]
print(frame.name, report["requested_thickness"], report["applied_thickness"])
print(check["status"], check["intersection"])
print(report["frame_uv"]["name"], report["frame_uv"]["overlaps"])
```

`result["status"]` tells you whether generation finished. Read `frame_check` before accepting the mesh. A status of `checked` means the checks in scope passed. `issues` flags problems such as intersections or sharp tips. `incomplete` means the intersection test could not finish. The test skips triangles that share a vertex and may miss coplanar overlaps.

`requested_check` records checks at the requested width and `attempts` lists the trials. With the default `fit_thickness=False`, you can still read a candidate in `recommended_thickness` if one passes. Set the option to `True` to use it.

`inherited_uv_collapsed` counts zero-area triangles on the inherited render UV map. It is `None` if there was no map. Set `frame_uv=True` to create a new UV map and mark the required seams on the copy. If the unwrap fails, the operation leaves no copy behind. Use the returned `name` since a name conflict adds a numeric suffix.

To check arrays before adding an object to the scene, pass zero-based vertex indices to `wireframe`. Its `checks` cover bar overlap and sharp tips. Use the object API for triangle intersection tests and UV unwrapping.

```python
from meldor import wireframe

vertices = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
result = wireframe(vertices, [(0, 1, 2, 3)], thickness=0.02, boundary=True)
print(len(result["faces"]), result["checks"]["overlapping_edges"])
```

## Check the fingers when switching actions

Read the report from `meldor.retarget_action(source, target, inspect_only=True)`. When `fingers` is true, the transfer includes finger motion. A `finger_rest_count` of 30 means the source maps only the 22 body joints and the new action will key the target fingers at rest. Play a grip before switching to the new action to check the result. For separate hand controls, pass `rest_fingers=False` during both inspection and creation.

## Check a motion fit before creating a copy

Assign one action to a humanoid rig and mute its NLA strips. Select the body in Object Mode. Start with a read-only check.

```python
import bpy
import meldor

body = bpy.context.active_object
options = dict(samples=24, protected=(), exclude=())
_, plan = meldor.refine_skin_motion(body, inspect_only=True, **options)
print(plan["action"], plan["samples"], plan["verified"], len(plan["changes"]))
print(plan["before_rms"], plan["after_rms"], plan["unweighted"])
```

Pass vertex indices in `protected` and actual bone names in `exclude`. Choose 2 to 96 poses for the fit. The `verified` count includes the intervening frames checked. Each entry in `details` holds the time, the original measurements and the proposed measurements. Each set gives the maximum stretch, maximum contraction and root mean square change in edge length, all in mesh coordinates. The fit poses come first.

Keep the original weights if `changes` is empty. The fit counts vertices without weights in `unweighted` and leaves them alone. To keep a preview, run `preview, report = meldor.refine_skin_motion(body, **options)` with the scene unchanged. A return value of `None` for the preview means no copy was created. The script leaves the original visible and preserves the selection. To switch to an existing preview in the viewport, select only the original body and run `bpy.ops.object.meldor_compare_skin_motion(preview=preview.name)`.

### Use one set of weights for several actions

To fit walking and climbing stairs together, make the walk active and run this example. Pick the other actions by name from the printed list and call, for example, `check_actions(["Up", "Down"])`. The active action is always included.

```python
def check_actions(names):
    actions = meldor.related_humanoid_actions(body.find_armature())
    choices = {a.name: a for a in actions[1:]}
    extra = tuple(choices[name] for name in names)
    count = 1 + len(extra)
    if count > 8:
        raise ValueError("1–8 actions / 動作は合計8本までです")
    per_action = min(options["samples"], 96 // count)
    settings = dict(options, samples=per_action, additional_actions=extra)
    _, report = meldor.refine_skin_motion(body, inspect_only=True, **settings)
    for take in report["takes"]:
        print(take["action"], take["verified"], take["before_rms"], take["after_rms"])
    return settings, report

print([a.name for a in meldor.related_humanoid_actions(body.find_armature())[1:]])
```

Choose up to eight actions in total. The `samples` argument sets the number of poses per action. This example divides the budget of 96 poses evenly, using 24 poses each for four actions or 12 each for eight. The report gives the total in `samples`. Frame numbers can repeat across actions, so read each action's `details` for individual measurements. To create a preview, pass the returned settings to `meldor.refine_skin_motion(body, **settings)`.

Play the remaining actions on both the original and the preview. A lower overall error can hide an edge that contracts more during an idle pose. Include keys between whole frames. Add the two vertex indices of the affected edge to `options["protected"]`, then repeat the fit on the original body with the same actions. Check all actions again, since a neighbouring edge can take up the strain.

## Show a proposal in the 3D Viewport

Select a part of a hull in Object Mode. Keep a 3D Viewport open and run this example from the Python Console.

```python
import bpy
import meldor as m

group = m.parts.assembly(bpy.context.active_object)
proposal = m.preview(group, length=45)
result = m.review(group, proposal)
```

`RUNNING_MODAL` means the comparison is open. Leave the decision to the user. Calling `m.apply` at this point would change the scene before the user could review it. Once the view closes, check `m.history(group)` and `m.design(group)` to see what happened. Rebuild a stale proposal. In background mode, stop at `m.preview`.

## Open a decimation preview

Select one static mesh in Object Mode and call `bpy.ops.view3d.meldor_review('INVOKE_DEFAULT', entry='reduce')`. Use `entry='surface'` for inspection only. A new mesh enters the scene only when the user chooses **Create Copy**.

For array input, pass unit normals in face and corner order with `m.reduce(vertices, faces, mode="collapse", ratio=0.5, normals=normals)`. Vertices with split normals stay fixed. The result includes `normals` only when you supplied them. Report the requested ratio and the actual triangle count separately.

## Build and inspect a 45 m hull

This example creates a hull from a bundled design in a fresh scene. It previews a change to the length, applies it, then checks both the design and the evaluated objects. If both checks pass, the project stores the design, revision history, editable Blend file and GLB together.

Use the Python interpreter in a [Windows x64 build of Meldor](GUIDE.en.md#building-on-windows). Save this example as `build_hull.py`.

```python
import json
import sys
from pathlib import Path

import bpy
import meldor as m


def build(output):
    if not m.available or bpy.context.scene.unit_settings.scale_length != 1:
        raise RuntimeError("Use a Meldor build with a scene unit scale of 1")
    if output.suffix != ".pmz" or output.exists() or not output.parent.is_dir():
        raise ValueError("Choose a new .pmz path in an existing folder")

    group = m.create("@hull")
    initial = m.history(group)["current"]
    proposal = m.preview(group, length=45)
    if proposal["blocked"]:
        raise RuntimeError(f"Protected parts: {proposal['blocked']}")
    change = m.apply(group, proposal)
    result = m.inspect(group)
    actual = result["actual"]
    if not result["design"]["valid"] or not actual["valid"] or result["modified"]:
        m.restore(group, initial)
        raise RuntimeError(f"Inspection failed: {result}")

    m.save(group, output)
    print("MELDOR_RESULT", json.dumps({
        "project": str(output),
        "revision": change["current"],
        "updated": change["changes"]["update"],
        "triangles": actual["triangles"],
        "contacts": actual["contacts"],
        "declared": actual["declared"],
    }))


build(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
```

Run the command from a writable working directory. Adjust the paths to the executable and script as needed. Give the output a new filename.

```powershell
.\meldor.exe --background --factory-startup --offline-mode --disable-autoexec --python-exit-code 7 --python build_hull.py -- demo.pmz
```

The command runs in a separate process with factory settings. It does not depend on the selection in an open scene.

## Read the result and recover from a failed edit

Check for exit code 0, one line starting with `MELDOR_RESULT` on standard output and a project at the requested path. Parse the rest of that line as JSON. The example produced revision 1 with one updated part, `Skin`, and 276 triangles. The hull has a single part and no declared joints, so the contact and joint counts are both zero.

- Inspect `changes` from `m.preview` to see which parts would change, appear or disappear. If `blocked` contains names, stop and report the hand-edited parts.
- If the scene changes after the preview, read `m.history(group)` and request a fresh preview. Leave the proposal dictionary intact.
- In `actual`, inspect `interference` for collisions and `missing_joints_upper_bound_m` for distance bounds at unconfirmed joints. A valid design can still fail inspection in the scene.
- Use `m.restore(group, initial)` to return the assembly to the saved revision. Applying a new edit from an earlier revision replaces later history. Save any versions you need to keep under separate names.
- Running the example again with the same path exits with code 7. Keep the first project and choose a new filename.

## Choose the next operation

| Goal | Start with | Check |
| --- | --- | --- |
| Inspect an existing mesh | `m.audit_mesh(obj)` | `status`, `issue_codes` and any skipped intersection checks |
| Reduce a mesh for a given screen size | `m.auto_reduce(obj, pixels=120, error_px=2)` | Acceptance and silhouette error. Add a dimensional tolerance for parts that need to fit |
| Identify assembly parts | `m.objects(group)` | Part names and their corresponding scene objects |
| Inspect an exported GLB | `m.check_glb(path.read_bytes(), compare_levels=False)` | Geometry, materials and incomplete checks for each part |

If an inspection stops early, report what you could verify and what remains unknown. Inspect materials and the in-game result separately.

## Check the lighting before adding a rig

In Object Mode, make the mesh you want to light active. Use a perspective camera. If the scene has no camera, the check frames the mesh automatically. This example creates a key, fill and back light in a new collection only if the proposed rig passes inspection.

```python
import bpy
import meldor as m

obj = bpy.context.active_object
plan = m.plan_object_lights(obj, width=96, height=72)
report = plan["report"]
if report["status"] != "done" or not report["passed"]:
    raise RuntimeError(report)

result = m.apply_object_lights(obj, width=96, height=72)
print("MELDOR_LIGHTS", result["collection"].name,
      report["visible"], report["over_white"])
```

`visible` counts samples that hit the mesh. `over_white` counts those above the white threshold. If the calculation finishes but `passed` is false, adjust the lights or the camera and check again. Applying a rig repeats the calculation in case the subject has changed. Each successful call creates a separate set of lights.

## Check the ends of a pipe and the fit of each part

Run the example in Meldor’s Python Console or Text Editor. It sweeps a square section along a path five units long and caps both ends. Use the same unit for the coordinates, spacing and width.

```python
import meldor as m

path = {"positions": [(0, 0, 0), (0, 0, 2), (0, 0, 5)]}
profile = {"positions": [(0.2, 0, 0), (0, 0.2, 0), (-0.2, 0, 0), (0, -0.2, 0)],
           "cyclic": True}
tube = m.sweep_spline(path, profile, caps=True)
if not tube["checks"]["passed"]:
    raise ValueError(tube["checks"])
print(len(tube["positions"]), len(tube["faces"]))
print(m.fit_curve(path, step=2.0, extent=1.3)["inside"])
```

The result has 12 vertices and 10 faces. With a spacing of 2, the third piece would start at 4. Each piece is 1.3 units wide, so only two fit entirely on the path. These checks leave the scene untouched.

If you have a path and a profile in the scene, call `m.sweep_curve_object(path_obj, profile_obj, caps=True)` to build a new mesh. If inspection fails, catch `ValueError` and look at the `splines` entries in its `report` attribute. The `open_ends` count identifies ends that could not be capped. The `collapsed_segments` count identifies segments where both sections have collapsed. Correct the shape before trying again.

## Make a compressed copy of the whole scene

Call `archive_project(folder)` from Meldor’s Python environment with an output directory. It writes the current scene to `revision.meld`, leaves the active file unchanged and returns the file size in bytes.

```python
from pathlib import Path
import bpy

def archive_project(folder):
    path = Path(folder).resolve() / "revision.meld"
    if not path.parent.is_dir() or path.exists():
        raise ValueError("Choose an existing folder without revision.meld")
    result = bpy.ops.wm.save_as_mainfile(
        filepath=str(path), copy=True, compress=True, meld_compression='MAXIMUM')
    if 'FINISHED' not in result or not path.is_file():
        raise RuntimeError("Project copy failed")
    return path.stat().st_size
```

Use `FAST` for frequent saves, `HIGH` for the default level, or `MAXIMUM` when space matters most. The file contains a native Meldor project. To exchange a scene with Blender, use a `.blend` path and omit `meld_compression`. Keep external dependencies with the scene.

## Check a modeling script before applying it

Run the example in Object Mode in a local scene with unit scale 1. In the application, scripts are limited to 256 KiB of UTF-8 text, 4,096 lines and 128 parts. The scene operation accepts up to 262,144 vertices and 1,048,576 face corners.

```python
import bpy
import meldor as m

source = """cube plate size=1
scale plate 0.12 0.02 0.08
bevel plate width=0.004 segments=3
check plate
"""
preview = m.command_preview(source)
line = next(s for s in preview["report"].splitlines() if s.startswith("check "))
fields = dict(item.split("=", 1) for item in line.split()[3:])
if fields["closed"] != "true" or fields["nonmanifold_edges"] != "0":
    raise ValueError(line)

group = m.create_recipe(source, label="Plate")
m.append_command(group, "move plate 0 0 0.1")
previous = m.recipe_text(group)
m.replace_recipe(group, previous.replace("width=0.004", "width=0.002"))
```

`command_preview` returns geometry and a line-by-line report without changing the scene. Use `check` to read boundary and non-manifold edge counts, bounds and face counts. Choose appropriate tolerances for the part. Passing `check plate` to `append_command` returns a report without adding to the saved script. This checks the scripted shape. Inspect the actual scene mesh separately after manual edits.

After reopening the project, look up the collection in `bpy.data.collections` and read its script with `recipe_text`. An update stops if it would overwrite a manually edited part. Parts with the same name in different scripts stay independent.

### Play a script in an open window

Call this on the main thread when the user chooses playback. This example builds a separate collection using a text block held in memory.

```python
draft = bpy.data.texts.new("Plate.pol")
draft.from_string(source)
result = bpy.ops.text.meldor_play('EXEC_DEFAULT', text_name=draft.name, interval=0.6)
if 'FINISHED' not in result:
    raise RuntimeError("Playback did not start")
```

`FINISHED` means playback started. Verify completion against the resulting collection's script and inspection results. Use `bpy.ops.wm.meldor_stop_script()` to stop.

For a headless run, pass a UTF-8 script to `meldor-command.exe` as a file or on standard input. Exit codes are 0 for success, 1 for a refused operation, 2 for a command or input error and 3 for a file or output error. A line's `passed` field describes the geometry checks. Review those fields and the `check` report even when the exit code is zero.

## Check the marks on a subdivided edge

Number vertices from zero and identify each edge by its endpoints. This example marks a three-unit edge as a seam and inserts two points to make three marked segments. It leaves the scene untouched.

```python
import meldor as m

points = [(0, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0)]
faces = [(0, 1, 2, 3)]
path = m.select_mesh(points, faces, operation="shortest_path", start=0, end=1)
assert path["selection"]["edges"] == [(0, 1)]
assert abs(path["length"] - 3.0) < 1e-9

marks = m.mark_mesh(points, faces, operation="mark", kind=0,
                    edges=path["selection"]["edges"])
assert marks["changed"] == 1
result = m.edit_mesh(points, faces, operation="subdivide_edges",
                     edges=marks["seams"], seams=marks["seams"], cuts=2)
assert result["status"] == "done" and not result["warnings"]
assert len(result["mesh"]["seams"]) == 3
assert len(result["mesh"]["positions"]) == 6
```

The `selection` returned by `select_mesh` contains `vertices`, `edges` and `faces`. In `mark_mesh`, set `kind` to 0 for a seam, 1 for a sharp edge or 2 for a crease. Crease values range from 0 to 1. Use `operation="seams_from_islands"` with `mark_seams` and `mark_sharp` for UV island boundaries. Pass existing `seams` and `sharp` as endpoint pairs and `creases` as triples of two endpoints and a weight.

In the scene, `select_object` replaces the current Edit Mode selection. `mark_object` returns the copy and a report. `edit_object` returns the copy, a separated object or `None`, and a report. Use mesh-local coordinates and distances, and give angles in radians. After Bisect, check `warnings` for code 22, which indicates a cut left open.

## Sample a material before baking

Use noise to vary the roughness of a translucent coating. This example checks the alpha at the center and bakes a 64 by 64 image of a plane. It leaves the scene untouched.

```python
import meldor as m

uv = [(0, 0), (1, 0), (1, 1), (0, 1)]
mesh = {"positions": [(u, v, 0) for u, v in uv],
        "faces": [(0, 1, 2, 3)], "uvs": [uv]}
graph = [
    {"kind": "texcoord"},
    {"kind": "noise_full", "params": (3, 2, 1),
     "inputs": {0: {"link": (0, 0)}, 2: 0.8, 3: 1.0}},
    {"kind": "principled_full",
     "inputs": {0: (0.31, 0.21, 0.11, 1.0), 2: {"link": (1, 0)},
                3: 1.4, 4: 0.75, 17: 0.38, 20: 0.5}},
]
sample, = m.sample_material(graph, [{"generated": (0.5, 0.5, 0.5)}])
assert abs(sample["alpha"] - 0.75) < 1e-6

maps = m.bake_materials(mesh, [graph], [0], width=64, height=64,
                        margin=0, extended=True)
checks = maps["checks"]
if not maps["accepted"] or checks["not_in_maps"]:
    raise ValueError(checks)
assert {"clearcoat", "clearcoat_normal", "transmission"} <= maps.keys()
print(sample["roughness"], checks["covered"], checks["ior_range"])
```

The parameters of `noise_full` select the dimension, noise type and normalization. Here they request normalized 3D ridged noise. A `link` gives the index of an earlier node and its output. Both start at zero. On `principled_full`, sockets 2, 3, 4, 17 and 20 control roughness, index of refraction, alpha, transmission and coat weight.

`sample_material` accepts 1 to 4,096 points. Supply the position, UV, generated coordinates and normals your shader uses. Omitted generated coordinates default to the origin. To read an existing procedural material, call `m.graph_for_material(material, uv_map="UVMap", render_uv="UVMap", extended=True)` with the actual UV layer names.

The mesh-aware nodes are `geometry`, `ambient_occlusion` and `bevel`. Geometry outputs 0 through 8 are Position, Normal, Tangent, True Normal, Incoming, Parametric, Backfacing, Pointiness and Random Per Island. The AO parameters are sample count, Inside and Only Local. Bevel takes a sample count.

`bake_materials(..., extended=True, ray_passes=4)` multiplies AO and Bevel ray samples by four per pixel. The default is 1 and the range is 1 through 64. Rays see only the current mesh. Reduce resolution or passes if the work limit is reached.

`sample_material` has no surrounding geometry. Pointiness is 0.5, the island value is 0, AO is 1 and an unlinked Bevel normal is the input surface normal. Bake the maps to check how the shape affects shading.

`bake_materials` returns linear colors, bottom row first. The bits in `extensions` are 1 for coat and coat normal, 2 for sheen, 4 for specular and 8 for transmission. The pairs in `checks["ior_range"]` give the minimum and maximum index of refraction for each material. Discard the maps if `accepted` is false. Keep the original shader if `not_in_maps` is nonzero. If the work limit is exceeded, the exception reports `work_limit` in `diagnostic["reason"]`.
