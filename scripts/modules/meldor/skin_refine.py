# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample Blender's evaluated rig and refine only the selected base mesh."""

import io
import math
import struct
import bpy

from .motion_action import _assign_take, _names, _object_slot, _set_time, _samples, related_humanoid_actions
from .skin_motion import _LIMIT, _budget, _call, _check, _index, _need, _scalar, _seq, _text, _value
from .skin_repair import _preview, _skin_input


def _bone_table(obj, context, mapping, inspect_only):
    rig, groups = _skin_input(obj, context, inspect_only)
    _need(context.view_layer.objects.get(rig.name) == rig and rig.data.pose_position == 'POSE',
          "The armature must be in the view layer and use the current pose",
          "現在のビューレイヤーでポーズ位置の骨格を使ってください")
    mod = next(m for m in obj.modifiers if m.type == 'ARMATURE' and m.show_viewport)
    _need(not mod.use_deform_preserve_volume and
          all(rig.data.bones[g.name].bbone_segments == 1 for g in groups.values()),
          "Use linear skinning without segmented bones",
          "この調整はボーンを分割しない線形変形で使えます")
    for m in obj.modifiers:
        if m == mod:
            break
        _need(not m.show_viewport or m.type == 'COLLISION',
              "Place the armature before geometry changes",
              "形を変えるモディファイアーの前に骨格を置いてください")
    match = _names(rig, mapping)
    common = set(match.values())
    names = tuple(g.name for g in groups.values() if g.name in common)
    count = len(names)
    _need(count >= 2, "No common deform groups", "共通の変形用グループが足りません")
    names += tuple(g.name for g in groups.values() if g.name not in common)
    return rig, groups, names, count


def _write_mesh(stream, obj, groups, names, count, protected, exclude):
    mesh = obj.data
    index = {b: i for i, b in enumerate(names)}
    table = {j: index[g.name] for j, g in groups.items()}
    locked = {j for j, g in groups.items() if g.lock_weight or g.name in exclude}
    blocked = {_index(v, len(mesh.vertices)) for v in _seq(protected, 0, len(mesh.vertices))}
    # A split seam must stay sewn even when the two sides have different neighbours.
    positions = {}
    rows = []
    unresolved = heavy = 0
    for v in mesh.vertices:
        p = tuple(v.co)
        other = positions.setdefault(p, v.index)
        if other != v.index:
            blocked.update((v.index, other))
        weights = {}
        if v.hide:
            blocked.add(v.index)
        for g in v.groups:
            if g.group not in table:
                continue
            w = g.weight
            _need(0.0 <= w <= 1.0, "Invalid weight", "重みが範囲外です")
            if g.group in locked:
                blocked.add(v.index)
            if w > 0:
                weights[table[g.group]] = w
        _need(len(weights) <= 32, "Too many influences", "1点の変形用の重みは32個までです")
        if not weights or sum(weights.values()) < 1e-5:
            unresolved += 1
            blocked.add(v.index)
        elif sum(k < count for k in weights) > 4:
            heavy += 1
            blocked.add(v.index)
        rows.append(weights)
    for v, row in enumerate(rows):
        stream.write("".join(" " + _scalar(x, -1e6, 1e6) for x in mesh.vertices[v].co))
        stream.write(f" {int(v in blocked)} {len(row)}")
        for k, value in row.items():
            stream.write(f" {k} {_scalar(value)}")
        _budget(stream)
    for edge in mesh.edges:
        a, b = edge.vertices
        stream.write(f" {a} {b}")
    _budget(stream)
    return rows, blocked, unresolved, heavy


def _independent(obj, rig):
    anim = rig.animation_data
    if (obj.animation_data or obj.data.animation_data or rig.data.animation_data
            or obj.constraints or rig.constraints or rig.parent or (obj.data.shape_keys and obj.data.shape_keys.animation_data)
            or obj.parent not in (None, rig) or obj.parent_type != 'OBJECT'
            or anim.drivers
            or any(b.constraints for b in rig.pose.bones)):
        return False
    return True


def _write_frame(stream, arm, names, to_mesh):
    to_rig = to_mesh.inverted()
    for name in names:
        bone = arm.pose.bones[name]
        transform = to_mesh @ bone.matrix @ bone.bone.matrix_local.inverted() @ to_rig
        for i in range(3):
            stream.write("".join(" " + _scalar(x, -1e6, 1e6) for x in transform[i]))
    _budget(stream)


def _isolated(stream, context, obj, rig, names, times, *, take=None, checks=None):
    # The pose has no external dependencies. Do not evaluate unrelated cloth,
    # drivers and geometry for every sample of the action.
    scene = bpy.data.scenes.new("Motion sample")
    arm = None
    try:
        scene.render.fps = context.scene.render.fps
        scene.render.fps_base = context.scene.render.fps_base
        scene.render.frame_map_old = context.scene.render.frame_map_old
        scene.render.frame_map_new = context.scene.render.frame_map_new
        arm = rig.copy()
        if take is not None:
            _assign_take(arm, *take)
        scene.collection.objects.link(arm)
        arm.hide_viewport = False
        layer = scene.view_layers[0]
        with context.temp_override(scene=scene, view_layer=layer):
            graph = context.evaluated_depsgraph_get()
            for i, t in enumerate(times):
                _set_time(scene, t)
                pose = arm.evaluated_get(graph)
                world = pose.matrix_world
                if obj.parent == rig:
                    mesh = world @ obj.matrix_parent_inverse @ obj.matrix_basis
                else:
                    mesh = obj.matrix_world
                output = checks[1] if checks and i >= checks[0] else stream
                _write_frame(output, pose, names, mesh.inverted() @ world)
    finally:
        if arm is not None:
            bpy.data.objects.remove(arm, do_unlink=True)
        bpy.data.scenes.remove(scene)


def _basis(keys):
    _need(not keys or (keys.use_relative and
          all(k.mute or k.value == 0 for k in list(keys.key_blocks)[1:])),
          "Use the basis shape for all samples",
          "すべての時点で基準の形状を使ってください")


def _poses(stream, context, obj, rig, names, times):
    if _independent(obj, rig):
        _basis(obj.data.shape_keys)
        _isolated(stream, context, obj, rig, names, times)
        return
    scene = context.scene
    old = scene.frame_current, scene.frame_subframe
    try:
        for t in times:
            _set_time(scene, t)
            graph = context.evaluated_depsgraph_get()
            mesh = obj.evaluated_get(graph)
            arm = rig.evaluated_get(graph)
            _basis(mesh.data.shape_keys)
            _write_frame(stream, arm, names, mesh.matrix_world.inverted() @ arm.matrix_world)
    finally:
        scene.frame_set(old[0], subframe=old[1])


def _parse(reply, times, names, count, rows, blocked):
    head = reply[0]
    _check(len(head) == 5 and len(reply) > len(times))
    samples, eligible, limited, total = map(int, head[1:])
    _check(samples == len(times) and 0 <= limited <= eligible <= len(rows) - len(blocked)
           and 0 <= total <= eligible)
    details = []
    for t, record in zip(times, reply[1:]):
        _check(len(record) == 7 and record[0] == "error")
        metrics = tuple(_value(word) for word in record[1:])
        before, after = metrics[:3], metrics[3:]
        _check(all(y <= x + 1e-10 * max(*before, 1e-9) for x, y in zip(before, after)))
        details.append((t, before, after))
    raw = {}
    for line in reply[samples+1:]:
        _check(len(line) == 4 and line[0] == "set")
        v, k = int(line[1]), int(line[2])
        _check(0 <= v < len(rows) and v not in blocked and 0 <= k < count and k in rows[v])
        w = _value(line[3])
        _check(w <= 1.0 and abs(rows[v][k]-w) <= 0.080000001 and k not in raw.setdefault(v, {}))
        raw[v][k] = w
    _check(total == len(raw))
    changes = {}
    for v, row in raw.items():
        _check(1 <= len(row) <= 4 and abs(sum(w-rows[v][k] for k, w in row.items())) <= 1e-9)
        values = tuple((k, struct.unpack("f", struct.pack("f", x))[0]) for k, x in row.items())
        actual = tuple((names[k], w) for k, w in values if w != rows[v][k])
        if actual:
            changes[v] = actual
    before = math.sqrt(sum(a[2]**2 for _, a, b in details) / samples)
    after = math.sqrt(sum(b[2]**2 for _, a, b in details) / samples)
    if not changes or after >= before:
        changes = {}
        after = before
        details = [(t, a, a) for t, a, _ in details]
    return dict(samples=samples, eligible=eligible, limited=limited, changes=changes,
                before_rms=before, after_rms=after, details=tuple(details))


def _take_times(action, slot, samples):
    lo, hi = action.frame_range
    _need(-1048574 <= lo < hi <= 1048574, "Use a nonempty action range",
          "長さのある動作範囲を指定してください")
    fit = tuple(lo + (hi-lo)*i/(samples-1) for i in range(samples))
    return fit + tuple(sorted(set(_samples(action, slot, None)) - set(fit)))


def _takes(rig, obj, additional, samples):
    data = rig.animation_data
    action = data.action
    extra = tuple(_seq(additional, 0, 7))
    _need(type(samples) is int and samples >= 2 and samples*(len(extra)+1) <= 96,
          "Use at least two samples per action and at most 96 in total",
          "調整に使う姿勢は1動作あたり2以上、合計96以下にしてください")
    if not extra:
        slot = data.action_slot
        return [(action, slot, _take_times(action, slot, samples))]
    _need(_independent(obj, rig),
          "For multiple actions, use an independent rig without constraints or drivers",
          "複数の動作には制約やドライバーのない独立した骨格を使ってください")
    _basis(obj.data.shape_keys)
    compatible = set(related_humanoid_actions(rig))
    result = []
    seen = set()
    for a in (action, *extra):
        _need(isinstance(a, bpy.types.Action) and a not in seen,
              "Choose each action once", "同じ動作を重複して指定できません")
        seen.add(a)
        _need(a in compatible, "Choose actions from the same rig",
              "同じ骨格に対応する動作を選んでください")
        slot = _object_slot(a)
        result.append((a, slot, _take_times(a, slot, samples)))
    return result


def _take_report(takes, samples, details):
    offset = len(takes)*samples
    reports = []
    for i, (action, _, times) in enumerate(takes):
        end = offset + len(times) - samples
        rows = details[i*samples:(i+1)*samples] + details[offset:end]
        reports.append(dict(action=action.name, samples=samples, verified=len(rows), details=rows,
                            before_rms=math.sqrt(sum(a[2]**2 for _, a, b in rows) / len(rows)),
                            after_rms=math.sqrt(sum(b[2]**2 for _, a, b in rows) / len(rows))))
        offset = end
    return tuple(reports)


def refine_skin_motion(obj, *, samples=24, protected=(), exclude=(), mapping=None,
                       additional_actions=(), inspect_only=False, context=None):
    """Fit the selected body to the current action, returning (preview or None, report).

    Sample each selected action equally, including both endpoints. Additional
    actions share the same weights and undergo the same per-pose checks.
    Errors describe edge-length changes in mesh coordinates before downstream
    modifiers. Only existing common influences can exchange weight.
    """
    context = context or bpy.context
    rig, groups, names, count = _bone_table(obj, context, mapping, inspect_only)
    data = rig.animation_data
    _need(data and data.action and data.action_slot and not data.use_tweak_mode,
          "Activate an action on the rig outside NLA tweak mode",
          "NLAの調整を終了し、骨格のアクションを選んでください")
    # An NLA strip can move or stretch a take outside its action's time range.
    _need(not data.use_nla or not any(
        not track.mute and any(not strip.mute for strip in track.strips)
        for track in data.nla_tracks),
        "Mute the NLA strips on the rig to check the active action on its own",
        "現在の動作だけを検査するには、骨格のNLAストリップをミュートしてください")
    action = data.action
    takes = _takes(rig, obj, additional_actions, samples)
    multiple = len(takes) > 1
    fit_count = len(takes)*samples
    nv, ne = len(obj.data.vertices), len(obj.data.edges)
    _need(ne and nv*fit_count <= 2_000_000 and ne*fit_count <= 5_000_000,
          "Reduce the sample count or the mesh size",
          "サンプル数かメッシュの大きさを減らしてください")
    _need(all(type(b) is str and b in rig.data.bones for b in _seq(exclude, 0, len(rig.data.bones))),
          "Unknown excluded bone", "除外対象のボーンが見つかりません")
    excluded = set(exclude)
    # Fit each take equally. A longer take contributes more check poses, but
    # does not get a larger share of the fit because of its frame rate.
    times = tuple(t for part in (slice(samples), slice(samples, None))
                  for _, _, ticks in takes for t in ticks[part])
    windows = 2 if multiple else 1
    _need(len(times) <= 4096 and len(names)*len(times) <= 60_000*windows
          and nv*len(times) <= 15_000_000*windows and ne*len(times) <= 35_000_000*windows,
          "Use a shorter action range. No frames were skipped.",
          "検査できる上限を超えました。動作範囲を短くしてください")
    # The dead band is at most 1.5 mm, and at most one fifth of each edge.
    scale = max(obj.matrix_world.to_scale()) * context.scene.unit_settings.scale_length
    _need(1e-8 < scale < 1e8, "Check the model scale", "モデルの倍率を確認してください")
    stream = io.StringIO()
    command = f"skin_refine_set {len(takes)}" if multiple else "skin_refine"
    stream.write(f"{command} {nv} {ne} {len(names)} {count} {fit_count} {len(times)} {_scalar(0.0015/scale, 0, 1e6)}")
    rows, blocked, missing, dense = _write_mesh(stream, obj, groups, names, count, protected, excluded)
    _need(sum(map(len, rows))*len(times) <= 75_000_000, "Use a shorter action range",
          "動作範囲を短くしてください")
    _need(stream.tell() + 17*12*len(names)*len(times) <= _LIMIT,
          "Choose fewer or shorter actions", "動作の数か長さを減らしてください")
    if multiple:
        checks = io.StringIO()
        for a, slot, ticks in takes:
            _isolated(stream, context, obj, rig, names, ticks, take=(a, slot), checks=(samples, checks))
        stream.write(checks.getvalue())
    else:
        _poses(stream, context, obj, rig, names, times)
    report = _parse(_call(stream, "refined"), times, names, count, rows, blocked)
    report.update(vertices=nv, samples=fit_count, verified=len(times), protected=len(blocked),
                  unweighted=missing, dense=dense,
                  action=action.name, common=count,
                  takes=_take_report(takes, samples, report["details"]))
    if inspect_only or not report["changes"]:
        return None, report
    label = _text(f" · {action.name} · {samples} samples", f" · {action.name} · {samples}姿勢")
    if multiple:
        label = _text(f" · {len(takes)} actions × {samples}", f" · {len(takes)}動作 × {samples}姿勢")
    return _preview(obj, context, report["changes"], excluded, label, motion=True), report
