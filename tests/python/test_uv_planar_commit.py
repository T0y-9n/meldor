# SPDX-License-Identifier: GPL-3.0-or-later
"""A rejected planar batch must leave the live mesh untouched."""
import bpy
from meldor import dispatch, mesh_support


def state(mesh):
    return (
        mesh.uv_layers.active_index,
        [(layer.name, [tuple(uv.vector) for uv in layer.uv]) for layer in mesh.uv_layers],
        [poly.use_smooth for poly in mesh.polygons],
        [edge.use_edge_sharp for edge in mesh.edges],
        [tuple(vert.co) for vert in mesh.vertices],
    )


def run(command_name):
    mesh = bpy.data.meshes.new("Existing")
    mat = bpy.data.materials.new("Plane")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2), (0, 2, 3)])
    mesh.materials.append(mat)
    original = dispatch.binary_query

    def reject(command, payload):
        assert command == command_name
        # Advertise one corner over the per-request cap.
        request = bytearray(payload)
        offset = 8 if command == "uv_indexed 2" else 60
        request[offset:offset+4] = (4194305).to_bytes(4, "little")
        return original(command, bytes(request))

    try:
        seed = mesh.uv_layers.new(name="Keep")
        seed.uv[0].vector = (-0.25, 1.75)
        mesh.polygons[0].use_smooth = True
        before = state(mesh)
        dispatch.binary_query = reject
        try:
            mesh_support.uv_and_edges(mesh, [False, True])
        except ValueError as error:
            assert "Invalid UV batch" in str(error)
        else:
            raise AssertionError("Expected rejection")
        finally:
            dispatch.binary_query = original
        assert state(mesh) == before, "Rejected projection changed mesh"
        mesh_support.uv_and_edges(mesh, iter([False]))
        after = state(mesh)
        assert after[1][0] == before[1][0]
        assert after[1][1][0] == "UVMap"
        assert after[1][1][1][:3] == [(0, 0), (1, 0), (1, 1)]
        assert after[1][1][1][3:] == before[1][0][1][3:]
        assert after[2] == [False, False]
        print("PASS rejected projection unchanged and subsequent projection valid")
    finally:
        dispatch.binary_query = original
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(mat)


if __name__ == "__main__":
    run("uv_indexed 2")
    limit = dispatch.UV_BATCH_CORNERS
    try:
        dispatch.UV_BATCH_CORNERS = 4
        run("uv_planar 1")
    finally:
        dispatch.UV_BATCH_CORNERS = limit

