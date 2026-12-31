# SPDX-FileCopyrightText: 2025 Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later */

import unittest

import bpy
from mathutils import Vector


class ClosestPointOnMeshTest(unittest.TestCase):
    def test_function_finds_closest_point_successfully(self):
        """Test that attempting to find the closest point succeeds and returns the correct location."""

        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.mesh.primitive_cube_add()
        ret_val = bpy.context.scene.objects[0].closest_point_on_mesh(Vector((0.0, 0.0, 2.0)))
        self.assertTrue(ret_val[0])
        self.assertEqual(ret_val[1], Vector((0.0, 0.0, 1.0)))


class JoinUVsTest(unittest.TestCase):
    def _new_quad_object(self, name):
        mesh = bpy.data.meshes.new(name + "Mesh")
        mesh.from_pydata(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)],
            [],
            [(0, 1, 2, 3)],
        )
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def test_transfer_to_multiple_targets_with_and_without_uv_maps(self):
        import array

        bpy.ops.wm.read_factory_settings(use_empty=True)
        source = self._new_quad_object("Source")
        existing_target = self._new_quad_object("ExistingTarget")
        empty_target = self._new_quad_object("EmptyTarget")

        source_uv = source.data.uv_layers.new(name="SourceUV")
        expected = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
        source_uv.uv.foreach_set("vector", array.array("f", expected))

        existing_uv = existing_target.data.uv_layers.new(name="KeepThisUV")
        existing_uv.uv.foreach_set("vector", array.array("f", [0.0] * 8))

        for obj in (source, existing_target, empty_target):
            obj.select_set(True)
        bpy.context.view_layer.objects.active = source

        result = bpy.ops.object.join_uvs()
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(existing_target.data.uv_layers.active.name, "KeepThisUV")
        self.assertEqual(len(existing_target.data.uv_layers), 1)
        self.assertEqual(empty_target.data.uv_layers.active.name, "UVMap")
        for target in (existing_target, empty_target):
            actual = array.array("f", [0.0] * 8)
            target.data.uv_layers.active.uv.foreach_get("vector", actual)
            for actual_value, expected_value in zip(actual, expected):
                self.assertAlmostEqual(actual_value, expected_value, places=6)


if __name__ == '__main__':
    import sys
    sys.argv = [__file__] + (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    unittest.main()
