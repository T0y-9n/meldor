# Using Meldor from an AI agent

[日本語](AI.ja.md) · [User guide](GUIDE.en.md)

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
