# SPDX-License-Identifier: GPL-3.0-or-later
"""Fill missing bone weights on an independent mesh in the same rig."""

import bpy

from .skin_motion import _need, _seq, _index, _text, skin_gaps


def _skin_input(obj, context, inspect_only):
    _need(isinstance(obj, bpy.types.Object) and obj.type == 'MESH'
          and obj.mode == 'OBJECT' and context.mode == 'OBJECT' and not obj.data.is_editmode
          and context.view_layer.objects.get(obj.name) == obj,
          "Choose a mesh in Object Mode", "オブジェクトモードでメッシュを選んでください")
    _need(obj.library is None and obj.data.library is None and obj.override_library is None
          and obj.data.override_library is None and context.scene.collection.is_editable,
          "Select an editable local mesh", "編集できるローカルメッシュを指定してください")
    _need(type(inspect_only) is bool, "Expected a boolean", "真偽値を指定してください")
    mods = [m for m in obj.modifiers if m.type == 'ARMATURE' and m.show_viewport]
    _need(len(mods) == 1 and mods[0].object is not None and mods[0].use_vertex_groups
          and not mods[0].use_bone_envelopes and not mods[0].vertex_group
          and not mods[0].use_multi_modifier,
          "Use one active armature with vertex groups and no modifier mask",
          "頂点グループで変形するアーマチュアを1つにし、モディファイアーのマスクを外してください")
    rig = mods[0].object
    group = {g.index: g for g in obj.vertex_groups
             if g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
    nv = len(obj.data.vertices)
    _need(0 < nv <= 250_000 and len(obj.data.edges) <= 600_000 and 0 < len(group) <= 4096,
          "Check the mesh size and deform groups", "メッシュの大きさと変形用のグループを確認してください")
    return rig, group


def _preview(obj, context, changes, excluded, label, *, motion=False):
    result = mesh = None
    try:
        mesh = obj.data.copy()
        result = obj.copy()
        result.data = mesh
        result.name = obj.name + label
        result.hide_render = True
        if motion:
            result["_meldor_motion_original"] = obj
        for i, pairs in changes.items():
            for name, value in pairs:
                g = result.vertex_groups[name]
                if g.lock_weight or name in excluded:
                    raise RuntimeError(_text("A protected group changed", "保護されたグループが変わりました"))
                g.add([i], value, 'REPLACE')
        mesh.update()
        context.scene.collection.objects.link(result)
        context.view_layer.update()
        if motion:
            # A copied object inherits the source selection when linked.
            # Keep scripts on the original until they request a comparison.
            result.select_set(False, view_layer=context.view_layer)
            result.hide_set(True, view_layer=context.view_layer)
    except Exception:
        if result is not None:
            bpy.data.objects.remove(result, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise
    return result


def fill_skin_gaps(obj, *, context=None, protected=(), exclude=(), inspect_only=False):
    """Return a preview copy and a report. Keep the source and armature intact.

    The copy shares the rig and material references, keeps its own mesh and
    shape keys, and is excluded from rendering until the user accepts it.
    """
    context = context or bpy.context
    rig, group = _skin_input(obj, context, inspect_only)
    nv = len(obj.data.vertices)
    _need(all(type(k) is str and k in rig.data.bones for k in _seq(exclude, 0, len(rig.data.bones))),
          "Unknown excluded bone", "除外対象のボーンが見つかりません")
    excluded = set(exclude)
    locked = {i for i, g in group.items() if g.lock_weight or g.name in excluded}
    skip = {_index(i, nv) for i in _seq(protected, 0, nv)}
    names = tuple(group)
    local = {k: i for i, k in enumerate(names)}
    weights = []
    for v in obj.data.vertices:
        row = []
        if v.hide:
            skip.add(v.index)
        for g in v.groups:
            if g.group in locked and g.weight > 0:
                skip.add(v.index)
            if g.group in group and g.weight > 0:
                row.append((local[g.group], g.weight))
        weights.append(row)
    plan = skin_gaps(weights, [tuple(e.vertices) for e in obj.data.edges],
                     bone_count=len(group), protected=tuple(skip))
    changes = {i: tuple((group[names[k]].name, w) for k, w in pairs)
               for i, pairs in plan["changes"].items()}
    plan.update(changes=changes, protected=len(skip), vertices=nv)
    if inspect_only or not changes:
        return None, plan

    label = _text(" · Repaired Weights", " · 重みを補間")
    return _preview(obj, context, changes, excluded, label), plan
