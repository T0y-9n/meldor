# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise Meldor recipe UV writes with Blender's current corner API.

Run from the Blender source checkout with:
  blender --background --factory-startup --python meldor_recipe_uv_bulk.py -- --source-root <source>
"""

from __future__ import annotations

from array import array
import argparse
import importlib
from pathlib import Path
import sys


def raw_mesh(uvs: list[tuple[float, float]]) -> dict:
    import numpy as np
    return {
        "positions": np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], dtype="<f8"),
        "starts": np.array([0, 3, 6], dtype="<u4"),
        "corners": np.array([0, 1, 2, 0, 2, 3], dtype="<u4"),
        "slots": [],
        "materials": np.zeros(2, dtype="<u4"),
        "smooth": np.zeros(2, dtype="u1"),
        "uvs": np.asarray(uvs, dtype="<f8").reshape(-1, 2),
        "sharp": np.empty((0, 2), dtype="<u4"),
        "seams": np.empty((0, 2), dtype="<u4"),
        "normals": np.empty((0, 3), dtype="<f8"),
        "face_sources": np.array([(0, 0), (0, 1)], dtype="<u8"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    modules = (args.source_root / "scripts" / "modules").resolve()
    if not (modules / "meldor" / "recipe.py").is_file():
        raise SystemExit(f"Meldor source not found under {args.source_root}")
    sys.path.insert(0, str(modules))

    import bpy
    from meldor.recipe import _build_packed
    recipe_module = importlib.import_module("meldor.recipe")

    if Path(recipe_module.__file__).resolve() != modules / "meldor" / "recipe.py":
        raise SystemExit(f"Imported unexpected Meldor recipe module: {recipe_module.__file__}")

    # Each face corner has its own UV. Vertex 0 is shared by both faces and
    # deliberately has different UV coordinates in the two face corners.
    expected = array("f", (v for pair in ((0, 0), (1, 0), (1, 1), (.2, .8), (1, 1), (0, 1)) for v in pair))
    for name, uvs in (
        ("with_uv", [(0, 0), (1, 0), (1, 1), (.2, .8), (1, 1), (0, 1)]),
        ("without_uv", []),
    ):
        meshes = []
        mesh = None
        try:
            mesh = _build_packed("Meldor recipe UV test " + name, raw_mesh(uvs), meshes, [], {})
            if name == "with_uv":
                layer = mesh.uv_layers.get("UVMap")
                if layer is None or len(layer.uv) != len(expected) // 2:
                    raise AssertionError("UVMap was not created for all mesh corners")
                actual = array("f", [0.0]) * len(expected)
                layer.uv.foreach_get("vector", actual)
                if actual != expected:
                    raise AssertionError(f"UV corner order or values changed: {list(actual)}")
                if actual[0:2] == actual[6:8]:
                    raise AssertionError("shared vertex did not retain distinct per-face UVs")
            elif len(mesh.uv_layers) != 0:
                raise AssertionError("a UV layer was created for empty UV input")
        finally:
            if mesh is not None:
                bpy.data.meshes.remove(mesh)

    print("OK: _build_packed preserves UV corner values, shared-point seams, and empty input")


if __name__ == "__main__":
    main()
