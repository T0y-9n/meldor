# Meldor

## Editable assemblies

Press N in the 3D Viewport and open Meldor. In Object Mode, choose a design and build it. Select any of its parts to work on the assembly. Set the unit scale of the scene to 1.

In the Python console, this example lengthens a hull to 45 m. It opens the saved project as a separate assembly and restores only the original hull to its first revision.

```python
from pathlib import Path
import meldor as m

g = m.create("@hull")
p = m.preview(g, length=45)
m.apply(g, p)
print(m.inspect(g))
path = Path.home() / "hull-45.pmz"
m.save(g, path)
copy = m.open_project(path)
m.extract(path, path.with_suffix(".blend"))
m.extract(path, path.with_suffix(".glb"))
m.extract(path, path.with_suffix(".pma"))
m.restore(g, 0)
```

Use `m.examples()` to list the bundled designs, `m.history(g)` for the revisions and `m.objects(g)` for the part names. If a change would overwrite a part you edited by hand, the operation stops before applying it.

A .pma design holds the dimensions and construction steps and can be up to 4 MiB. A .pmz project keeps the design, history, inspection results, an editable .blend and a GLB together. Keep unrelated objects and external dependencies out of the assembly. Use a new filename when saving or extracting. Integrity checks detect damage but cannot authenticate the author. Only open files you trust.

### Building on Windows

Use the Windows x64 libraries for Blender 5.3.1, Visual Studio 2022 C++ tools, CMake, Python and the Rust MSVC toolchain. Put `rustc` on PATH, enable GMP and `WITH_POLARIS_BOOLEAN=ON`, and build the CMake install target in Release mode. On Windows, rustc compiles the .rt sources written in the Rust dialect of Rattle into a static library linked into the application.

Start `meldor-launcher.exe` in the installation directory. To override the default settings directory, use `MELDOR_USER_CONFIG`. Other operating systems have not been tested.

## Bevel edges and vertices

Select a mesh and choose Meldor Bevel in the Meldor panel. Object Mode targets all edges. In Edit Mode, select vertices, edges or faces to bevel their perimeters. Widths use local mesh units, except when set to a percentage. Adjust the corner treatment, profile, segments and material slot as needed.

```python
import bpy, meldor as m
obj = bpy.context.active_object
rounded = m.bevel_object(obj, width=0.02, segments=3, beside=True)
print(m.mesh_report(rounded))
```

Use zero-based indices, for example `edges=[(0, 1)]`, `points=[0]` or `face_selection=[0]`. For an array result without a scene object, call `m.bevel(vertices, faces, edges=[(0, 1)])`. In the report, `clamp` gives the width multiplier. If you allow partial work with `strict=False`, check `skipped` as well.

Mesh operations create a separate object from the base mesh. The panel places it beside the original. Python keeps its position unless you set `beside=True`. Use a single UV map. Modifiers and arbitrary custom attributes stay on the original. Bevel stops if it finds vertex groups, shape keys, color attributes, custom normals or creases.

## Reduce mesh complexity

Choose Collapse Edges in Meldor Reduce Mesh and set the fraction of triangles to keep. In Edit Mode, enable Protect Selection to keep selected vertices and edges. Reverse Subdivision works on regular grids. Dissolve Planar Edges merges flat regions and lets you preserve material borders, seams, sharp edges and UV boundaries separately.

```python
import bpy, meldor as m
out = m.reduce_object(bpy.context.active_object, ratio=0.5, pins=[0], beside=True)
print(m.mesh_report(out)["report"])
```

The result can retain one vertex group. For arrays, use `m.reduce(vertices, faces, mode="collapse", ratio=0.5)`. Set `max_faces` to request a face budget. Protected geometry can keep the result above that target. If `status` is `partial`, check `stop`, `skipped` and `face_goal_met`.

## Simple and Catmull–Clark subdivision

In Meldor Subdivide Mesh, set the level and the face limit. Choose Keep Original Shape for flat panels. For a curved surface, choose how to treat boundaries and UVs and whether to move the final vertices to the limit surface.

```python
import bpy, meldor as m
out = m.subdivide_object(bpy.context.active_object, levels=2, max_faces=20000, beside=True)
print(m.mesh_report(out))
```

Set `simple=True` to keep the original shape. For arrays, use `m.refine(vertices, faces, levels=2)`. Specify edge weights with `creases=[(0, 1, 0.8)]` and vertex weights with `corners=[(0, 1.0)]`. The `face_source` list maps each new face to its parent. The operation stops before creating a result if it would exceed the face limit.
