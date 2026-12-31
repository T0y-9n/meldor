# SPDX-License-Identifier: GPL-2.0-or-later

"""Run in a fresh background session with --factory-startup --python-exit-code 1."""

import math

import bmesh
import bpy


def test_large_fans():
    # Four separate islands with alternating winding. The last triangle places this
    # mesh just beyond the optimized path and exercises ordinary UV connectivity.
    centers = [(0.0, 0.0), (4.0, 5.0), (-2.0, 5.0), (4.0, 1.0)]
    sizes = [16384, 16384, 16384, 16385]
    vertices = []
    triangles = []
    uvs = []
    for group, ((x, y), count) in enumerate(zip(centers, sizes)):
        center = len(vertices)
        vertices.append((x, y, 1.0))
        for i in range(count):
            angle = 2 * math.pi * i / count
            vertices.append((x + math.cos(angle), y + math.sin(angle), 0.0))
        for i in range(count):
            triangle = [center, center + i + 1, center + (i + 1) % count + 1]
            if group % 2:
                triangle.reverse()
            triangles.append(triangle)
            for v in triangle:
                uvs.extend(vertices[v][:2])

    bpy.ops.object.select_all(action='DESELECT')
    settings = bpy.context.tool_settings
    settings.use_uv_select_sync = True
    settings.mesh_select_mode = (False, False, True)
    mesh = bpy.data.meshes.new('Fans')
    mesh.from_pydata(vertices, [], triangles)
    mesh.uv_layers.new(name='UV').uv.foreach_set('vector', uvs)
    obj = bpy.data.objects.new('Fans', mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')

    def snapshot():
        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.loops.layers.uv.active
        return [(tuple(loop[layer].uv), loop.vert.index, face.select, face.hide,
                 loop.uv_select_vert, loop.uv_select_edge)
                for face in bm.faces for loop in face.loops]

    before = snapshot()
    margin = 0.03125
    result = bpy.ops.uv.arrange_islands(
        initial_position='CURSOR', axis='X', align='CENTER', order='LARGE_TO_SMALL', margin=margin)
    after = snapshot()
    assert result == {'FINISHED'}
    assert len(before) == len(after) == 3 * sum(sizes)
    assert any(a[0] != b[0] for a, b in zip(before, after))
    assert all(a[1:] == b[1:] for a, b in zip(before, after))

    # Every island must move rigidly, remain vertically centered and retain its margin.
    offsets = []
    first = 0
    for count in sizes:
        end = first + 3 * count
        dx, dy = (after[first][0][i] - before[first][0][i] for i in (0, 1))
        for j in range(first, end):
            assert abs((after[j][0][0] - before[j][0][0]) - dx) < 2e-6
            assert abs((after[j][0][1] - before[j][0][1]) - dy) < 2e-6
        xs, ys = zip(*(row[0] for row in after[first:end]))
        assert abs(min(ys) + max(ys)) < 2e-6
        offsets.append((min(xs), max(xs)))
        first = end
    offsets.sort()
    assert abs(offsets[0][0]) < 2e-6
    for left, right in zip(offsets, offsets[1:]):
        assert abs(right[0] - left[1] - margin) < 2e-6
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.meshes.remove(mesh)
    print('PASS UV arrangement of four large fans')


if __name__ == "__main__":
    test_large_fans()
