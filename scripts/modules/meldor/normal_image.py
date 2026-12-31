# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake a packed tangent-space image without changing a mesh or its materials."""

from array import array
import json
from pathlib import Path

import bpy

from .shading import bake_normal_map


def _surface(obj, graph, uv_name=None, *, target=False):
    if obj is None or obj.type != 'MESH' or obj.mode != 'OBJECT':
        raise ValueError("Choose two meshes in Object Mode")
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    try:
        matrix = evaluated.matrix_world
        if abs(matrix.to_3x3().determinant()) < 1e-15:
            raise ValueError("Cannot bake a mesh with a singular transform")
        mesh.calc_loop_triangles()
        points = [tuple(matrix @ v.co) for v in mesh.vertices]
        faces = [tuple(f.vertices) for f in mesh.loop_triangles]
        if not target:
            return points, faces
        layer = mesh.uv_layers.get(uv_name) if uv_name else mesh.uv_layers.active
        if not layer:
            raise ValueError("The active target needs a UV map")
        from struct import pack
        import sys
        from .dispatch import uv_vectors

        coords = array("f", [0.0]) * (len(layer.uv) * 2)
        if coords:
            layer.uv.foreach_get("vector", coords)
        loops = array("I", (i for tri in mesh.loop_triangles for i in tri.loops))
        if sys.byteorder != "little":
            coords.byteswap()
            loops.byteswap()
        request = pack("<I", len(layer.uv)) + coords.tobytes() + loops.tobytes()
        ordered = iter(uv_vectors("uv_triangles 1", request, len(loops)))
        uv = [[(next(ordered), next(ordered)) for _ in range(3)] for _ in faces]
        return points, faces, uv, layer.name
    finally:
        evaluated.to_mesh_clear()


def _pixels(normals, width, height, margin):
    # Grow one ring at a time. A gap never consumes a newly filled neighbour
    # in the same step, and texels belonging to another island remain intact.
    pixels = array('f', (0.5, 0.5, 1.0, 1.0)) * len(normals)
    written = bytearray(len(normals))
    for i, normal in enumerate(normals):
        if normal is not None:
            written[i] = 1
            for j in range(3):
                pixels[4 * i + j] = max(0.0, min(1.0, (normal[j] + 1) * 0.5))
    covered = sum(written)
    if margin and covered < len(written):
        frontier = range(len(written))
        for ring in range(margin):
            added = []
            for i in frontier:
                if written[i] != ring + 1:
                    continue
                x = i % width
                for j in (i - width, i + width, i - 1 if x else -1, i + 1 if x + 1 < width else -1):
                    if 0 <= j < len(written) and not written[j]:
                        pixels[4*j:4*j+4] = pixels[4*i:4*i+4]
                        written[j] = ring + 2
                        added.append(j)
            if not added:
                break
            frontier = added
    return pixels, covered, len(written) - written.count(0) - covered


def bake_object(high, low, *, context=None, uv_map=None, width=256, height=256,
                mode=1, max_distance=None, margin=2, name=None):
    """Project two evaluated world-space meshes into one packed, linear +Y normal map."""
    if high == low:
        raise ValueError("Choose separate source and target meshes")
    if type(margin) is not int or not 0 <= margin <= 32:
        raise ValueError("Margin must be between 0 and 32 pixels")
    context = context or bpy.context
    if any(not ob or context.view_layer.objects.get(ob.name) != ob for ob in (low, high)):
        raise ValueError("Both meshes must be in the active view layer")
    graph = context.evaluated_depsgraph_get()
    positions, triangles = _surface(high, graph)
    target, faces, uvs, layer = _surface(low, graph, uv_map, target=True)
    values = bake_normal_map(positions, triangles, target, faces, uvs, width=width, height=height,
                             mode=mode, max_distance=max_distance)
    pixels, count, padded = _pixels(values, width, height, margin)
    image = bpy.data.images.new(name or low.name + " · Normal", width=width, height=height,
                                alpha=False, float_buffer=False, is_data=True)
    try:
        image.colorspace_settings.name = "Non-Color"
        image.pixels.foreach_set(pixels)
        image.update()
        image.file_format = 'PNG'
        image.use_fake_user = True
        image["meldor_bake"] = json.dumps(dict(
            source=high.name, target=low.name, uv=layer, width=width, height=height,
            source_triangles=len(triangles), target_triangles=len(faces),
            covered=count, padded=padded, margin=margin, max_distance=max_distance,
        ), allow_nan=False)
        image.pack()
        if image.packed_file is None:
            raise ValueError("Could not pack the normal map")
        return image
    except Exception:
        bpy.data.images.remove(image)
        raise


def save_normal(image, path):
    """Extract a baked PNG without touching the original or replacing a file."""
    path = Path(path).expanduser()
    if path.suffix.lower() != '.png' or not path.parent.is_dir():
        raise ValueError("Choose a PNG file in an existing directory")
    if "meldor_bake" not in image or image.packed_file is None or image.is_dirty:
        raise ValueError("Expected an unmodified packed normal map")
    data = image.packed_file.data
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Packed data is not a PNG")
    with path.open("xb") as target:
        target.write(data)
    return path
