# SPDX-License-Identifier: GPL-3.0-or-later
"""Read evaluated poses and write independent, editable actions."""

import math
from array import array
from contextlib import contextmanager

import bpy
from mathutils import Matrix, Vector

from .motion_names import _BODY, _BATCH, _read_batch, humanoid_map
from .skin_motion import _need


def _names(obj, custom):
    return humanoid_map({b.name: b.parent.name if b.parent else None
                         for b in obj.data.bones}, mapping=custom)


def _scale(world):
    size = world.to_3x3().to_scale()
    _need(world.to_3x3().determinant() > 0 and min(size) > 1e-7
          and max(size) < min(size) * 1.0001,
          "Use a positive uniform rig scale", "骨格の倍率は正で全軸同じ値にしてください")
    return sum(size) / 3.0


def _pose(obj, names, world, size, rest):
    data = obj.data.bones if rest else obj.pose.bones
    out = []
    for name in names:
        bone = data[name]
        matrix = world @ (bone.matrix_local if rest else bone.matrix)
        # Strip the object scale exactly once. Leave joint shear for the kernel to reject.
        out.append((tuple(matrix.translation),
                    tuple(tuple(value / size for value in row) for row in matrix.to_3x3())))
    return out


def _channel(bag, path, index, times, column):
    curve = bag.fcurves.new(data_path=path, index=index)
    count = len(column)
    curve.keyframe_points.add(count)
    values = array('f', [0.]) * (count * 2)
    values[0::2] = times
    values[1::2] = column
    curve.keyframe_points.foreach_set("co", values)
    for point in curve.keyframe_points:
        point.interpolation = 'LINEAR'
    curve.update()


def _frame_range(active, frame_range):
    _need(active is not None or frame_range is not None,
          "Activate a source action or give a frame range",
          "移動元のアクションを選ぶか、範囲を指定してください")
    if frame_range is None:
        lo, hi = active.frame_range
        start, end = math.floor(lo + 1e-5), math.ceil(hi - 1e-5)
    else:
        _need(isinstance(frame_range, (tuple, list)) and len(frame_range) == 2,
              "Supply the first and last frames", "開始と終了のコマを指定してください")
        start, end = frame_range
    _need(type(start) is int and type(end) is int and -1048574 <= start <= end <= 1048574
          and end - start < 4096, "Choose between 1 and 4096 frames",
          "1〜4096コマの範囲を指定してください")
    return start, end


def _near(t, value):
    # Imported key times are single precision. Keep a true subframe,
    # but do not turn 239.999985 into an extra sample before frame 240.
    return math.isclose(t, value, rel_tol=1.5e-7, abs_tol=1e-5) and abs(t - value) < 0.001


def _tick(t):
    return round(t) if _near(t, round(t)) else t


def _samples(active, slot, frame_range):
    start, end = _frame_range(active, frame_range)
    if frame_range is not None or not slot:
        return array('f', range(start, end + 1))
    lo, hi = map(_tick, active.frame_range)
    ticks = {lo, hi}
    ticks.update(range(math.ceil(lo), math.floor(hi) + 1))

    def bounded(values):
        inside = {t for t in map(_tick, values) if lo <= t <= hi}
        _need(len(inside) <= 4096, "Choose at most 4096 samples per action",
              "1本あたりの記録点が4096以下になる範囲を指定してください")
        return inside

    for layer in active.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if not bag:
                continue
            for curve in bag.fcurves:
                if curve.mute:
                    continue
                keys = curve.keyframe_points or curve.sampled_points
                if len(keys) > 4096:
                    # A short manual range may cut through a long channel.
                    # Reject overflow without copying the entire channel.
                    ticks = bounded(ticks)
                    for key in keys:
                        t = _tick(key.co[0])
                        if lo <= t <= hi:
                            ticks.add(t)
                            if len(ticks) > 4096:
                                ticks = bounded(ticks)
                elif keys:
                    co = array('f', [0.]) * (len(keys) * 2)
                    keys.foreach_get("co", co)
                    ticks.update(co[::2])
                    if len(ticks) > 4096:
                        ticks = bounded(ticks)
    times = sorted(bounded(ticks))
    # A 30 fps take in a 24 fps scene has keys every 0.8 frames. Sample
    # on the shared 1/5-frame grid without changing the project frame rate.
    for divisor in range(1, 9):
        if not all(_near(t, round(t * divisor) / divisor) for t in times):
            continue
        first, last = round(lo * divisor), round(hi * divisor)
        if last - first < 4096:
            return array('f', (i / divisor for i in range(first, last + 1)))
        break
    return array('f', times)


def _set_time(scene, t):
    base = math.floor(t)
    scene.frame_set(base, subframe=t - base)


def _placement(context, source, frame):
    scene = context.scene
    previous = scene.frame_current, scene.frame_subframe
    try:
        if frame is not None:
            _set_time(scene, frame)
        return source.evaluated_get(context.evaluated_depsgraph_get()).matrix_world.copy()
    finally:
        if frame is not None:
            scene.frame_set(previous[0], subframe=previous[1])


def _capture(context, source, target, names, dst, times):
    scene = context.scene
    prior = scene.frame_current, scene.frame_subframe
    object_motion = False
    columns = [[array('f') for _ in range(7)] for _ in names]
    previous = [None] * len(dst)
    maximum = 0.
    try:
        # Use the first sample for orientation and unit conversion. A different
        # playhead position must not change the baked motion.
        _set_time(scene, times[0])
        deps = context.evaluated_depsgraph_get()
        origin = source.evaluated_get(deps).matrix_world.copy()
        a = origin.copy()
        b = target.evaluated_get(deps).matrix_world.copy()
        sa, sb = _scale(a), _scale(b)
        a.translation = b.translation = Vector((0., 0., 0.))
        rest_a = _pose(source, names, a, sa, True)
        rest_b = _pose(target, dst, b, sb, True)
        leg = 0.5 * sum(math.dist(rest_b[j][0], rest_b[j-1][0]) for j in (11, 12, 19, 20))
        tolerance = leg * 2e-5
        # Rotation/scale live in the linear block. Translation is a distance.
        source_leg = 0.5 * sum(math.dist(rest_a[j][0], rest_a[j-1][0]) for j in (11, 12, 19, 20))
        limits = (sa * 1e-6,) * 3 + (source_leg * 1e-6,)
        for first in range(0, len(times), _BATCH):
            frames = []
            for frame in times[first:first + _BATCH]:
                if frame != times[0]:
                    _set_time(scene, frame)
                obj = source.evaluated_get(deps)
                if not object_motion:
                    matrix = obj.matrix_world
                    object_motion = any(abs(matrix[i][j] - origin[i][j]) > limits[j]
                                        for i in range(3) for j in range(4))
                frames.append(_pose(obj, names, a, sa, False))
            solved, ratio, mode = _read_batch(rest_a, rest_b, frames)
            for row in solved:
                for j, (loc, matrix) in enumerate(row):
                    bone = target.data.bones[dst[j]]
                    shift = Vector(loc)
                    if bone.use_connect:
                        _need(shift.length <= tolerance or math.isclose(shift.length, tolerance, rel_tol=1e-6),
                              f"Connected bone cannot translate: {bone.name}",
                              f"接続したボーンは移動できません（{bone.name}）")
                        shift.zero()
                    if j:
                        maximum = max(maximum, shift.length)
                    q = Matrix(matrix).to_quaternion()
                    if previous[j] is not None and previous[j].dot(q) < 0.0:
                        q.negate()
                    previous[j] = q
                    for column, value in zip(columns[j], (*q, *(shift / sb))):
                        column.append(value)
    finally:
        scene.frame_set(prior[0], subframe=prior[1])
    return columns, {"leg_ratio": ratio, "mode": mode, "max_child_shift": maximum,
                     "object_motion_omitted": object_motion}


def _rest_channels(target, fingers):
    # An action with no finger tracks can inherit the previous grip. A single
    # constant key per local channel is enough for the whole new action.
    if not fingers:
        return []
    tracks_with_drivers = target.animation_data.drivers if target.animation_data else ()
    driven = {d.data_path for d in tracks_with_drivers if not d.mute}
    tracks = []
    for name in fingers:
        bone = target.pose.bones[name]
        if bone.rotation_mode == 'QUATERNION':
            rotation = ("rotation_quaternion", (1., 0., 0., 0.))
        elif bone.rotation_mode == 'AXIS_ANGLE':
            rotation = ("rotation_axis_angle", (0., 0., 1., 0.))
        else:
            rotation = ("rotation_euler", (0., 0., 0.))
        fields = [rotation, ("scale", (1., 1., 1.))]
        if not bone.bone.use_connect:
            fields.append(("location", (0., 0., 0.)))
        channels = [(bone.path_from_id(prop), values) for prop, values in fields]
        _need(not any(path in driven for path, _ in channels) and not any(not c.mute for c in bone.constraints),
              f"{name} is controlled separately. Turn off Reset Fingers to Rest.",
              f"{name} は別の制御を受けています。「指を基準姿勢に戻す」を外してください")
        tracks.extend(channels)
    return tracks


def _write_action(target, bones, columns, times, label, activate, rest_tracks):
    had_tracks = target.animation_data is not None
    action = bpy.data.actions.new(label)
    try:
        action.use_fake_user = True
        slot = action.slots.new('OBJECT', target.name)
        layer = action.layers.new("Motion")
        bag = layer.strips.new(type='KEYFRAME').channelbag(slot, ensure=True)
        for name, curves in zip(bones, columns):
            bone = target.pose.bones[name]
            path = bone.path_from_id("rotation_quaternion")
            for i in range(4):
                _channel(bag, path, i, times, curves[i])
            if not bone.bone.use_connect:
                path = bone.path_from_id("location")
                for i in range(3):
                    _channel(bag, path, i, times, curves[4+i])
        for path, values in rest_tracks:
            for i, value in enumerate(values):
                _channel(bag, path, i, times[:1], array('f', [value]))
        action.use_frame_range = True
        action.frame_start = times[0]
        action.frame_end = times[-1]
        action["joint_count"] = len(bones)
        if activate:
            anim = target.animation_data_create()
            anim.action = action
            anim.action_slot = slot
        return action
    except Exception:
        if activate and target.animation_data:
            if not had_tracks:
                target.animation_data_clear()
            elif target.animation_data.action == action:
                target.animation_data.action = None
        bpy.data.actions.remove(action, do_unlink=True)
        raise


def retarget_action(source, target, *, source_map=None, target_map=None, frame_range=None,
                    name=None, activate=False, inspect_only=False, rest_fingers=True, context=None):
    """Bake the source rig's evaluated local motion, ignoring object placement.

    Each input map assigns an anatomical key to a bone name. Without a map the
    parent chains and names must identify one rig. Never overwrite actions.
    For a body-only source, reset mapped target fingers unless the caller
    supplies hand animation separately. Return a new action and a report.
    """
    context = context or bpy.context
    _need(type(activate) is bool and type(inspect_only) is bool and type(rest_fingers) is bool,
          "Expected boolean options", "オプションは真偽値で指定してください")
    _need(source != target and context.mode == 'OBJECT'
          and all(isinstance(x, bpy.types.Object) and x.type == 'ARMATURE'
                  and x.data.pose_position == 'POSE' and x.mode == 'OBJECT'
                  and context.view_layer.objects.get(x.name) == x for x in (source, target)),
          "Use two distinct rigs in Object Mode with pose display enabled",
          "オブジェクトモードでポーズ表示の異なる骨格を2体指定してください")
    src, dst = _names(source, source_map), _names(target, target_map)
    keys = list(src) if len(src) == len(dst) == 52 else list(_BODY)
    fingers = [dst[k] for k in dst if k not in keys] if rest_fingers else []
    rest_tracks = _rest_channels(target, fingers)
    a = [src[k] for k in keys]
    b = [dst[k] for k in keys]
    src_anim, dst_anim = source.animation_data, target.animation_data
    active = src_anim.action if src_anim else None
    times = _samples(active, src_anim.action_slot if active else None, frame_range)
    label = name
    if label is None:
        stem = active.name if active else source.name
        label = stem + " · " + target.name
    _need(type(label) is str and label.strip() and "\0" not in label,
          "Give the action a name", "アクション名を指定してください")
    if activate:
        _need(target.is_editable and not (dst_anim and
              (dst_anim.action or dst_anim.drivers or dst_anim.use_tweak_mode or
               (dst_anim.use_nla and any(not t.mute for t in dst_anim.nla_tracks)))),
              "The target has active animation. Save an unassigned action instead.",
              "移動先には有効な動作があります。割り当てずに保存してください")
    for k in b:
        bone = target.pose.bones[k]
        _need(bone.rotation_mode == 'QUATERNION' and
              bone.bone.use_inherit_rotation and bone.bone.inherit_scale == 'FULL'
              and bone.bone.use_local_location and not any(not c.mute for c in bone.constraints)
              and all(abs(v - 1.) < 1e-5 for v in bone.scale),
              f"Check quaternion mode, constraints, scale and inheritance on {k}",
              f"{k} のクォータニオン、制約、倍率と継承を確認してください")
    root = target.pose.bones[b[0]].parent
    if root:
        delta = root.matrix @ root.bone.matrix_local.inverted()
        _need(all(abs(delta[i][j] - float(i == j)) < 1e-5 for i in range(4) for j in range(4)),
              "The target pelvis has a moving parent", "移動先の骨盤の親が動いています")
    columns, report = _capture(context, source, target, a, b, times)
    report.update(_timing(times), joints=len(keys),
                  mapping={k: (src[k], dst[k]) for k in keys}, activated=False,
                  fingers=len(keys) == 52, finger_rest_count=len(fingers),
                  source_joints=len(src), target_joints=len(dst))
    if inspect_only:
        return None, report
    action = _write_action(target, b, columns, times, label, activate, rest_tracks)
    report["activated"] = activate
    return action, report


def _copy_body(context, target, pairs):
    active = context.view_layer.objects.active
    selected = tuple(context.selected_objects)
    try:
        for obj in selected:
            obj.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        _need(bpy.ops.object.mode_set(mode='EDIT') == {'FINISHED'},
              "Cannot edit the new rig", "新しい骨格を編集できません")
        rig = target.data
        # Keep bone coordinates in the original units. Applying the world
        # matrix to each endpoint can change a long chain on re-entering pose mode.
        reverse = {value: key for key, value in pairs.items()}
        for bone in list(rig.edit_bones):
            if bone.name not in reverse:
                rig.edit_bones.remove(bone)
        _need(len(rig.edit_bones) == len(pairs), "Incomplete rig", "骨格が不完全です")
        # Avoid collisions with existing names while renaming.
        keep = [(rig.edit_bones[old], key) for key, old in pairs.items()]
        for bone, key in keep:
            bone.name = "_motion_" + key
        for bone, key in keep:
            bone.name = key
            bone.use_connect = False
            if key == "pelvis":
                bone.parent = None
            bone.use_inherit_rotation = True
            bone.use_local_location = True
            bone.inherit_scale = 'FULL'
            bone.hide = False
            bone.hide_select = False
            bone.use_deform = True
            bone.select = False
            bone.select_head = False
            bone.select_tail = False
    finally:
        if target.mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
        target.select_set(False)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
    for collection in list(rig.collections_all)[::-1]:
        rig.collections.remove(collection)
    for item in (rig, *rig.bones):
        for key in list(item.keys()):
            del item[key]
    for bone in target.pose.bones:
        bone.rotation_mode = 'QUATERNION'
    context.view_layer.update()
    actual = _names(target, None)
    _need(actual == {key: key for key in pairs}, "Cannot normalize the rig",
          "共通の骨格を作成できません")


def _require_source(context, source):
    _need(isinstance(source, bpy.types.Object) and source.type == 'ARMATURE'
          and source.mode == context.mode == 'OBJECT'
          and context.view_layer.objects.get(source.name) == source,
          "Use a rig in Object Mode", "オブジェクトモードで骨格を指定してください")


def extract_humanoid(source, *, mapping=None, name=None, bake=True, frame_range=None, context=None):
    """Create a separate standard rig, optionally with one evaluated action.

    Returns (object, action or None, report). The caller keeps the selection.
    No mesh, custom shapes, constraints or animation links are transferred.
    """
    context = context or bpy.context
    _require_source(context, source)
    _need(type(bake) is bool and (bake or frame_range is None),
          "Choose a range only when baking motion", "動作を含める場合だけ範囲を指定してください")
    pairs = _names(source, mapping)
    label = name if name is not None else f"Human {len(pairs)}"
    _need(type(label) is str and label.strip() and "\0" not in label,
          "Give the rig a name", "骨格名を指定してください")
    first = None
    if bake:
        active = source.animation_data.action if source.animation_data else None
        first, _ = _frame_range(active, frame_range)
        if frame_range is None:
            first = _tick(active.frame_range[0])
    # The sampling origin and the extracted rest rig must use the same frame.
    placement = _placement(context, source, first)
    _scale(placement)
    rig = source.data.copy()
    target = None
    try:
        rig.name = label
        rig.animation_data_clear()
        rig.pose_position = 'POSE'
        rig.display_type = 'OCTAHEDRAL'
        target = bpy.data.objects.new(label, rig)
        context.scene.collection.objects.link(target)
        target.matrix_world = placement
        _copy_body(context, target, pairs)
        if bake:
            action, result = retarget_action(source, target, source_map=pairs,
                                             frame_range=frame_range, activate=True, context=context)
        else:
            action = None
            result = {"frames": 0, "samples": 0, "joints": len(pairs), "fingers": len(pairs) == 52,
                      "mapping": {key: (bone, key) for key, bone in pairs.items()},
                      "activated": False, "object_motion_omitted": False}
        return target, action, result
    except Exception:
        if target is not None:
            bpy.data.objects.remove(target, do_unlink=True)
        if rig.users == 0:
            bpy.data.armatures.remove(rig)
        raise


_TRANSFORMS = {"location", "scale", "rotation_quaternion", "rotation_euler", "rotation_axis_angle"}


def _object_slot(action):
    if not isinstance(action, bpy.types.Action):
        return None
    # A suit can share its shape keys with the rig's action. Only the
    # object slot is baked. Two object slots would be ambiguous.
    result = None
    for slot in action.slots:
        if slot.target_id_type == 'OBJECT' and result is None:
            result = slot
        elif slot.target_id_type != 'KEY':
            return None
    return result


def _timing(times):
    first, last = times[0], times[-1]
    frames = max(0, math.floor(last) - math.ceil(first) + 1)
    return {"frame_range": (first, last), "frames": frames, "samples": len(times)}


def humanoid_action_timing(action):
    """Preview the timeline and sample count without changing the scene."""
    slot = _object_slot(action)
    _need(slot is not None, "Each action needs one object slot",
          "各アクションのオブジェクト用スロットは1つにしてください")
    return _timing(_samples(action, slot, None))


def _action_slot(source, action, paths):
    slot = _object_slot(action)
    _need(slot is not None, "Each action needs one object slot",
          "各アクションのオブジェクト用スロットは1つにしてください")
    _need(all(owner == source for owner in slot.users()),
          f"{action.name} is used by another object", f"{action.name} は別の物体が使用しています")
    found = False
    for layer in action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if not bag:
                continue
            for curve in bag.fcurves:
                path = curve.data_path
                if path in _TRANSFORMS:
                    continue
                bone, _, prop = path.rpartition(".")
                _need(bone in paths and prop in _TRANSFORMS,
                      f"Check the bone channels in {action.name}",
                      f"{action.name} のボーンと動作のチャンネルを確認してください")
                if not curve.mute and (curve.keyframe_points or curve.sampled_points):
                    found = True
    _need(found, f"No bone motion in {action.name}", f"{action.name} にボーンの動きがありません")
    _frame_range(action, None)
    return slot


def related_humanoid_actions(source):
    """Return compatible takes of one imported rig, with the current one first."""
    _need(isinstance(source, bpy.types.Object) and source.type == 'ARMATURE',
          "Choose a rig", "骨格を指定してください")
    anim = source.animation_data
    active = anim.action if anim else None
    selected = _object_slot(active)
    if not selected or anim.action_slot != selected or active.get("meldor_extracted"):
        return ()
    # Importers either stash actions on the rig, prefix their names, or
    # identify the rig in the slot. Never pool scenes by bone names alone.
    stashed = {strip.action for track in anim.nla_tracks for strip in track.strips
               if strip.type == 'CLIP' and strip.action}
    prefix = source.name + "|"

    def belongs(action):
        slot = _object_slot(action)
        if not slot or action.library != source.library or action.get("meldor_extracted"):
            return False
        if active in stashed:
            return action in stashed
        slot = slot.name_display
        if active.name.startswith(prefix):
            return (action.name.startswith(prefix) and bool(action.name[len(prefix):].strip())
                    and slot == selected.name_display and slot in {"Slot", source.name})
        return slot == source.name and "|" not in action.name

    if not belongs(active):
        return ()
    paths = {bone.path_from_id() for bone in source.pose.bones}
    matches = []
    for action in bpy.data.actions:
        if not belongs(action):
            continue
        try:
            _action_slot(source, action, paths)
        except ValueError:
            continue
        matches.append(action)
    if active not in matches:
        return ()
    matches.remove(active)
    return active, *sorted(matches, key=lambda a: a.name)


def _assign_take(proxy, action, slot):
    # An action can leave some bones unkeyed. Never carry the current
    # playback pose of the source into an independently evaluated take.
    proxy.animation_data_clear()
    for constraint in proxy.constraints:
        constraint.mute = True
    for bone in proxy.pose.bones:
        for constraint in bone.constraints:
            constraint.mute = True
        bone.matrix_basis = Matrix.Identity(4)
    anim = proxy.animation_data_create()
    anim.action = action
    anim.action_slot = slot


@contextmanager
def _isolated_action(context, source, action, slot):
    proxy = source.copy()
    try:
        _assign_take(proxy, action, slot)
        context.scene.collection.objects.link(proxy)
        context.view_layer.update()
        yield proxy
    finally:
        bpy.data.objects.remove(proxy, do_unlink=True)


def extract_humanoid_actions(source, actions, *, mapping=None, name=None, context=None):
    """Extract ordered actions with a single object slot to one rig. Activate only the first.

    Sample each action in isolation. Only the new rig and its output actions
    survive a successful call. Return (rig, actions, report).
    """
    context = context or bpy.context
    _require_source(context, source)
    _need(isinstance(actions, (tuple, list)) and actions
          and all(isinstance(a, bpy.types.Action) for a in actions)
          and len(set(actions)) == len(actions),
          "Choose one or more distinct actions", "重複のないアクションを1つ以上指定してください")
    pairs = _names(source, mapping)
    paths = {bone.path_from_id() for bone in source.pose.bones}
    takes = [(a, _action_slot(source, a, paths)) for a in actions]
    target = None
    clips, reports = [], []
    try:
        for action, slot in takes:
            with _isolated_action(context, source, action, slot) as proxy:
                if target is None:
                    target, clip, info = extract_humanoid(proxy, mapping=pairs, name=name, context=context)
                else:
                    clip, info = retarget_action(proxy, target, source_map=pairs, context=context)
                clips.append(clip)
                short = action.name.removeprefix(source.name + "|")
                clip.name = f"{target.name} · {short}"
                clip["meldor_extracted"] = True
                reports.append({"source": action.name, "action": clip.name,
                                "frames": info["frames"], "samples": info["samples"],
                                "frame_range": info["frame_range"],
                                "shape_keys_omitted": len(action.slots) > 1,
                                "object_motion_omitted": info["object_motion_omitted"]})
        return target, tuple(clips), {
            "joints": len(pairs), "fingers": len(pairs) == 52,
            "frames": sum(r["frames"] for r in reports),
            "samples": sum(r["samples"] for r in reports), "actions": reports,
            "shape_keys_omitted": any(r["shape_keys_omitted"] for r in reports),
            "object_motion_omitted": any(r["object_motion_omitted"] for r in reports),
        }
    except Exception:
        if target is not None:
            rig = target.data
            bpy.data.objects.remove(target, do_unlink=True)
            if not rig.users:
                bpy.data.armatures.remove(rig)
        for clip in clips:
            bpy.data.actions.remove(clip, do_unlink=True)
        raise
