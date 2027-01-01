# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise compiled UV commands and track actual calls from Meldor."""
from collections import Counter
from struct import pack, unpack

import bpy
from meldor import dispatch, normal_image, parts


def test():
    calls = Counter()
    original = dispatch.binary_query

    def count(command, payload):
        response = original(command, payload)
        calls[command] += 1
        return response

    material = bpy.data.materials.new("UV integration")
    meshes = []
    obj = None
    dispatch.binary_query = count
    try:
        raw = dict(v=[(1, 1, 0), (3, 1, 0), (3, 2, 0), (1, 2, 0)],
                   f=[(0, 1, 2, 3)], smooth=[False], uv_offset=(0.25, -0.125))
        mesh = parts._make_mesh("Integrated", raw, material, meshes)
        obj = bpy.data.objects.new("Integrated", mesh)
        bpy.context.scene.collection.objects.link(obj)
        expected = [(0.25, -0.125), (1.25, -0.125), (1.25, 0.875), (0.25, 0.875)]
        assert [tuple(x.vector) for x in mesh.uv_layers.active.uv] == expected
        graph = bpy.context.evaluated_depsgraph_get()
        _, faces, uv, name = normal_image._surface(obj, graph, target=True)
        assert name == "UVMap" and len(faces) == 2
        assert uv == [[expected[i] for i in face] for face in faces]
        # Check both previous input formats as well as the live indexed path.
        header = pack("<6d", 0, 0, 0, 1, 1, 0)
        points = pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        planar = header + pack("<3fI", 0, 0, 1, 3) + points
        indexed = header + pack("<III", 3, 1, 3) + points + pack("<3f5I", 0, 0, 1, 0, 3, 0, 1, 2)
        for cmd, data in (("uv_planar 1", planar), ("uv_indexed 1", indexed)):
            assert list(dispatch.uv_vectors(cmd, data, 3)) == [0, 0, 1, 0, 0, 1]
        assert calls == {"uv_indexed 2": 1, "uv_edge_geometry 1": 1, "uv_indexed 1": 1,
                         "uv_planar 1": 1, "uv_offset 1": 1, "uv_triangles 1": 1}, calls
        print("PASS native dispatch", dict(calls))
    finally:
        dispatch.binary_query = original
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in meshes:
            bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(material)

    # The first format returns angle candidates. The second returns the final sharp marks.
    edges = pack("<12I2B", 5, 2, 6, 0, 3, 6, 0, 1, 2, 2, 3, 4, 1, 1)
    normals = pack("<6f", 0, 0, 1, 0, 0, 1)
    assert original("uv_edge_faces 1", edges) == "00100"
    assert original("uv_edge_faces 2", edges + normals + bytes(5)) == "11011"
    assert original("uv_edge_faces 2", edges + normals + bytes([0, 0, 1, 0, 0])) == "11111"
    for bits, expected_mask in ((0x3f5a3f0b, "11111"), (0x3f5a3f0c, "11011"), (0x3f5a3f0d, "11011")):
        z, = unpack("<f", pack("<I", bits))
        vectors = pack("<6f", 0, 0, 1, (1 - z*z)**0.5, 0, z)
        assert original("uv_edge_faces 2", edges + vectors + bytes(5)) == expected_mask
    print("PASS both edge formats, existing marks and threshold")

    for cmd, payload in (
        ("uv_edge_faces 2", edges + normals + bytes(4)),
        ("uv_edge_faces 2", edges + normals + bytes([0, 0, 2, 0, 0])),
        ("uv_indexed 1", indexed[:-1]),
        ("uv_indexed 2", indexed[48:-1]),
        ("uv_edge_faces 1", pack("<III", 4, 1, 4)),
        ("uv_offset 1", pack("<ddf", 1, 2, 0.0)),
        ("uv_triangles 1", pack("<IffIII", 1, 0.0, 1.0, 0, 1, 0)),
        ("uv_planar 1", pack("<6d3fI", 0, 0, 0, 1, 1, 1, 0, 0, 1, 3)),
    ):
        try:
            original(cmd, payload)
        except ValueError as exc:
            assert "Invalid UV batch" in str(exc), str(exc)
        else:
            raise AssertionError(cmd)
    assert list(dispatch.uv_vectors("uv_offset 1", pack("<ddff", 0.25, 0.0, 0.25, 0.5), 1)) == [0.5, 0.5]
    print("PASS malformed UV requests and subsequent valid offset")


if __name__ == "__main__":
    test()

