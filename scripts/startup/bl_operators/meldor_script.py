# SPDX-License-Identifier: GPL-3.0-or-later
"""Local modeling commands. Only an explicit action can start playback."""

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, FloatProperty, StringProperty

import meldor
from .meldor_mesh_ui import text

_ERRORS = (RuntimeError, ValueError, TypeError, ReferenceError, KeyError, IndexError, AttributeError,
           OverflowError, UnicodeError)
_PLAY = None
_STATUS = ""
_UNDO = ("Enable Global Undo and at least one undo step.", "グローバルアンドゥを有効にし、手順数を1以上にしてください。")
_BUSY = ("Stop the current script first.", "実行中の台本を先に停止してください。")
_DIFFERENT = ("The target changed. Open the script again.", "対象が変わりました。台本を開き直してください。")
_METRES = ("Use a local scene in Object Mode with unit scale 1.",
           "単位の倍率が1のローカルシーンで、オブジェクトモードにしてください。")


def _ready(context):
    prefs = context.preferences.edit
    if not prefs.use_global_undo or prefs.undo_steps < 1:
        raise ValueError(text(*_UNDO))
    scene = context.scene
    if (context.mode != 'OBJECT' or not scene or scene.library or
            abs(scene.unit_settings.scale_length - 1.0) > 1e-7 or
            context.window_manager.is_interface_locked):
        raise ValueError(text(*_METRES))


def _target(context):
    obj = context.active_object
    if not obj or not obj.select_get() or not obj.get(meldor.parts.ID):
        return None
    groups = [g for g in obj.users_collection if meldor.recipe._KEY in g]
    if len(groups) != 1:
        return None
    group = groups[0]
    if group.library or group.override_library:
        return None
    return group if meldor.recipe._read(group)["id"] == obj[meldor.parts.ID] else None


def _stamp(group):
    return meldor.parts.digest(group[meldor.recipe._KEY])


def _select(context, group):
    obj = next((o for o in group.objects if o.get(meldor.parts.ID) and o.visible_get()
                and not o.hide_select and context.view_layer.objects.get(o.name) == o), None)
    if obj:
        if not obj.select_get():
            obj.select_set(True)
        context.view_layer.objects.active = obj


def _from_editor(context):
    space = context.space_data
    if space and space.type == 'TEXT_EDITOR' and space.text:
        return space.text
    raise ValueError(text("Open a modeling script in the Text Editor.",
                          "テキストエディターで造形台本を開いてください。"))


def _linked(draft):
    name = draft.get("meldor_group")
    group = bpy.data.collections.get(name) if isinstance(name, str) else None
    if (not group or group.library or meldor.recipe._KEY not in group or
            draft.get("meldor_revision") != _stamp(group)):
        raise ValueError(text(*_DIFFERENT))
    return group


def _show_error(op, err):
    reason = str(err)
    if reason.startswith(("Hand-edited part", "Externally edited part", "Externally referenced part")):
        reason = text("Preserved an edited or shared part", "手編集または共有されている部品を保護しました") + " · " + reason.split(": ")[-1]
    if reason == "Shared recipe protected":
        reason = text("Cannot edit a shared recipe.", "共有されている台本は変更できません。")
    op.report({'ERROR'}, reason[:300])
    return {'CANCELLED'}


def _redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {'VIEW_3D', 'TEXT_EDITOR', 'TOPBAR'}:
                area.tag_redraw()


def _stop(message="", *, ticking=False):
    global _PLAY, _STATUS
    _PLAY = None
    _STATUS = message
    if not ticking and bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _redraw()


@persistent
def _reset(_unused, *_):
    if _PLAY is not None or _STATUS:
        _stop()


# A mesh block must be committed as one unit. Inspecting a part and ending
# the script do not need undo steps of their own.
def _boundaries(source):
    ends = []
    offset = 0
    for row in source.split("\n")[:-1]:
        line = row + "\n"
        words = row.partition("#")[0].split()
        if words and words[0] not in {"polaris", "v", "f", "check", "end"}:
            if ends:
                ends[-1] = offset
            ends.append(None)
        offset += len(line)
    if not ends:
        raise ValueError(text("Add a shape to the script first.", "台本に形状を追加してください。"))
    ends[-1] = len(source)
    return ends


def _session_target(context, job):
    _ready(context)
    window = context.window
    if (not window or window.as_pointer() != job["window"] or
            window.screen.as_pointer() != job["screen"] or
            context.scene.session_uid != job["scene"] or
            context.view_layer.as_pointer() != job["view"]):
        raise ValueError(text(*_DIFFERENT))
    draft = bpy.data.texts.get(job["draft"])
    if (not draft or draft.session_uid != job["draft_id"] or
            draft.as_string() != job["input"]):
        raise ValueError(text("Playback stopped because the text changed.",
                              "台本の内容が変わったので停止しました。"))
    if not job["index"]:
        return None
    group = bpy.data.collections.get(job["group"])
    if (not group or group.session_uid != job["group_id"] or
            _stamp(group) != job["stamp"]):
        raise ValueError(text(*_DIFFERENT))
    state = meldor.recipe._read(group)
    if meldor.parts.differences(group, state):
        raise ValueError(text("Playback stopped to preserve a manual edit.",
                              "手作業の変更を残すため、再生を停止しました。"))
    return group


class OBJECT_OT_meldor_recipe_step(bpy.types.Operator):
    bl_idname = "object.meldor_recipe_step"
    caption = ("Build One Modeling Step", "造形台本を一手進める")
    bl_label = caption[0]
    bl_options = {'UNDO', 'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return _PLAY is not None and _PLAY["executing"] and context.mode == 'OBJECT'

    def execute(self, context):
        job = _PLAY
        try:
            group = _session_target(context, job)
            prefix = job["script"][:job["ends"][job["index"]]]
            if group is None:
                group = meldor.recipe.create_recipe(prefix, label=job["draft"])
            else:
                meldor.recipe.replace_recipe(group, prefix)
            job.update(group=group.name, group_id=group.session_uid, stamp=_stamp(group),
                       index=job["index"] + 1)
            _select(context, group)
        except _ERRORS as err:
            job["error"] = str(err)
            return _show_error(self, err)
        return {'FINISHED'}


def _tick():
    job = _PLAY
    if job is None:
        return None
    context = bpy.context
    if context.window_manager.is_interface_locked:
        return 0.25
    try:
        win = next((w for w in context.window_manager.windows if w.as_pointer() == job["window"]), None)
        if not win:
            raise ValueError(text(*_DIFFERENT))
        with context.temp_override(window=win):
            job["executing"] = True
            try:
                result = bpy.ops.object.meldor_recipe_step('EXEC_DEFAULT', True)
            finally:
                job["executing"] = False
            if 'FINISHED' not in result:
                raise ValueError(job.get("error") or text(*_DIFFERENT))
        if job["index"] >= len(job["ends"]):
            _stop(text("Script complete", "造形完了") + " · " + job["group"], ticking=True)
            return None
        _redraw()
        return job["interval"]
    except _ERRORS as err:
        _stop(str(err).splitlines()[0][:180] if str(err) else text(*_DIFFERENT), ticking=True)
        return None


class OBJECT_OT_meldor_command(bpy.types.Operator):
    bl_idname = "object.meldor_command"
    caption = ("Run Modeling Command", "造形コマンドを実行")
    bl_label = caption[0]
    bl_options = {'UNDO'}
    bl_translation_context = "Operator"

    command: StringProperty(options={'SKIP_SAVE'}, maxlen=16384, default="cube body size=2")
    append: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    target: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "command", text=text("Command", "コマンド"), translate=False)
        if self.append:
            layout.label(text=text("Add one line to the selected recipe.", "選択した部品の台本に一行追加します。"), translate=False)
        else:
            layout.label(text=text("Creates a new collection. Example", "新しいコレクションを作ります。入力例") +
                         "   cylinder pin radius=0.2 depth=2", translate=False)

    def invoke(self, context, _event):
        if self.append:
            try:
                group = _target(context)
                if not group:
                    raise ValueError(text(*_DIFFERENT))
                self.target = _stamp(group)
                self.command = "move " + context.active_object[meldor.parts.PART] + " 0 0 1"
            except _ERRORS as err:
                return _show_error(self, err)
        return context.window_manager.invoke_props_dialog(self, width=550)

    def execute(self, context):
        try:
            if _PLAY:
                raise ValueError(text(*_BUSY))
            _ready(context)
            if self.append:
                group = _target(context)
                if not group or (self.target and self.target != _stamp(group)):
                    raise ValueError(text(*_DIFFERENT))
                result = meldor.recipe.append_command(group, self.command)
                if isinstance(result, dict):
                    line = next(l for l in reversed(result["report"].splitlines()) if l.startswith("check "))
                    self.report({'INFO'}, line)
                    return {'CANCELLED'}
            else:
                if "\n" in self.command or "\r" in self.command:
                    raise ValueError(text("Enter one line.", "一行で入力してください。"))
                group = meldor.recipe.create_recipe(self.command)
            _select(context, group)
        except _ERRORS as err:
            return _show_error(self, err)
        return {'FINISHED'}


class OBJECT_OT_meldor_edit_recipe(bpy.types.Operator):
    bl_idname = "object.meldor_edit_recipe"
    caption = ("Edit Modeling Script", "造形台本を編集")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}

    def execute(self, context):
        try:
            if _PLAY:
                raise ValueError(text(*_BUSY))
            _ready(context)
            group = _target(context)
            if not context.area or not group:
                raise ValueError(text(*_DIFFERENT))
            source = meldor.recipe.recipe_text(group)
            # Always open a fresh draft. Never overwrite text being edited.
            draft = bpy.data.texts.new(group.name + ".pol")
            draft.from_string(source)
            draft["meldor_group"] = group.name
            draft["meldor_revision"] = _stamp(group)
            context.area.type = 'TEXT_EDITOR'
            context.area.spaces.active.text = draft
        except _ERRORS as err:
            return _show_error(self, err)
        return {'FINISHED'}


class TEXT_OT_meldor_build(bpy.types.Operator):
    bl_idname = "text.meldor_build"
    caption = ("Build from Modeling Script", "台本から造形")
    bl_label = caption[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}

    update_recipe: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            if _PLAY:
                raise ValueError(text(*_BUSY))
            _ready(context)
            draft = _from_editor(context)
            if self.update_recipe:
                group = _linked(draft)
                meldor.recipe.replace_recipe(group, draft.as_string())
            else:
                group = meldor.recipe.create_recipe(draft.as_string(), label=draft.name)
            if not draft.library and not draft.override_library:
                draft["meldor_group"] = group.name
                draft["meldor_revision"] = _stamp(group)
            _select(context, group)
            self.report({'INFO'}, group.name)
        except _ERRORS as err:
            return _show_error(self, err)
        return {'FINISHED'}


class TEXT_OT_meldor_play(bpy.types.Operator):
    bl_idname = "text.meldor_play"
    caption = ("Play Modeling Script", "造形台本を再生")
    bl_label = caption[0]
    bl_translation_context = "Operator"

    interval: FloatProperty(options={'SKIP_SAVE'}, default=0.6, min=0.05, max=30.0)
    text_name: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, _event):
        return context.window_manager.invoke_props_dialog(self, width=460)

    def draw(self, _context):
        layout = self.layout
        layout.prop(self, "interval", text=text("Seconds per step", "一手ごとの間隔（秒）"), translate=False)
        layout.label(text=text("Builds a new collection. Stop at any step in the top bar.",
                               "新しいコレクションを作ります。上部のボタンで途中停止できます。"),
                     translate=False)
        layout.label(text=text("Each change uses one undo step.", "一手ごとに取り消し履歴を使います。"), translate=False)

    def execute(self, context):
        global _PLAY, _STATUS
        if _PLAY:
            return _show_error(self, text(*_BUSY))
        try:
            _ready(context)
            draft = bpy.data.texts.get(self.text_name) if self.text_name else _from_editor(context)
            if not draft or draft.library or draft.override_library:
                raise ValueError(text("Choose a local text block.", "ローカルのテキストを指定してください。"))
            raw = draft.as_string()
            script = meldor.recipe._source(raw)
            ends = _boundaries(script)
            # Do not start a partial playback on a known error.
            meldor.recipe.command_preview(script)
            if (not self.text_name and context.area and context.area.type == 'TEXT_EDITOR' and
                    not any(a.type == 'VIEW_3D' for a in context.window.screen.areas)):
                context.area.type = 'VIEW_3D'
            _PLAY = {"window": context.window.as_pointer(), "screen": context.window.screen.as_pointer(),
                     "scene": context.scene.session_uid, "view": context.view_layer.as_pointer(),
                     "draft": draft.name, "draft_id": draft.session_uid, "input": raw, "script": script,
                     "ends": ends, "index": 0, "executing": False, "interval": self.interval}
            _STATUS = ""
            bpy.app.timers.register(_tick, first_interval=0.1)
            _redraw()
        except _ERRORS as err:
            _stop()
            return _show_error(self, err)
        return {'FINISHED'}


class WM_OT_meldor_stop_script(bpy.types.Operator):
    bl_idname = "wm.meldor_stop_script"
    caption = ("Stop Modeling Script", "造形台本を停止")
    bl_label = caption[0]
    bl_translation_context = "Operator"

    def execute(self, context):
        _stop(text("Playback stopped.", "再生を停止しました。") if _PLAY else "")
        return {'FINISHED'}


def _progress(header, _context):
    if _PLAY:
        label = text("Stop script", "台本を停止") + f"  {_PLAY['index']}/{len(_PLAY['ends'])}"
        header.layout.operator("wm.meldor_stop_script", text=label, translate=False, icon='PAUSE')


def _status(layout):
    if _STATUS:
        layout.label(text=_STATUS, translate=False, icon='INFO')


class VIEW3D_MT_meldor_script(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_meldor_script"
    bl_label = "Modeling Script"

    def draw(self, context):
        layout = self.layout
        _status(layout)
        if _PLAY:
            _progress(self, context)
            return
        layout.operator_context = 'INVOKE_DEFAULT'
        layout.operator("object.meldor_command", text=text("Start with One Command…", "一行から作成…"),
                        translate=False, icon='ADD')
        try:
            target = _target(context)
        except _ERRORS:
            target = None
        if target:
            layout.operator("object.meldor_command", text=text("Append a Command…", "一行追加…"),
                            translate=False).append = True
            layout.operator("object.meldor_edit_recipe", text=text("Edit Script", "台本を編集"),
                            translate=False, icon='TEXT')


def _object_menu(menu, _context):
    menu.layout.menu(VIEW3D_MT_meldor_script.bl_idname, text=text("Modeling Script", "造形台本"),
                     translate=False, icon='TEXT')


def _text_menu(menu, context):
    draft = context.space_data.text
    if not draft:
        return
    layout = menu.layout
    layout.separator()
    _status(layout)
    if _PLAY:
        _progress(menu, context)
        return
    layout.operator_context = 'INVOKE_DEFAULT'
    layout.operator("text.meldor_build", text=text("Build New from Script", "台本から新規作成"),
                    translate=False, icon='MESH_CUBE')
    if draft.get("meldor_group"):
        layout.operator("text.meldor_build", text=text("Update Original from Script", "元の造形を更新"),
                        translate=False, icon='FILE_REFRESH').update_recipe = True
    layout.operator("text.meldor_play", text=text("Play as New Script…", "新しい台本として再生…"),
                    translate=False, icon='PLAY')


_CLASSES = (OBJECT_OT_meldor_recipe_step, OBJECT_OT_meldor_command, OBJECT_OT_meldor_edit_recipe,
            TEXT_OT_meldor_build, TEXT_OT_meldor_play, WM_OT_meldor_stop_script, VIEW3D_MT_meldor_script)
_MENUS = (("VIEW3D_MT_object", _object_menu), ("TEXT_MT_text", _text_menu),
          ("TOPBAR_HT_upper_bar", _progress))
_HANDLERS = ("load_pre", "undo_pre", "redo_pre")


def register():
    strings = {("Operator", cls.bl_label): cls.caption[1] for cls in _CLASSES if hasattr(cls, "caption")}
    bpy.app.translations.register(__name__, {"ja_JP": strings})
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    for name, callback in _MENUS:
        getattr(bpy.types, name).append(callback)
    for name in _HANDLERS:
        getattr(bpy.app.handlers, name).append(_reset)


def unregister():
    _stop()
    for name in _HANDLERS:
        group = getattr(bpy.app.handlers, name)
        if _reset in group:
            group.remove(_reset)
    for name, callback in reversed(_MENUS):
        getattr(bpy.types, name).remove(callback)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    bpy.app.translations.unregister(__name__)
