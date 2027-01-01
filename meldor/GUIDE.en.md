# Meldor

## Stretch one axis in AI Live

1. Select an object in Object Mode. In the 3D Viewport, press **N** to open the sidebar and choose **Meldor → AI Live**.
2. Set **Connect** to **Local**. Type `scale x 2` and choose **Preview**. Check the object name, local axis and scale factor before you choose **Apply**.
3. Watch the object stretch along its own X axis. Press **Esc** during the motion to cancel, or **Ctrl+Z** afterwards to undo it.

Try `scale y by 1.5` for depth or `scale z by 0.5` for half the height. These factors multiply the current local scale. A rotated object keeps its own axes.

Chat actions start at **2×**. Choose **1×** through **4×** in the panel or press **↑** or **↓** in the same viewport during a move, rotation or scale. Playback speed changes how long the motion takes. The final size stays the same. External agents set their own duration.

## Convert Bézier curves to NURBS

Select Bézier curves and change the spline type to NURBS. When converting all splines with at least 4,096 control points in total, Meldor can write positions and attributes directly to the destination if the only extra point attributes to transfer are radius and tilt. Partial selections and custom point attributes use the standard conversion. No extra controls are required.

## Updates in 0.29.35

In Geometry Nodes, Scale Elements now transforms each selected vertex once when the center and scale are constant. Use Uniform mode on faces or edges. If either input varies by element, the node still uses island averages.

The uv_sphere command now writes face offsets, vertex indices and UVs directly into their final arrays.

In the UV Editor, Merge at Center and Align X, Y and Auto now collect the coordinates needed for each operation while reading the selection.

## Arrange UV islands

Merge at Center and Align X, Y and Auto in the UV Editor now use the selection at the start of the operation. Shared UVs move together, and alignment averages use double precision.

In the UV Editor, **Arrange/Align Islands** can now use Rattle on triangulated meshes where many faces meet at a vertex. One example is the cap of a cone with hundreds of sides.

In Edit Mode, select all faces of one mesh and all its UVs. With the pointer over the UV Editor, press **F3** and search for **Arrange/Align Islands**. Meldor uses the existing calculation for partial selections, marked seams between faces and tiny gaps between neighboring UVs.

## Edit a NURBS surface

Move a control point in Edit Mode or change its weight. Meldor uses the existing knots and weights to recalculate the surface as you work. The new calculation also handles surfaces that close in either direction. It runs automatically and leaves the control points editable.

For a mesh copy, duplicate the surface in Object Mode with **Shift+D**, then right-click to leave the copy in place. With the copy selected, choose **Object → Convert → Mesh**. Hide the original to inspect the mesh.

## Turn surface relief into editable geometry

Use displacement to cut a pattern into a panel or give a landscape real contours. Keep the source object so you can change the pattern or depth and try again.

1. Select a mesh with faces in Object Mode. Add a single Displace modifier, or use a mesh with no modifiers and connect a Displacement or Vector Displacement node to the Displacement input of Material Output.
2. Open **Object**, then **Modifiers**, and choose **Displace a Copy**. The command applies the modifier even when viewport display is off. For an image in a material, select its UV map or leave the field blank to use the render map.
3. Choose **Create Mesh**. The new object appears beside the original. For material displacement, Meldor copies the affected materials and disconnects the displacement input on those copies to avoid applying the effect twice. Other objects that share the original materials keep their connections.

### When shallow details disappear

The corners of a large face can all sit at the same height even when a ridge runs across it. **Edge Tolerance** sets the allowed deviation between five samples along an edge and the straight line joining its displaced ends. Distances use the source mesh’s local units. For materials, raise **Subdivision Limit** to subdivide the whole mesh one level at a time while the deviation exceeds the tolerance. Leave it at zero to keep the face count. For a Displace modifier, subdivide a working mesh first.

When faces give different offsets for the same vertex, the first face supplies the offset. If the difference exceeds **Seam Tolerance**, check the heights and UVs on both sides. Features that fall between samples or entirely inside a face can go undetected.

### When faces collapse

Enable **Reduce Strength if Needed** to try lower strengths if faces flip or collapse. Meldor also checks the sign of the volume of each closed component. Seam gaps and triangle intersections alone do not trigger a reduction.

Meldor stops if a problem remains or the triangle check cannot finish. Use **Allow Unverified Surface** to make a copy for inspection. The intersection check skips triangles that share a vertex and can miss coplanar overlaps.

Use a static mesh without a parent, constraints, shape keys or animation. Subdivision supports one UV map at most. It stops if it cannot retain vertex groups, custom attributes or other data. For displacement from an image in a material, use a still image with Flat projection and Linear or Closest interpolation. Connect the Color output directly or use Separate Color in RGB mode to select a channel.

## Make a handle or support from edges

Draw the centerline of a handle with mesh edges. You can try different thicknesses while keeping the path intact. Meldor joins rectangular sections along each open chain and caps both ends. An isolated point becomes a box.

1. Select a mesh with no faces in Object Mode. Open **Object**, then **Modifiers**, and choose **Skin from Edges**.
2. For a uniform thickness, set **Radius**. The default is 0.25, so each side of the square section measures 0.5 in local units. For a taper, add a single Skin modifier first. Adjust the radii at each vertex and mark one endpoint of each chain as the root. Meldor reads the radii, roots and shading from the modifier.
3. Choose **Create Mesh**. The result is a separate, editable object. With a visible Skin modifier, **Place Beside Source** starts enabled. Clear it to keep the copy at the original position.

If a bend folds inward, try **Fit Radius at Bend**. Meldor tries up to six changes near the worst fold, adjusting at most two adjacent points. It checks the whole surface after each change and uses the first candidate that passes. The original edges and radii stay intact.

Creation stops if there are folds, intersections or collapsed triangles, if the first edge is near the vertical threshold, or if the intersection check is incomplete. Use **Allow Unverified Surface** to keep a copy for inspection. The intersection check skips triangles that share a vertex and can miss coplanar overlaps.

Branches and closed loops are unsupported. Use a local mesh with a single user. Materials, UVs, rigs, animation and unsupported attributes will stop the operation.

## Build a frame along mesh edges

To make a grille or a basket, start with faces that define the openings. Meldor builds an editable frame in the same place and keeps the source mesh in the scene.

1. Select a mesh with faces in Object Mode. Open **Object**, choose **Modifiers**, then **Wireframe a Copy**.
2. Set **Bar Thickness**. The default is 0.02 in the mesh’s local units. Turn on **Boundary** to enclose the outer rim of an open panel. Clear **Replace Faces** to keep the panel in the copy as well.
3. To apply a texture, turn on **Create Frame UV**. UVs inherited from an edge can collapse to a line. The copy keeps those maps and uses a new map for editing and rendering. If a material node names a UV map explicitly, select the new map on that node where needed.
4. Click **Create Mesh**. If the original faces obscure the bars, temporarily hide the source in the Outliner.

An **Offset** of 0 centers the bars. Use −1 for the inside or 1 for the outside. **Even Thickness** compensates for the angle at each corner. **Relative** multiplies the average length of the edges at each vertex by **Bar Thickness**. Choose a **Vertex Group** to vary the thickness across the mesh.

Turn on **Crease Edges** to keep corners sharp after subdivision. If the mesh has several material slots, use **Material Offset** to shift the slot used by the bars.

### When bars cross

Check the notification for the applied thickness and any intersections. **Reduce Thickness if Needed** tries up to four narrower widths and changes the thickness only when a candidate passes inspection. If none passes, the frame keeps the requested width. For sharp tips, try clearing **Even Thickness** and inspect the corner geometry.

If the source has modifiers, apply or remove them on a working copy first. Shape keys, custom normals and unsupported attributes stop the operation. The source can have up to four UV maps.

## Compare surfaces in the 3D View

In Object Mode, select one or more meshes and click the comparison icon to the left of the shading buttons. You can also choose **Inspect Surface** from the shading popover. The view stays in place and the surrounding editors remain available. Orbit with the middle mouse button, pan with Shift and the middle mouse button, and zoom with the wheel. Drag the divider across the detail you want to check.

The left side shows the edge layout. The right side shows the current viewport. Use the usual Wireframe, Solid, Material Preview and Rendered buttons in the header. Click **UV Grid** at the bottom to check for stretching on the render UV map. Faces without UVs appear orange. The button is hidden when none of the selected meshes have UVs.

## Check a decimation before creating a copy

Select one static mesh and click **Decimate**. You can also choose **Compare Decimation** from the Modifiers menu under Object. The original is on the left and the proposed mesh is on the right. Each label shows the triangle count. Dragging the divider only changes the part of the model you see. Use **Keep** at the bottom to change the target triangle count.

For a rendered comparison, choose EEVEE or Workbench. In Cycles and other render engines, Rendered mode pauses the comparison and shows the original scene. Switch to Material Preview to resume at the same ratio.

The reduction can stop short of the target to preserve UV seams and the shape of the mesh. Collapse also protects vertices where custom corner normals split. Other normals are interpolated at the same position as the UVs. Check reflections in Material Preview and texture alignment with the UV grid.

**Create Copy** places the result beside the original. Press Esc or click **End** to leave the scene unchanged. Multiple selections support surface inspection only.

## Review assemblies and bevels

UV sphere creation now computes the radius and height once per latitude and the direction once per longitude.

Modeling scripts and material baking now encode mesh and image data in blocks. Saved data and the transfer format are unchanged.

Grid creation now writes face offsets and corners directly into their final arrays, avoiding a temporary allocation per face.

On Windows, checking large meshes for manual edits is faster. Saved checksums remain unchanged.

Modeling scripts now apply flat and smooth shading in one pass. Large meshes also use bulk transfers for integer attributes.

When you apply a modeling script, Meldor now transfers mesh data in arrays. When you first update a saved script from an earlier version, Meldor checks both formats before replacing any parts.

Meldor reads Blender mesh attributes in bulk when checking for hand edits. Modeling scripts also apply face shading in one pass and transfer UV coordinates more efficiently. Saved recipes keep their existing part identifiers.

Modeling scripts now reuse checked mesh data from Rattle to identify unchanged parts. This avoids writing the same arrays as JSON a second time. When you update an older recipe, Meldor checks the saved geometry before upgrading its identifier.

Modeling scripts now count edge uses directly when reporting mesh properties. This reduces the time spent on repeated edits and checks. Meldor computes signed volume only for closed meshes with consistent face orientation.

The rotate command in modeling scripts now accepts large angles throughout its documented range. For example, rotate A z 6000 now gives the same orientation as rotate A z 240. The angle must be strictly between -36,000 and 36,000 degrees.

Meldor checks the geometry returned by modeling scripts with fewer repeated calls and avoids copying edge lists during validation. Malformed edge records now produce a modeling error before any edits are applied.

When a modeling script joins a painted part and a part without a material, the unpainted faces keep their default appearance in either order. Meldor reuses a matching default material slot when available. If joining parts or assigning a material would exceed 4,096 slots across the session, Meldor stops before changing either part.

Creating or updating an assembly now computes each part’s geometry and pose fingerprints once. Meldor uses those same values to identify changes and save the assembly. This also speeds up large grid recipes. The checks that protect hand edits and external references still apply.

Use **Compare** in the top bar to adjust an assembly or preview a bevel. In the detailed view, you can switch base color, normal, roughness, metallic and emission images on and off separately. The detailed view and UV grid use a simplified shader. Check complex materials and transparency in the regular viewport too.

Applying a change to an assembly updates only the affected parts. Protected parts block the change. Bevel creates a copy beside the original.

## Editable assemblies

In Object Mode, choose **Add > Assembly** in the 3D Viewport. Select any part to reach **Object > Assembly**. Press N to see the selected assembly in the Item tab. Set the unit scale of the scene to 1.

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

Start `meldor-launcher.exe` in the installation directory. To override the default settings directory, use `MELDOR_USER_CONFIG`.

### Running on Linux x86_64

We tested the Linux build on Ubuntu 24.04. Use `unzip` on a Linux filesystem to preserve symbolic links and executable permissions. Open the extracted folder and run `./meldor-launcher`. The interface requires X11 or XWayland and an OpenGL driver. Cycles uses the CPU.

## Bevel edges and vertices

Select a mesh and choose **Bevel a Copy** under **Object > Modifiers** or in the **Edge** menu in Edit Mode. Object Mode targets all edges. In Edit Mode, select vertices, edges or faces to bevel their perimeters. Widths use local mesh units, except when set to a percentage. Adjust the corner treatment, profile, segments and material slot as needed.

```python
import bpy, meldor as m
obj = bpy.context.active_object
rounded = m.bevel_object(obj, width=0.02, segments=3, beside=True)
print(m.mesh_report(rounded))
```

Use zero-based indices, for example `edges=[(0, 1)]`, `points=[0]` or `face_selection=[0]`. For an array result without a scene object, call `m.bevel(vertices, faces, edges=[(0, 1)])`. In the report, `clamp` gives the width multiplier. If you allow partial work with `strict=False`, check `skipped` as well.

Mesh operations create a separate object from the base mesh. The command places it beside the original. Python keeps its position unless you set `beside=True`. Use a single UV map. Modifiers and arbitrary custom attributes stay on the original. Bevel stops if it finds vertex groups, shape keys, color attributes, custom normals or creases.

## Reduce mesh complexity

Open **Object > Modifiers > Reduce Mesh and Set Up LOD**. Choose Collapse Edges and set the fraction of triangles to keep. In Edit Mode, enable Protect Selection to keep selected vertices and edges. Reverse Subdivision works on regular grids. Dissolve Planar Edges merges flat regions and lets you preserve material borders, seams, sharp edges and UV boundaries separately.

```python
import bpy, meldor as m
out = m.reduce_object(bpy.context.active_object, ratio=0.5, pins=[0], beside=True)
print(m.mesh_report(out)["report"])
```

The result can retain one vertex group. For arrays, use `m.reduce(vertices, faces, mode="collapse", ratio=0.5)`. Set `max_faces` to request a face budget. Protected geometry can keep the result above that target. If `status` is `partial`, check `stop`, `skipped` and `face_goal_met`.

## Simple and Catmull–Clark subdivision

In **Subdivide a Copy** under **Object > Modifiers** or **Edge**, set the level and the face limit. Choose Keep Original Shape for flat panels. For a curved surface, choose how to treat boundaries and UVs and whether to move the final vertices to the limit surface.

```python
import bpy, meldor as m
out = m.subdivide_object(bpy.context.active_object, levels=2, max_faces=20000, beside=True)
print(m.mesh_report(out))
```

Set `simple=True` to keep the original shape. For arrays, use `m.refine(vertices, faces, levels=2)`. Specify edge weights with `creases=[(0, 1, 0.8)]` and vertex weights with `corners=[(0, 1.0)]`. The `face_source` list maps each new face to its parent. The operation stops before creating a result if it would exceed the face limit.

## Bake surface normals

Align the two meshes in world space. Select the detailed mesh first, then the low-poly mesh with a UV map. Choose **Object > Bake > Bake Normal Map**. Set a distance limit to avoid sampling a distant surface. If a covered pixel exceeds the limit, the bake stops before creating an image.

```python
from pathlib import Path
import bpy, meldor as m
low = bpy.context.active_object
high, = [o for o in bpy.context.selected_objects if o != low]
image = m.bake_object(high, low, width=512, height=512, margin=4)
m.save_normal(image, Path.home() / "detail.png")
```

Inspect the result in the Image Editor. The original materials stay intact. The map uses +Y tangent space based on each target triangle’s geometric normal and UVs. A renderer using smooth vertex normals as its reference can shade the result differently. Keep UVs inside one 0–1 tile without overlap. The limits are 2,048 pixels per side and 1,048,576 pixels in total. Array operations include `m.bake_normal_map`, `m.smooth_normals`, `m.tangent_frame` and `m.to_tangent`.

## Inspect mesh geometry

Select a mesh in Object Mode and choose **Object > Clean Up > Audit Mesh Shape**. Reopen the latest result from the Item tab. It measures the evaluated mesh, including modifiers. Dimensions use metres and volume uses cubic metres. An open boundary loop is a ring of edges with a face on one side only. A through-hole in a closed solid has no such boundary.

```python
import bpy, meldor as m
report = m.audit_mesh(bpy.context.active_object)
print(report["status"], report["topology"], report["volume_m3"])
print(report["self_intersections"], report["issue_codes"])
```

The intersection check excludes triangles sharing a vertex and does not certify coplanar overlaps. If there are too many candidates the report marks the check as incomplete. Volume is available only for a single closed shell with consistent winding when the checks permit it. Use `m.measures` to compare mirrored positions, angular spacing, silhouettes, openings and UV orientation.

### Fixes in the Rattle implementation

In Blender 5.3.1 the Exact Boolean solver dropped one cube from a union and returned an empty difference when two cubes touched at a single vertex. The Rattle implementation fixes both cases. A union of cubes touching along an edge also retains two closed shells without creating a non-manifold edge.

## Station levels of detail

Select a part of the near station and choose **Object > Assembly > Measure Station LOD**. Pick the distance to measure. The medium budget is 60% of the original triangle count and the far budget is 30%. Each placed instance counts even if it shares its mesh. The contour limits are one pixel at a projected height of 360 pixels and two pixels at 120 pixels.

```python
from pathlib import Path
import meldor as m
g = m.create("@station")
r = m.lod.inspect_level(g, 2)
print(r["triangles"], r["views"]["maximum_px"])
if r["passed"]:
    m.lod.export_level(g, 2, Path.home() / "station-far.pmz", revision=r["revision"])

```

Use 0 for near, 1 for medium and 2 for far. Save a design as .pma or include editable geometry in a .pmz project. Export stops if the original design or its parts have changed since measurement.

## Review views and close-ups

Select a mesh in Object Mode and choose **View > Capture Review Views**. Frame the whole collection, a part or a point. Pick a parent directory and name a new folder. For a part, choose whether to show the surrounding meshes.

```python
from pathlib import Path
import meldor as m

g = m.create("@cargo_pod")
plan = m.shots.standard_plan((768, 768))
part = next(iter(m.objects(g)))
plan["shots"].append(dict(name="detail", view=(1, -2, 1), part=part, isolate=True))
images = m.shots.render(g, Path.home() / "pod-views", plan)
for image in images:
    print(image["path"], image["exposure"], image["warnings"])
```

Only visible meshes in the collection are captured. To focus on a position, replace `part` and `isolate` with a center and frame width in meters, such as `center_m=(0, 0, 0), width_m=2.0`. Check each image’s warnings for clipped highlights or crushed shadows. An existing folder will never be overwritten.

## Distance levels in Reduce Mesh

Select a static mesh in Object Mode. Open **Reduce Mesh and Set Up LOD** and choose Distance Models (LOD). Enter the percentage of triangles to retain for medium and far views. Both versions come directly from the original. They start hidden at the same position, with rendering disabled. Use the Outliner to inspect one at a time.

```python
import bpy
import meldor as m

levels = m.reduce_object(bpy.context.active_object, mode="lod",
                         medium=0.60, far=0.30)
for key in ("medium", "far"):
    level = levels[key]
    print(key, level["triangles"], level["views"]["maximum_px"], level["passed"])
```

The original’s longer projected side spans 360 pixels for medium views and 120 for far views. Each candidate must stay within the triangle budget, retain the number of visible holes and connected regions, and match the outer contour within one pixel for medium views or two for far views. All six views count. Candidates that miss the limits remain available for inspection. Read `passed` and `views` to check the verdict and the measurements.

Use a static mesh with at most 65,536 triangles and one UV map. Apply modifiers on a copy first. Rigged meshes and shape keys are unsupported. Set up distance switching in the game engine.

## Automatic UVs for curved parts

When all faces are smooth, Meldor now calculates vertex and face-center angles in one batch for automatic UVs on curved parts with the `wide`, `narrow`, `panorama` or `armor` finish. Rattle determines the angular span and height range, as well as the number of texture repeats for `armor`. The same meshes qualify for this operation as before. This release also fixes a bug that could collapse the texture into a vertical line when the angular span was very small. Meldor uses the previous method in Edit Mode, for partial face selections, flat-shaded faces or explicit UVs, and when the mesh exceeds 4,194,304 vertices or 4,194,304 face corners.

## Sharp edges on scripted parts

When Meldor generates UVs for scripted parts, it keeps existing sharp edges. For an edge shared by two smooth faces, it now compares the dot product of the face normals with the cosine of 0.55 radians (about 31.5 degrees). Close to this threshold, rounding can change which edges are marked sharp compared with 0.29.17. Check the shading along shallow folds when you rebuild a part.

## Unwrap, pack and inspect UVs

In Object Mode, select a mesh and open **Object > UV > UV Unwrap and Pack**. Keep existing seams, fill in missing cuts or let Meldor choose the seams. Set the texture dimensions to control spacing in pixels. The original mesh stays intact.

```python
from pathlib import Path
import bpy
import meldor as m

copy, result = m.uv_object(bpy.context.active_object, seam_mode="auto",
                           texture=(1024, 1024), margin_px=8)
print(result["status"], result["report"], result["warnings"])
if result["status"] == "done":
    images = m.uv_review(copy, Path.home() / "uv-review")
    print(images["uv_layout"], images["uv_grid"])
```

To rearrange existing islands, pass `mode="pack"`. Use `m.pack_uv(vertices, faces)` to work directly with mesh data. If `status` is `partial`, check `islands`, `warnings` and `report` for unplaced islands, stretching or overlap before using the copy.

Choose a new folder in **Object > UV > UV Review** to save the layout and a view of the model with a grid. Supply a baked tangent-space normal map to add a matching view. In a script, pass `normal_image` to `uv_review`. Use a +Y RGB or RGBA PNG or a loaded Non-Color image. The normal preview requires UVs in the 0 to 1 range. Existing folders are never overwritten.

## Edit a mesh

Press F3 in Object Mode or Edit Mode and choose **Meldor Basic Edit**. Operations include transforms, extrusion, deletion, dissolution, merging, separation, inset, loop cut, knife and bridge. Each edit creates an independent mesh at the original location. Hide one of the two objects in the Outliner to compare them.

Select a unit cube in Object Mode to extrude the top face by one unit. Positions and directions use object space. Angles use radians.

```python
import bpy
import meldor as m

source = bpy.context.active_object
top = max(source.data.polygons, key=lambda f: f.center.z)
result, other, report = m.edit_object(source, "extrude_region",
                                      selected_faces=(top.index,),
                                      offset=(0, 0, 1))
print(report["status"], report["after"], report["uv_repair_faces"])
```

Omit `vertices`, `edges` and `selected_faces` to use the current selection. Supplying any of the three switches to the explicit selection only. Specify an edge by its two vertex indices. To work on arrays directly, use `m.edit_mesh(positions, faces, operation="move", vertices=(0,), offset=(1, 0, 0))`.

The second object, `other`, holds the separated part or is `None`. Check `vertex_source` and `face_source` for the original indices and `selection` for the new selection. Skipping a locked vertex or another element returns `partial` with a reason. The knife checks visibility at the midpoint of each cut.

Basic Edit handles one UV layer. It stops when it cannot preserve data such as seams, sharp edges, shape keys or vertex groups. Check `uv_repair_faces` for new faces with collapsed UVs, especially bridge faces and extrusion walls. Unwrap these with **Meldor UV Unwrap and Pack** and check the grid before applying textures.

### Inset foldovers

In Blender 5.3.1, an even inset of 0.6 on the top face of a unit cube produced crossing edges on all four rim faces. At 0.5 the inner vertices coincided. By default, Meldor’s Rattle implementation rejects both edits and preserves the original. An inset of 0.49 succeeded. These values apply to a unit square.

## Reduce a mesh to fit its screen size

In Object Mode, open **Reduce Mesh and Set Up LOD** and choose Automatic (Screen Error). Enter the projected long side of the object in pixels. Try 720 for a close view, 360 for a medium view or 120 for a distant one. With a tolerance of one pixel, the six outlines and sampled surface distances must stay within one pixel. Openings and connected regions must keep their counts.

UV drift is measured in texels and normal error in degrees. At least 90% of the samples must match in each direction. The 95th percentile of each error must fall within its limit. Select any images to check with a single UV map in the unit tile. Base color uses the root mean square of the RGB differences. Roughness, metallic and ambient occlusion use the red channel. The image limit applies to every measured point. Baking checks the normals reconstructed from a packed tangent-space image and leaves the material connections intact.

The source stays visible. The lightest passing copy starts hidden at the same position. If nothing passes, no copy remains. Static meshes can have up to 65,536 triangles. With a bounded number of attempts and samples, the result is not a guarantee for every angle or a global minimum.

```python
import bpy
import meldor as m

print(m.arc_segments(360, error_px=1))
result = m.auto_reduce(bpy.context.active_object, pixels=360, error_px=1)
print(result["passed"], result["triangles"], result["trials"])
```

For a circular arc the minimum equal segment count can be found directly. At a diameter of 360 pixels, 30 sides give about 0.986 pixels of maximum deviation. With 29 sides the error reaches 1.055 pixels. Set `arc_deg` for a partial arc and `multiple` for a required segment multiple.

### Spend less time tuning the reduction ratio

When adjusting the Decimate ratio in Blender 5.3.1, you might lower it a little at a time and check whether the outline and openings still look right. In Meldor, set the error you can tolerate on screen. One run tries several reductions, checks the shape and picks a candidate.

For a cargo container, we started each distance from the same 380 triangles. We tested seven candidates per distance and sampled up to 768 surface points in each direction.

| Projected size | Tolerance | Triangles kept |
| --- | --- | --- |
| Close, 720 px | 1 px | 350 |
| Medium, 360 px | 1 px | 332 |
| Far, 120 px | 2 px | 178 |

At medium range, a 326-triangle candidate failed the outline check. A separate ring went from 672 to 534 triangles at 360 px with a one-pixel tolerance. We used the same test gradient for the base color, roughness, metallic and ambient occlusion checks. Results depend on the mesh and settings. Each candidate takes time to generate and measure.

## Remesh a closed surface into quads

In Object Mode, select a closed mesh and choose **Object > Remesh a Copy**. The voxel size is the width of a grid cell. Reduce it if thin details or openings disappear. Use Separate Parts to keep nearby pieces apart. To cut the triangle count, choose **Reduce Mesh and Set Up LOD**.

The editable copy occupies the same space as the source. Hide the source temporarily to inspect it. The integer face attribute `source_face` identifies the original face. Check the material boundaries and unwrap the copy again. Remesh works on the base mesh. Modifiers, shape keys, vertex groups, color attributes and custom normals stay on the source.

```python
import bpy
import meldor as m

source = bpy.context.active_object
copy, report = m.remesh_object(source, voxel=0.1, separate_parts=True)
print(report["status"], report["volume_change"], report["lost_parts"])
print(report["genus_before"], report["genus_after"])
```

Voxel size and distances are in meters. Use `m.remesh(vertices, faces, voxel=0.1)` for arrays. Shape preservation retries on finer grids as needed and stops if the limits prevent a satisfactory result. With preservation off, a `partial` result can lose openings, parts or even every face. The source stays selected when a result is partial or parts have merged.

Allow up to 250,000 vertices, 250,000 faces, 128 corners per face and one million corners overall. The grid can use up to 64 million points with an estimated working budget of two billion bytes. Work and message limits can stop a request earlier. Surface distances are sampled. Check intersections between parts separately.

## Read tooltips and errors in English or Japanese

Open Preferences, choose Interface and set Language to English or Japanese. For Japanese, enable translation for both the interface and tooltips. Changing languages preserves saved designs, part names and script identifiers.

## Weight normals by face area and corner angle

Choose **Weighted Normals on a Copy** under **Object** or, in Edit Mode, under **Mesh > Normals**. Choose Face Area to favor broad panels, Corner Angle to weigh how much of each vertex a face occupies, or Area and Corner Angle to use their product. The neutral weight is 50.

In Edit Mode you can change only the selected faces. Surrounding faces still contribute to the calculation, and unselected normals retain their directions. The calculation respects flat shading and the sharp-edge settings. If the normals already point in the calculated directions, shading will stay the same.

```python
import bpy
import meldor as m

copy, result = m.weighted_object(
    bpy.context.active_object, mode="area_angle",
    blender_weight=50, keep_sharp=True, beside=True)
print(result["status"], result["report"]["seams"], result["undefined_corners"])
```

A `partial` result keeps the old values at corners where a normal could not be calculated. Leave Edit Mode before using this tool on a mesh with shape keys. Coordinates are local to the mesh. For arrays, call `m.weighted_normals(vertices, faces, mode="angle")`. The limits are 250,000 vertices, 125,000 faces, 400,000 corners in total and 4,096 corners per face. The request also has a byte limit.

## Apply a sequence of edits in one operation

A scripted sequence creates one editable copy of the final mesh. Omit selection fields in the first step to use the current object or edit selection. Use `selection="previous"` for subsequent steps that should keep the last selection. Step numbers start at one. Zero indicates a problem with the request as a whole.

```python
import bpy
import json
import meldor as m

steps = [
    dict(operation="move", selected_faces=[1], offset=[0, 0, 0.25]),
    dict(operation="move", selection="previous", offset=[0.1, 0, 0]),
]
copy, result = m.edit_object_batch(bpy.context.active_object, steps=steps)
print(result["stats"], result["steps"])
```

The example needs at least two faces. For a single undo step in Object Mode, replace the last two lines with `bpy.ops.object.meldor_edit_batch('EXEC_DEFAULT', True, steps_json=json.dumps(steps))`. For arrays, call `m.edit_mesh_batch(positions, faces, steps=steps)`. Each form accepts up to 16 steps.

After a loop cut or a mirror that changes face winding, Meldor rebuilds the connectivity table on demand. The table lasts only for the current request and stays out of saved files.

## Bake textures from a detailed mesh

In Object Mode, select the detailed source first and the lighter target last. Press F3 and search for “Meldor Bake Texture”. Check the two mesh names, then choose a tangent-space normal map, ambient occlusion or an emission color. The color comes from a point or corner attribute. This operation does not evaluate a material node graph.

If both sides of a model share UVs, their shadows can land on the same pixels. Enter a free name under New UV Map in Meldor UV Unwrap and Pack. This adds a separate layout on a copy. Select that map by name when baking. The original UVs and materials stay in place.

If the meshes have identical geometry and corner order, a zero-offset bake without a cage or repetitions uses the matching surface directly. Otherwise the bake traces rays. Shorten their maximum distance if they reach the back of a thin panel. To set the ray origins yourself, supply a cage with the same vertex indices and face order as the target. Margins can extend nearby pixels or sample the adjacent surface across a seam.

The floating-point image is packed into the file. Connect it to the material yourself. If you normalize color, multiply RGB by the reported gain to restore the original brightness. An image marked Review needs inspection. Even if a margin fills the visible gap, the report retains the missed samples. An unfinished overlap check also prevents acceptance.

```python
import bpy
import meldor as m

high = bpy.data.objects["Source"]
low = bpy.data.objects["Target"]
copy, layout = m.uv_object(low, new_uv="Bake", texture=(512, 512))
if layout["status"] == "done":
    image, result = m.bake_texture_object(high, copy, uv_map="Bake", margin=4)
    report = result["report"]
    if not result["accepted"]:
        print(result["issues"], report["first_collapsed_face"])
        if report["first_miss"] is not None:
            y, x = divmod(report["first_miss"], result["width"])
            print(x, y)
```

Face indices start at zero. Pixel coordinates start at the lower left. Ray distances and copy offsets are in meters. The array interface takes the target first in `m.bake_texture(low, high)`. Use `repeat_offsets` for repeated parts and `wrap_u=True` for horizontal margins. To fit selected faces to a trim strip, call `m.fit_bake_band(mesh, faces, v0=0.2, v1=0.4)`. It returns the UVs, maximum stretch and whether the strip repeats horizontally.

Each mesh can have up to 65,536 vertices and 65,536 corners, with at most 32 corners per face. The image can have up to 2,048 pixels per side and 1,048,576 pixels in total. Dense overlaps and high ray counts can reach the work limit earlier.

## Check an exported GLB

Choose **File** and then **Meldor Check GLB**. Use **Inspect Each Part** for an ordinary model. A door and its frame are inspected separately. The check leaves your scene and the file unchanged.

To compare levels of detail, choose **Named Nodes** and enter an ordered list such as `["Original", "Near", "Far"]`. The first node is the reference. Use file order only when the mesh nodes are already in the right order.

A small change on screen can still affect how parts fit. The default tolerance for dimensions and center position is 1 mm. Differences use glTF world axes in X, Y, Z order. If collapsed UVs prevent a tangent comparison, check the material, UV set, primitive, first affected triangle and count. Indices start at zero. Triangle numbers are local to the primitive.

```python
from pathlib import Path
import meldor

report = meldor.check_glb(Path("parts.glb").read_bytes(), compare_levels=False)
for part in report["levels"]:
    print(part["name"], part["collapsed_uv"])
```

Only `done` passes the requested checks. `unchecked` means a check was incomplete. `invalid` means the file could not be read. With `problems`, review both reported problems and unchecked items. Image checks cover PNG and JPEG headers. Verify full image decoding, animation and in-game switching separately. Clearcoat and emissive strength extensions are checked when they contain only scalar settings.

## Mirror, array, solidify and split edges

Select a mesh in Object Mode and open **Object > Modifiers** in the 3D Viewport. Each operation creates a separate editable mesh and leaves the original in place.

For a mirror, choose the axes and an optional reference object. When cutting before mirroring, check which side to keep and how far apart vertices may be before merging. Arrays can use relative spacing, a fixed offset or a reference transform. Rotating the reference makes a circular array. Solidify can close the rim. Split Edges can use an angle, marked sharp edges or both.

```python
import bpy
import meldor as m

part = bpy.context.active_object
result, info = m.array_object(part, count=4, relative=(1.1, 0, 0))
print(info["mesh"]["face_sources"])
```

Each entry in `face_sources` identifies the original face for one output face, starting at zero. `closed` means each edge is used twice. Check winding and intersections separately.

You can keep up to four UV sets. If an operation cannot preserve modifiers, shape keys, custom normals or other attributes, it stops without changing the original.

## Inspect and clean up a mesh

Select a mesh in Object Mode and choose **Object > Clean Up > Inspect Mesh**. Look for boundary loops, edges with inconsistent winding, zero-area faces and loose vertices. Check which openings the part needs before filling holes.

**Clean Up a Copy** can merge vertices by distance, remove loose vertices, dissolve degenerate geometry, fill holes, recalculate normals, or split nonplanar or concave faces. Distances use local coordinates. When preserving a position, equal distances favor the lower vertex index.

```python
import bpy
import meldor as m

part = bpy.context.active_object
_, before = m.cleanup_object(part, operation="check")
print(before["check"])
copy, after = m.cleanup_object(part, operation="fill_holes", sides=4, fill_material=0)
print(after["new_faces"], after["uv_unwrap_required"])
```

This example considers openings with at most four edges. Material slots start at zero. A newly filled face has no source face. If the mesh has UVs, new corners start at (0, 0). Unwrap them before baking. A closed mesh can still contain intersections.

## Keep the size and center during reduction

In Automatic Reduction, turn on **Preserve Size and Center** and set a tolerance per axis in millimeters. Meldor compares the size and center of the world-aligned bounding box after rotation and scaling, using the scene unit scale. Check interior details such as mounting holes separately.

In the cargo example above, the far model grew about 16.24 mm wider. A 1 mm tolerance gave 350, 332 and 186 triangles for the near, medium and far views. All three models stayed within 1 mm of the original size and center after GLB export and reimport.

```python
import bpy
import meldor

result = meldor.auto_reduce(bpy.context.active_object, pixels=120, error_px=2,
                            max_samples=768, fit_mm=1.0)
if result["passed"]:
    print(result["fit"]["size_delta_mm"], result["fit"]["center_delta_mm"])
else:
    print(result["stop"], result["trials"])
```

Deltas follow Blender’s world X, Y and Z axes. A positive size delta means the model grew. Each measured trial includes a `fit` record. Omit the tolerance to use only the screen and surface checks.

## Fix scene switching and UV unwrapping

When you export a selection from multiple scenes, the exporter includes selected objects from each scene. Pass `use_active_scene=True` to restrict the export to the current scene.

In Blender 5.3.1, switching scenes during an export under temporary scene and view layer overrides could leave the previous layer in use and cause a crash. Meldor checks that the layer belongs to the current scene. If it belongs to another scene, Meldor uses a layer from the new one, even when the names match.

When seam completion stalls, Meldor can retry once from the original seams, cutting sharp edges first. Both attempts share the same work limit. Try `hard_angle=35` on mechanical parts and inspect the island count, padding and coverage. An angle of 180 degrees disables the retry.

## Bake material maps

Select a mesh in Object Mode and choose **Object > Bake > Bake Material**. Leave UV Map blank to use the active layer. Set each side to 1–1,024 pixels and the margin to 0–64 pixels. Keep UVs in the 0–1 tile. Image textures without linked coordinates use the render UV map.

A successful bake packs four maps into the file. The metallic-roughness map uses green for roughness and blue for metallic. Normals use tangent space with positive Y. When any emission component exceeds 1, a separate multiplier preserves its intensity.

For a coated surface, Meldor adds a map for coat weight and roughness and a separate coat normal map. It adds sheen, specular and transmission maps as needed, for a total of up to nine. The base color map carries alpha. The sheen and specular maps use their alpha channels for sheen roughness and specular strength.

Choose from five Noise types and five Voronoi features in one to four dimensions, or use Gabor in two or three dimensions. You can also mix emission and transparent shaders. Compare the copy with the original under different lighting and viewing angles.

Use Pointiness on the Geometry node for worn edges and Ambient Occlusion for dirt in recesses. Bevel rounds the shading normals while leaving the silhouette and geometry intact.

If you see grain, try increasing **AO and Bevel Passes** from 1 to 4 on a small test map. More passes cost more time. Rays hit only the mesh being baked, so nearby objects cast no shadows on the result. Random Per Island is constant on each connected island. Its numbers can differ from Blender's.

**Connect Maps on a Copy** creates an independent mesh at the same location. The copy starts hidden in the viewport and in renders so the two surfaces do not overlap on screen. Show the copy in the Outliner and hide the original to compare them. To export the baked mesh as GLB, show and select the copy and limit the export to selected objects.

```python
import bpy
import meldor as m

obj = bpy.context.active_object
copy, images, result = m.bake_material_copy(obj, width=512, height=512, margin=8)
print(copy.name, result["emission_scale"])
print(list(zip(result["material_slots"], result["checks"]["material_pixels"])))
```

`bake_material_object` returns the images and result without assigning a new material. Both object operations discard incomplete images on failure. Read the exception message and its `report` when available. For arrays, call `bake_materials(mesh, graphs, face_material)`. A `status` of `done` means the computation finished. Check `accepted` before using the maps. The `checks` dictionary reports UV overlap, final pixel counts per material, missing material indices, turned normals and seam jumps. Pixel counts exclude padding. A sample of pixels is checked for detail too fine to reproduce.

Baking uses evaluated geometry. To create a copy, choose a static mesh without modifiers or shape keys. Each material can keep its own index of refraction. If that value varies across a single material, the check fails. When a setting such as thin film cannot be preserved, Meldor explains why it stopped before making the copy. Displacement and volume shaders are outside this workflow.

For source image textures, use the four-map transfer described below. Source images and the additional optical maps cannot be baked together in one pass.

The mesh can have up to 65,536 vertices and 65,536 face corners, with up to 32 corners per face. Use up to 128 materials and 128 nodes per material, with 2,048 nodes in total. Split the mesh into smaller parts if the workload reaches the limit or the UV check cannot finish.

## Transfer textures to another UV map

Keep the render UV map and create a second UV map for the output. Choose the destination in Bake Material and enable Connect Maps on a Copy. Compare the copy with the original mesh and images.

Connect the image Color output to Base Color or Emission Color. For roughness and metallic, use a grayscale image or select one RGB channel with Separate Color. Use a tangent-space normal map with positive Y in green. Its UV map must match the one used to read the image. Coat weight, roughness, IOR and tint can be constants.

Use flat projection with linear or closest interpolation. Repeat, Extend, Clip and Mirror are supported. Use up to 128 images, each side up to 8,192 pixels, with a combined limit of 16,777,216 pixels. Materials can share a single image. The four UV layers include the destination. Load or pack external images before baking.

A collapsed source UV cannot define a normal direction. Repair the reported face and try again. Face numbers start at zero. A color texture can still be sampled at a single point. All destination faces need positive area and must be free of overlaps.

For array input, pass `images` and `bindings` to `bake_materials`. Each image has a width, height and flat linear RGBA pixel array named `pixels`, starting with the bottom row. This example reads color and normals from the second UV layer and bakes them into the first.

```python
bindings = [{
    "base_color": {"image": 0, "uv_set": 1},
    "normal": {"image": 1, "uv_set": 1, "strength": 0.8},
}]
result = m.bake_materials(mesh, graphs, face_material, uv_set=0,
                          images=images, bindings=bindings)
```

Provide one binding dictionary per material. Omit image-bound sockets from the final Principled node's `inputs`.

## Find tools in the usual menus

Use F3 to search by the original command names. Menu labels such as **Bevel a Copy** identify operations that leave the source mesh intact. To reduce a mesh in Edit Mode, open **Mesh > Clean Up**.

Add assemblies from **Add**. Use **Object** to edit their dimensions or browse revisions. **View** contains review shots and **File** contains the GLB check. Press N to see the selected assembly and recent results in the Item tab.

For a headless workflow, follow the [guide for AI agents](AI.en.md).

## Fixed a crash after removing a rigid body world

Save the file before removing its rigid body world if you want to keep the simulation. Scripts that call `bpy.ops.rigidbody.world_remove()` after saving can now exit without first removing each constraint by hand. The fix changes only the order of cleanup. Existing files need no conversion or rebaking.

## Three-point lighting and bloom

Select a mesh in Object Mode and choose **View → Check Three-Point Lighting** in the 3D Viewport. Inspect the darkest areas of the key light’s shadow, the outline reached by the back light and the highlights above the white threshold. Use a perspective camera or leave the scene camera unset to frame the mesh automatically. It estimates direct light on the selected mesh. Render the scene to judge the final materials and reflections.

Choose **Add → Light → Add Three-Point Lighting**. If the rig passes the check, Meldor creates a collection containing the key, fill and back lights. Power accounts for the scene’s unit scale. A failed check leaves the lights unchanged.

In the Compositor, choose **Node → Bloom on Image**. Select a loaded scene-linear, floating-point RGBA image and adjust the threshold to isolate the highlights. In the Image Editor, switch between the composite and the glow alone. Save as OpenEXR to preserve values above white.

## Build pipes and fit parts along curves

Create a path and a separate closed curve for its cross section. In Object Mode, select the path and choose Inspect Curve Evaluation from the Object menu. Choose World to measure the length after scaling.

Under Object, open Convert and choose Sweep Curve Profile. Select the profile and turn on End Caps to close both ends of an open path. If the check stops the operation, inspect the profile winding and the radius of each bend. Edit the original curves and run the operation again to make another independent mesh.

For a round tube, choose Create Mesh from Curve Bevel in the same menu. To vary its width along the path, choose Create Mesh with Curve Taper. Use a taper curve with increasing X coordinates and nonnegative Y values.

Select a part and choose Fit Array to Curve Length to create an editable straight array. Its count comes from the path length. Choose Whole Pieces Only to omit a piece that would extend past the end of an open path. To bend a mesh, use Deform Mesh Along Curve. Both operations use the first spline of a 3D path, which must be a poly or Bézier spline. You can find either command by name with F3.

## Save smaller projects

Choose Save in a new project to create a `.meld` file. Saving an existing `.blend` keeps its format. To keep the original and move your work into Meldor, choose Save As and change the extension to `.meld`.

Compression Level defaults to High. Choose Fast for frequent saves or Maximum for an archive. Maximum tries three settings on each block, then keeps the smallest result for that block. This takes longer. Every setting preserves the precision of geometry and UVs and restores packed images byte for byte. A project made up mostly of compressed images may shrink less.

With a `.meld` project open, choose Save a Blender Copy from the File menu. This writes a `.blend` file and leaves the project active. Renaming a file does not convert it. Keep external images and libraries with the copy. If a linked library is a `.meld` project, save a Blender copy of that library first and check the link in the exported scene.

Use `.pma` to share just the design or `.pmz` to package an assembly with its inspection results and editable scene. Assembly revisions survive a save and reopen. The regular Undo stack lasts for the current session.

## Build a model one line at a time

Make a 120 mm plate with a 36 mm hole and a reinforcing rib. Use Object Mode in a local scene with a unit scale of 1. Enable Global Undo so you can step back through the changes.

Create a text block in the Text Editor and paste the following lines. Open the Text menu and choose Play as New Script to see each change. You can stop playback in the top bar. Choose Build New from Script to see the finished part immediately.

```
cube plate size=1
scale plate 0.12 0.02 0.08
bevel plate width=0.004 segments=3
cylinder hole vertices=48 radius=0.018 depth=0.1
rotate hole x 90
move hole 0.025 0 0
boolean plate difference hole
cube rib size=1
scale rib 0.01 0.05 0.06
move rib -0.035 0.03 0
boolean plate union rib
material plate steel color=0.55,0.56,0.58 metallic=1 roughness=0.35
weighted_normals plate
check plate
```

The bracket measures 120 × 65 × 80 mm. We counted 200 distinct vertex positions, 154 faces, 400 triangles and no open edges. GLB may store multiple vertices at one position where UV coordinates or normals differ.

Select the part and open Modeling Script in the Object menu to add a command or edit the script. To enlarge the hole, choose Edit Script and change `radius=0.018`. In the Text Editor, choose Update Original from Script in the Text menu. If the change would overwrite a manually edited part, Meldor stops. Choose Build New from Script to keep both versions.

The collection stores its script in the `.meld` project. Opening the file never starts playback. Undo, changing scenes or editing the text stops playback. You can undo individual steps up to the limit in Preferences. A `mesh` block with its vertices and faces counts as one step.

### Export without opening a window

Save the script as a UTF-8 file named `bracket.pol` and append the following lines. File commands are available only in the command-line program.

```
save bracket.glb plate
save bracket.obj plate
```

From your Windows build directory, run `meldor-command.exe bracket.pol --out output`. Use paths relative to the output directory. The program refuses to overwrite existing files. Place any input OBJ or GLB assets in the script directory. When reading standard input, the program looks for assets in the working directory.

## Drill through the center of a sphere

To cut a hole through the center of a sphere, run this modeling script. Both parts share the same axis.

```
uv_sphere s segments=32 rings=16
cylinder c vertices=32 radius=0.4 depth=3
boolean s difference c
check s
```

Replace `difference` with `union` to join the two solids or `intersect` to keep only their overlap.

`snapped` counts edge pairs that shared a crossing point within rounding error. For this cut the count was 48. The separate `near_pairs` count flags faces that are close but still apart. If you see an unexpected gap, check the dimensions and positions of the parts. A failed check leaves your scene unchanged.

## Restore a round opening

To round out a dented pipe opening, select just the rim edges in Edit Mode. In the Mesh menu, choose Meldor Shape Edit and then Circle. Enter a radius, or leave it at zero to fit the selected loop. Turn on Even Spacing to distribute the vertices around the circle.

The same menu includes Relax, Space Evenly and Flatten. It also contains Spin, Screw, Bisect, Symmetrize, Triangulate, Poke Faces, Subdivide Edges, Triangles to Quads and Grid Fill.

Open Meldor Selection in the Select menu to pick a loop or trace the shortest path. To stay on one side of a seam, select a face on that side in Face Select mode, choose Select Linked and enable Seam as a delimiter. Open Meldor Edge Tools in the Edge menu to set seams, sharp edges or crease weights, slide edges, split or rip. For vertex slides and Shrink/Fatten, open Meldor Vertex Tools in the Vertex menu.

Selection changes apply to the mesh you are editing. Shape and marking operations create a copy at the same position. Switch to Object Mode and hide the original to compare the two. The operation stops if it cannot preserve data such as hidden elements, several UV maps or shape keys. A warning after Bisect can mean a cut was left open. Check the rim before saving.

## Edit diagonals on a copy

To change the diagonal between two faces, select their shared edge in Edit Mode. Choose Mesh → Meldor Shape Edit → Rotate Edges. Enable Counterclockwise for the other direction. To improve a patch of triangles, select its faces and choose Beautify Faces. The angle limit protects sharp bends. Both tools create an edited copy and leave the original in place.

## When a seam stays behind

If a seam stretches out as you move an arm, select the affected mesh in Object Mode. Open Object, then Clean Up and choose Fill Missing Bone Weights on a Copy. The copy replaces the original in the viewport. Renders still use the original. Undo restores the previous view.

Only vertices connected by an edge can supply weights. Existing weights stay intact. The operation skips vertices with no usable neighbours or conflicting evidence. A nearby layer of cloth cannot contribute weights across a gap.

To check a mesh driven by an armature before making a copy, select it and run this in the Python Console.

```python
import bpy, meldor
_, plan = meldor.fill_skin_gaps(bpy.context.active_object, inspect_only=True)
print(len(plan["changes"]), plan["isolated"], plan["conflict"])
```

Use `meldor.fit_skin_marker(training, validation, reference)` to estimate weights from motion measurements. Each recording pairs a subject key with samples. Each sample pairs a measured position with the positions predicted by attaching the same point to each of two to four bones. Keep units, coordinate frames and bone order consistent. Use different subjects for validation. The returned `weights` keep the reference values unless the error decreases overall and more than half of the validation recordings improve.

## Extract a humanoid rig or transfer its motion

In Object Mode, select one armature and choose **Object → Animation → Extract Humanoid Rig**. A separate rig with standard bone names appears beside the original. If there is an active action, clear **Include Current Motion** to extract the skeleton alone. Meshes and clothing stay with the original.

If you imported several takes, select **Include related actions** to put them on one rig. This option appears when at least two actions match. Scroll through the list and clear any takes you do not need. The current take stays at the top. Check the number of actions and frames before confirming. If a take has keys between frames, the dialog shows the total number of samples instead. The new rig plays the current take first. You can switch to the other actions in the Action Editor, even after saving and reopening the file.

To transfer a performance, select the source rig first, then Shift-select the target. Choose **Object → Animation → Transfer Humanoid Motion** and check the two names, bone count and frame range. The result is a new action. Clear **Play on Target** to keep the current performance and select the new action later in the Action Editor.

The transfer uses 22 body joints. If both hands on both rigs have complete finger chains, it uses 52 joints. A rig must match one set of names and parent relationships. Left and right refer to the character's own sides. For different proportions, the transfer scales hip travel by leg length and matches the direction from the hip midpoint to the shoulder midpoint. Check contact with the ground and props separately.

When the source has just 22 body bones and the target has both sets of fingers, **Reset Fingers to Rest** appears. Leave it on to key the local rest pose of all 30 finger bones at the start of the new action. This releases a ladder grip when you switch to a walk. Turn it off to animate the hands separately. If both rigs have fingers, the transfer uses the original finger motion.

### Check a transfer from a script

This example uses armatures named `Source` and `Target`. The first call checks the transfer without creating an action. The second creates an action and leaves it unassigned.

```python
import bpy, meldor

source = bpy.data.objects["Source"]
target = bpy.data.objects["Target"]
_, report = meldor.retarget_action(
    source, target, frame_range=(1, 60), inspect_only=True
)
print(report["joints"], report["fingers"], report["finger_rest_count"], report["object_motion_omitted"])

action, report = meldor.retarget_action(source, target, frame_range=(1, 60))
print(action.name, report["leg_ratio"])
```

Use `rig, _, report = meldor.extract_humanoid(source, bake=False)` for the skeleton alone or set `bake=True` to include the current motion. The script preserves your selection. It uses the source placement at the first frame of the requested motion, or at the current frame for a skeleton alone.

To extract a group of imported takes, start with the current action. Meldor checks the actions stashed on the rig, the rig prefix in action names or the slot name, depending on how they were imported. It skips actions used by other objects and those with channels for missing bones.

```python
takes = meldor.related_humanoid_actions(source)
if len(takes) > 1:
    rig, clips, report = meldor.extract_humanoid_actions(source, takes)
    for item in report["actions"]:
        print(item["source"], item["action"], item["frames"])
```

For a subset, pass the actions in the order you want. Each action needs one object slot and at least one bone transform curve. If it also has shape key slots, only the rig is extracted. The shape keys remain on their original meshes and the report sets `shape_keys_omitted`.

Each take plays on its own. The batch skips other tracks, strip speed and repeats, rig drivers and constraints. To capture a combined pose, extract just the current motion. If a take fails, the operation removes the rig and actions created by that call.

`meldor.humanoid_map(parents)` takes a dictionary of bone names and their direct parents. Use `None` for a root. It returns a dictionary from standard joint names to actual names. Supply a custom dictionary in that direction as `mapping` for extraction or as `source_map` and `target_map` for transfer.

Use Z-up rigs with positive, uniform scale. Target bones need quaternion rotation and standard inheritance. If constraints control them, work on an unconstrained copy. Changes to the armature object's position, rotation and scale are excluded. The report sets `object_motion_omitted` when these transforms change during sampling.

### Motion between frames

Use `meldor.humanoid_action_timing(action)` to preview the range and sample count. The `frames` field counts whole frames in the range. The `samples` field includes subframes. A 30 fps clip imported into a 24 fps scene can have keys every 0.8 frames. In that case the transfer samples every fifth of a frame and keeps the scene frame rate.

Each action can contain up to 4,096 samples. If the keys do not fit a small regular subdivision, the transfer uses whole frames and the original key times. Passing an explicit `frame_range` samples only whole frames, including both endpoints.

## Adjust body weights to a motion

If the outside of an elbow stretches too far, start by selecting the action that bends the arm. Mute any NLA strips on the rig so the action plays on its own. In Object Mode, select the body mesh and choose **Object → Clean Up → Refine Humanoid Skin Motion**.

Meldor fits 24 evenly spaced poses by default. It also checks the whole frames and key times between them. An improvement produces a preview copy. The original body and clothing keep their weights. Renders still use the original body.

If the body needs to work across several actions, turn on **Fit multiple actions**. The first row is the active action. Select others on the same rig. For example, climbing up and down a ladder, turning and falling use four sets of 24 poses by default. The limits are eight actions and 96 fit poses in total. Meldor checks every selected action and produces a single preview with shared weights.

The option appears when Meldor finds other actions for the same rig. Use an independent rig without constraints or drivers. Each action starts from the rest pose so joints without keys do not inherit the previous motion. Check any unselected actions separately.

Pause at the pose you want to inspect and choose **Compare Motion Weights** in the same menu. If you have several previews, select the original body and pick a preview by action name and sample count. Switch actions to see how a fit for walking holds up in a different motion.

Use the basis shape and a linear Armature modifier driven by vertex groups. The fit moves weight between common bones that already influence each vertex. It preserves secondary bone weights and skips hidden vertices, coincident seam vertices and vertices in locked groups.

The check measures how much each edge changes length under the armature. At each tested pose, the largest stretch, largest contraction and root mean square error across all edges must stay the same or improve. Check clothing intersections and the silhouette after later modifiers separately.
