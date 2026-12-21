# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect or clean a base mesh in Object Mode / 元のメッシュを点検または掃除する。"""

import bpy

from . import generating_objects as shared
from .mesh_cleanup import cleanup_mesh


def cleanup_object(obj, *, operation, fill_material=0, context=None, **options):
    """Return (new_object, result), or (None, result) for inspection.

    Distances use source-local coordinates. On fill_holes, fill_material is a
    zero-based material slot (0 also works on a mesh without slots). The report
    identifies new faces and their flat loop indices in every UV map. These
    corners have placeholder UVs (0, 0), and require unwrapping if maps exist.

    距離は元のローカル座標単位。穴埋めの材質枠は0始まりで、枠がなければ0。
    新規面と各UVマップ共通の角番号を返す。新規角のUVは仮の (0, 0)。
    UVマップがある場合は展開が必要。検査だけの場合は新しい物体を作らない。
    """
    context = bpy.context if context is None else context
    inspect = operation == "check"
    source, layers = shared._input(obj, context, require_writable=not inspect)
    if "uvs" in options or "sharp" in options:
        raise ValueError(shared._text("UV maps and sharp edges come from the source mesh.",
                                      "UVマップとシャープ辺は元のメッシュから取得します。"))
    if type(fill_material) is not int or fill_material < 0 or (operation != "fill_holes" and fill_material):
        raise ValueError(shared._text("Choose a non-negative material slot for Fill Holes.",
                                      "穴埋めの材質枠は0以上の整数で指定してください。"))

    if not inspect:
        matrix = shared._world_pose(obj, context)
        materials, slots, settings = shared._material_settings(obj, source)
        if operation == "fill_holes" and fill_material >= max(1, len(slots)):
            raise ValueError(shared._text("The hole-fill material slot does not exist.",
                                          "指定された穴埋め用の材質枠がありません。"))

    positions, faces, uvs, sharp = shared._geometry(source, layers)
    result = cleanup_mesh(positions, faces, operation=operation, uvs=uvs, sharp=sharp, **options)
    if inspect:
        return None, result

    vertices, faces, uvs, sharp, sources = shared._generated(
        result, len(settings), len(layers), allow_new_faces=operation == "fill_holes")
    new_faces = []
    new_uv_corners = []
    corner = 0
    face_settings = []
    for i, (face, origin) in enumerate(zip(faces, sources, strict=True)):
        if origin is None:
            new_faces.append(i)
            if layers:
                new_uv_corners.extend(range(corner, corner + len(face)))
            face_settings.append((fill_material, False))
        else:
            face_settings.append(settings[origin])
        corner += len(face)
    if operation == "fill_holes":
        shared._valid_output(len(new_faces) == result["changes"]["added_faces"], "added_faces")
    shared._valid_output(all(tuple(layer[i]) == (0, 0) for layer in uvs for i in new_uv_corners),
                         "new UV corners")
    report = dict(result, new_faces=new_faces, new_uv_corners=new_uv_corners,
                  uv_unwrap_required=bool(new_uv_corners))
    created = shared._build_object(
        obj, context, shared._text("Cleanup", "掃除"), matrix, layers,
        (vertices, faces, uvs, sharp), face_settings, materials, slots)
    return created, report
