# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise complete faces, a split n-gon and rejection of a later request."""
import bpy
from meldor import dispatch, mesh_support, parts


def run():
    limit, native = dispatch.UV_BATCH_CORNERS, dispatch.binary_query
    assert limit == 4194304
    material = bpy.data.materials.new("Batch")
    meshes = []
    calls = []

    def query(command, data):
        calls.append(command)
        return native(command, data)

    def capture(mesh):
        return ([tuple(v.vector) for v in mesh.uv_layers.active.uv],
                [f.use_smooth for f in mesh.polygons],
                [e.use_edge_sharp for e in mesh.edges])

    box = dict(v=[(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (1, 1, 0), (2, 1, 0)],
               f=[(0, 1, 4, 3), (1, 2, 5, 4)], smooth=[False, True])
    ngon = dict(v=[(0, 0, 0), (1, -1, 0), (2, 0, 0), (3, 1, 0),
                   (2, 2, 0), (1, 3, 0), (0, 2, 0)],
                f=[(6, 5, 4, 3, 2, 1, 0)], smooth=[False])
    try:
        dispatch.binary_query = query
        for raw in (box, ngon):
            data = dict(raw, uv_offset=(-0.21, 0.37))
            dispatch.UV_BATCH_CORNERS = limit
            expected = capture(parts._make_mesh("Single", data, material, meshes))
            dispatch.UV_BATCH_CORNERS = 6
            calls.clear()
            actual = capture(parts._make_mesh("Split", data, material, meshes))
            assert actual == expected
            assert calls == ["uv_planar 1"] * 2 + ["uv_offset 1"] * 2, calls

        reference = capture(parts._make_mesh("No shift", box, material, meshes))
        for operation in ("uv_planar 1", "uv_offset 1"):
            calls.clear()

            def reject_second(command, data):
                if command == operation and calls.count(command) == 1:
                    return native(command, b"\x00")
                return query(command, data)

            dispatch.binary_query = reject_second
            try:
                parts._make_mesh("Reject", dict(box, uv_offset=(2, 3)), material, meshes)
            except ValueError as error:
                assert "Invalid UV batch" in str(error)
            else:
                raise AssertionError(operation)
            finally:
                dispatch.binary_query = query
            if operation == "uv_offset 1":
                assert capture(meshes[-1]) == reference
            else:
                assert len(meshes[-1].uv_layers) == 0
            assert capture(parts._make_mesh("Retry", box, material, meshes)) == reference
        print("PASS UV batches and late rejection")
    finally:
        dispatch.binary_query = native
        dispatch.UV_BATCH_CORNERS = limit
        for mesh in meshes:
            bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(material)


if __name__ == "__main__":
    run()

