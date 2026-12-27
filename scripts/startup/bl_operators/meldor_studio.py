# SPDX-License-Identifier: GPL-3.0-or-later
"""Review a dimension change or mesh operation without touching the working scene."""

from math import isfinite
from time import monotonic
import traceback

import bpy
from bpy.props import EnumProperty

from .meldor_assembly import _ERRORS, _select_first, _text as tr
import meldor as m

_active = None
_pending = None


def _area(window, preferred=None):
    areas = [a for a in window.screen.areas if a.type == 'VIEW_3D']
    if not areas:
        return None
    if preferred in areas:
        return preferred
    return max(areas, key=lambda a: a.width*a.height)


def _region(area):
    return next(r for r in area.regions if r.type == 'WINDOW')


def _selected(context):
    ob = context.active_object
    if ob and ob.type == 'MESH' and ob.select_get(view_layer=context.view_layer):
        return ob
    return None


def _supported(context):
    return (context.window and context.scene and not context.scene.library
            and context.mode == 'OBJECT' and _area(context.window) is not None)


def draw_button(layout, context):
    """Stay out of workspaces without an Object Mode 3D View."""
    if not _supported(context):
        return
    row = layout.row(align=True)
    row.operator_context = 'INVOKE_DEFAULT'
    row.operator("view3d.meldor_review", text=tr("Compare","比較"), icon='MOD_MIRROR',
                 translate=False)


def draw_surface_button(layout, context, *, compact=False):
    """Keep the shading controls in their usual order. Leave the icon in place on deselect."""
    active = context.active_object
    ready = _supported(context) and (
        (active and active.type == 'MESH' and active.select_get(view_layer=context.view_layer))
        or any(obj.type == 'MESH' for obj in context.selected_objects)
    )
    if not compact and not ready:
        return
    row = layout.row(align=True)
    live = _active and _active.inline and _active.area == context.area
    if live:
        row.operator("view3d.meldor_end_compare", text="" if compact else tr("End Comparison", "比較を終了"),
                     icon='MOD_MIRROR', depress=True, translate=False)
        return
    row.enabled = bool(ready)
    row.operator_context = 'INVOKE_REGION_WIN'
    label = "" if compact else tr("Inspect Surface", "仕上がりを比較")
    row.operator("view3d.meldor_review", text=label, icon='MOD_MIRROR', translate=False).entry = 'surface'


def show_proposal(context, group, proposal):
    """Invoke synchronously so there is no global queue of unconfirmed edits."""
    global _pending
    if _active is not None or _pending is not None:
        raise RuntimeError("Finish the open comparison first")
    window = context.window
    if window is None or not _supported(context):
        raise RuntimeError("Open a 3D View in Object Mode")
    area = _area(window, context.area)
    _pending = (group, proposal)
    try:
        with context.temp_override(window=window, area=area, region=_region(area)):
            return bpy.ops.view3d.meldor_review('INVOKE_DEFAULT', entry='PROPOSAL')
    finally:
        _pending = None


def _issue(exc):
    text = str(exc)
    if "changed" in text or "Stale" in text or isinstance(exc, ReferenceError):
        return tr("Model changed. Reopen the review.", "変更を検出。比較を開き直してください")
    if "protected" in text or "outside" in text:
        return tr("A linked or edited part is protected.", "参照中・手編集の部品を保護しました")
    if "unit scale" in text:
        return tr("Set the unit scale to 1.", "単位の倍率を1に設定してください")
    if text == "Reduce supports at most two UV maps":
        return tr("Reduce supports up to two UV maps.", "減面で扱えるUVは2枚までです")
    if text == "UV maps give different reductions":
        return tr("UV boundaries conflict. Reduce before mapping.", "UVの境界が異なります。画像を貼る前に減面してください")
    if "UV map" in text:
        return tr("Use a copy with a single UV map.", "UVマップが1枚の複製で試してください")
    if "static object" in text:
        return tr("Choose a static mesh without modifiers.", "モディファイアのない静的メッシュを選んでください")
    if "budget" in text or "too many" in text.lower() or "too large" in text.lower():
        return tr("Too large for this operation.", "この操作で扱える上限を超えています")
    if "kernel" in text.lower() or "mesh" in text.lower():
        return tr("Check the mesh and settings.", "メッシュと設定を確認してください")
    return tr("Cannot preview. Check input.", "比較できません。入力を確認してください")


class _Session:
    def __init__(self, context, area):
        self.window = context.window
        self.initial = self.window.screen
        self.initial_area = area
        self.area = self.region = None
        self.handler = self.pre_handler = self.timer = None
        with context.temp_override(window=self.window,area=area,region=_region(area)):
            self.selection = tuple(ob for ob in context.selected_objects if ob.type=='MESH')
            self.selected = _selected(context) or next(iter(self.selection),None)
        self.origin = context.scene.session_uid
        self.layer = context.view_layer
        self.active_object = self.layer.objects.active
        self.inline = self.uv_grid = False
        self.native_type = None
        self.expanded = self.failed = self.closed = False
        self.invalid = False
        self.watched = {item.session_uid for ob in self.selection for item in (ob, ob.data)}
        self.review = self.orbit = None
        self.mode, self.cut, self.focus = 'pair', 0.5, 0
        self.inspect = None
        self.angle = 2.23
        self.shade = self.finish = 'material'
        self.structure = 'wire'
        self.picker = self.keyboard = False
        self.stage = self.tab = self.hover = self.press = self.drag = self.edit = None
        self.buffer = self.notice = ""
        self.drag_ratio = None
        self.hits = {}

    def choose(self, context, key):
        from meldor.studio_data import Review
        from meldor.studio_orbit import Orbit
        if key == 'PROPOSAL':
            if not _pending:
                raise ValueError("No proposal")
            review = Review(context, group=_pending[0], proposal=_pending[1])
        elif key in ('station', 'hull'):
            review = Review(context, source='@'+key)
        elif self.selected is None:
            raise ValueError("Select a mesh")
        elif key == 'surface':
            review = Review(context, selection=self.selection)
        elif key == 'reduce' and (len(self.selection) != 1 or self.selected.get(m.parts.ID)):
            raise ValueError("Choose one static object")
        elif self.selected.get(m.parts.ID):
            review = Review(context, group=m.parts.assembly(self.selected))
        elif key == 'selected':
            if len(self.selection)>1:
                review = Review(context, selection=self.selection)
            else:
                method = 'reduce' if len(self.selected.data.polygons)>80 else 'bevel'
                try:
                    review = Review(context, obj=self.selected, method=method,
                                    in_editor=self.inline and method=='reduce')
                except _ERRORS:
                    # Evaluated meshes can still be viewed if editing would discard data.
                    review = Review(context, selection=self.selection)
        else:
            review = Review(context, obj=self.selected, method=key, in_editor=self.inline and key=='reduce')
        try:
            orbit = Orbit(review)
        except Exception:
            review.after.release()
            raise
        if (key=='surface' or self.inline) and context.region_data:
            orbit.from_editor(context.region,context.region_data)
        if self.orbit is not None:
            self.orbit.close()
            self.review.after.release()
        self.review, self.orbit = review, orbit
        self.keyboard = False
        self.tab = self.hover = self.press = self.edit = self.drag = self.drag_ratio = None
        self.focus, self.cut = 0, 0.5
        self.inspect = None
        self.structure = 'wire'
        self.finish = 'material'
        self.shade = 'wire' if review.obj and review.method=='reduce' else 'material'
        self.mode = 'split' if self.shade=='wire' else 'pair'
        if review.guarded:
            self.highlight(4)
        elif not review.changed and not review.source and review.obj is None:
            self.previous = ('pair',0.5,'material')
            self.inspect = 'before'
            self.shade = 'wire'
            self.mode = 'split'
        self.notice = ""
        self.hits.clear()

    def open(self, context, entry):
        if entry == 'AUTO':
            entry = 'selected' if self.selected is not None else 'station'
        self.inline = entry in {'surface', 'reduce', 'selected'}
        try:
            self.choose(context, entry)
        except _ERRORS as exc:
            if entry != 'selected':
                raise
            self.notice = _issue(exc)
        self.inline = bool(self.inline and self.review and (self.review.read_only or self.review.in_editor))
        if self.inline:
            self.orbit.from_editor(context.region,context.region_data)
        # Focus is temporary. Leave an already maximized or focused editor as it was.
        if not self.inline and not self.initial.show_fullscreen:
            with context.temp_override(window=self.window, area=self.initial_area, region=_region(self.initial_area)):
                self.expanded = 'FINISHED' in bpy.ops.screen.screen_full_area(use_hide_panels=True)
        self.area = _area(self.window, None if self.expanded else self.initial_area)
        if not self.area:
            raise RuntimeError("3D View closed")
        self.region = context.region if self.inline else _region(self.area)
        self.screen_id = self.window.screen.as_pointer()
        self.handler = bpy.types.SpaceView3D.draw_handler_add(self.draw, (), 'WINDOW', 'POST_PIXEL')
        if self.inline:
            self.pre_handler = bpy.types.SpaceView3D.draw_handler_add(self.present, (), 'WINDOW', 'POST_VIEW')
        self.timer = context.window_manager.event_timer_add(0.09,window=self.window)
        bpy.app.handlers.load_pre.append(_on_load)
        if self.inline:
            bpy.app.handlers.undo_pre.append(_invalidate)
            bpy.app.handlers.redo_pre.append(_invalidate)
            bpy.app.handlers.depsgraph_update_post.append(_changed)
        self.area.tag_redraw()

    def close(self, restore=True):
        global _active
        if self.closed:
            return
        self.closed = True
        if _active is self:
            _active = None
        handlers = bpy.app.handlers
        for queue, handler in ((handlers.load_pre,_on_load),(handlers.undo_pre,_invalidate),
                               (handlers.redo_pre,_invalidate),(handlers.depsgraph_update_post,_changed)):
            if handler in queue:
                queue.remove(handler)
        if self.pre_handler is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.pre_handler,'WINDOW')
            self.pre_handler = None
        if self.handler is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handler,'WINDOW')
            self.handler = None
        if self.timer is not None:
            bpy.context.window_manager.event_timer_remove(self.timer)
            self.timer = None
        if self.orbit:
            self.orbit.close()
        if self.review:
            self.review.after.release()
        try:
            if not self.area or self.window.screen.as_pointer() != self.screen_id:
                return
            self.area.tag_redraw()
            if restore and self.expanded:
                with bpy.context.temp_override(window=self.window,area=self.area,region=self.region):
                    bpy.ops.screen.screen_full_area(use_hide_panels=True)
        except (ReferenceError, RuntimeError, TypeError):
            # The user may have closed this window or loaded another scene.
            return

    def present(self):
        if self.failed or self.closed or self.invalid or self.uv_grid or not self.review.in_editor:
            return
        context = bpy.context
        if context.window != self.window or context.area != self.area or context.region != self.region:
            return
        try:
            self.orbit.present_editor(context,self.cut)
        except Exception:
            self.failed = True
            traceback.print_exc()

    def draw(self):
        if self.failed or self.closed or self.invalid:
            return
        context = bpy.context
        if context.window != self.window or context.area != self.area or context.region != self.region:
            return
        try:
            from meldor import studio_canvas
            studio_canvas.draw(self, self.region, context.preferences.system.ui_scale)
        except Exception:
            self.failed = True
            traceback.print_exc()

    @property
    def has_uv(self):
        if self.inspect:
            return getattr(self.review,self.inspect).has_uv
        return self.review.before.has_uv and self.review.after.has_uv

    @property
    def use_light(self):
        return (self.finish=='light' and self.mode!='before') if self.inspect else self.shade=='light'

    def _shade(self, key, toggle=False):
        if not self.review or (key=='uv' and not self.has_uv):
            return
        self.focus = 0
        if self.inspect:
            right = key in ('material','light')
            side = 'after' if right else 'before'
            current = self.finish if right else self.structure
            if right:
                self.finish = key
            else:
                self.structure = key
            if self.mode in ('before','after'):
                self.mode = 'split' if toggle and self.mode==side and current==key else side
            elif toggle and current==key:
                self.mode = side
        self.shade = key

    @property
    def focus_count(self):
        if self.focus%10 == 4:
            return len(self.review.guarded)
        return len(self.review.plan["changes"][("","update","add","remove")[self.focus%10]])

    def highlight(self, category):
        if self.focus%10 == category:
            self.focus = 0
            return
        self.focus = category
        self.shade = 'material'
        self.mode = "before" if category in (3,4) else "after"
        self.orbit.aim(category)

    def _adjust(self, context, key, value):
        if not isfinite(value):
            raise ValueError("Non-finite field")
        self.orbit.discard_editor()
        self.review.adjust(key, value, context)
        self.orbit.change(self.review)
        self.focus = 0
        if self.review.guarded:
            self.highlight(4)
        self.notice = ""

    def _step(self, context, key, direction):
        if key in ('segments', 'length'):
            step = 1
        elif key == 'width':
            step = self.review.optimal/8
        elif key == 'ratio':
            step = 0.01
        else:
            step = 0.05
        value = round(self.review.options[key]+step*direction, 10)
        if key == 'ratio':
            value = min(1.0,max(0.01,value))
        if key == 'segments':
            value = min(64,max(1,value))
        self._adjust(context,key,value)

    def _input(self, context, event):
        from meldor.studio_canvas import SCALES
        key = self.edit
        if event.type in {'RET','NUMPAD_ENTER','TAB'}:
            if not self.buffer:
                raise ValueError("Missing value")
            value = float(self.buffer)
            if key in SCALES:
                value /= 100.0
            self._adjust(context,key,value)
            self.edit = None
            return
        if event.type in {'BACK_SPACE','DEL'}:
            self.buffer = self.buffer[:-1] if not self.replace else ""
            self.replace = False
            return
        number = event.ascii.replace(",",".")
        if number and number in "0123456789.":
            if self.replace:
                self.buffer = ""
                self.replace = False
            if number == "." and number in self.buffer:
                return
            if len(self.buffer)<10:
                self.buffer += number

    def _action(self, context, key):
        from meldor.studio_canvas import input_value
        if key in ('back','close_view'):
            return {'CANCELLED'}
        if key == 'commit':
            if self.review and self.review.can_apply and not self.notice and not self.edit:
                result = self.review.commit(context)
                if self.review.source:
                    try:
                        _select_first(context, result)
                    except _ERRORS:
                        pass
                return {'FINISHED'}
        elif self.inline and key == "shade:uv":
            if self.has_uv:
                self.uv_grid = not self.uv_grid
                self.structure = 'uv' if self.uv_grid else 'wire'
        elif key in ('selected','bevel','reduce','station','hull','surface'):
            self.picker = False
            self.choose(context,key)
            self.uv_grid = False
        elif key == 'choose':
            self.picker = True
        elif key == 'dismiss':
            self.picker = False
        elif key.startswith("mode:"):
            self.mode, self.focus = key[5:], 0
        elif key.startswith("shade:"):
            self._shade(key[6:],toggle=True)
        elif key == "inspect":
            self.previous = self.mode,self.cut,self.shade
            self.inspect = 'before' if self.mode=='before' or not self.review.changed else 'after'
            self.structure = self.shade if self.shade in ('solid','uv') else 'wire'
            self.finish = 'light' if self.shade=='light' else 'material'
            self.shade = self.structure
            self.mode, self.cut = 'split', 0.5
        elif key == "compare" and self.review and not self.review.surface_only:
            self.inspect = None
            self.mode,self.cut,self.shade = getattr(self,"previous",('pair',0.5,'material'))
        elif key.startswith("inspect:") and self.review and self.review.changed:
            self.inspect = key[8:]
            if not self.has_uv and self.structure=='uv':
                self._shade("wire")
        elif key.startswith("map:") and self.inspect:
            index = int(key[4:])
            shape = getattr(self.review,self.inspect)
            if 0 <= index < len(shape.map_counts) and shape.map_counts[index]:
                self.orbit.disabled.symmetric_difference_update({index})
                if self.mode=='before':
                    self.mode='split'
        elif key == 'facets':
            self._shade("wire" if self.structure=='flat' else 'flat')
        elif key == 'reset':
            self.cut = 0.5
            if self.orbit:
                self.angle=2.23
                self.orbit.reset()
                if self.focus:
                    self.orbit.aim(self.focus%10)
        elif key.startswith("value:"):
            self.edit = key[6:]
            self.buffer = input_value(self.edit,self.review.options[self.edit])
            self.replace = True
        elif key.startswith(("+","-")):
            self._step(context,key[1:],1 if key[0]=="+" else -1)
        elif key.startswith("focus:"):
            self.highlight(int(key[6:]))
        elif key == "solo":
            self.focus = self.focus-10 if self.focus>10 else self.focus+10
        return None

    def _slide(self, x):
        left, _, width, _ = self.hits["slider"]
        pad = self.hits["slider"][3]*6/32
        self.drag_ratio = min(1.0,max(0.01,round((x-left-pad)/(width-2*pad),2)))
        self.last_slide = monotonic()

    def _move(self, x, y):
        dx, dy = x-self.start[0], y-self.start[1]
        left, _, w, h = self.stage
        if self.drag == 'divider':
            self.cut = min(0.90,max(0.10,(x-left)/w))
        elif self.drag == 'light':
            x0, _, width, hh = self.hits['light']
            self.angle = 6.283185307 * max(0.0,min(0.9999,(x-x0-hh/5)/(width-2*hh/5)))
        elif self.drag == 'slider':
            self._slide(x)
        elif self.drag == 'pan':
            self.orbit.pan_x += dx/w
            self.orbit.pan_y += dy/h
        elif self.drag == 'orbit':
            self.orbit.yaw -= 5*dx/max(w,h)
            self.orbit.pitch = min(1.566,max(-1.566,self.orbit.pitch-5*dy/max(w,h)))
        self.start = (x,y)

    def _in_editor(self, context):
        """Pass navigation, the header, sidebars and other editors back to Blender."""
        if (self.area not in tuple(self.window.screen.areas) or self.area.type != 'VIEW_3D'
                or self.region not in tuple(self.area.regions) or self.window.view_layer != self.layer
                or context.mode != 'OBJECT' or self.layer.objects.active != self.active_object):
            return False
        with context.temp_override(window=self.window,area=self.area,region=self.region):
            return set(self.selection) == {ob for ob in context.selected_objects if ob.type=='MESH'}

    def _editor_event(self, context, e):
        if e.type == 'TIMER':
            if not self._in_editor(context):
                return {'CANCELLED'}
            if self.orbit.pending_redraw:
                self.area.tag_redraw()
            return None
        if e.type == 'ESC' and e.value == 'PRESS':
            return {'CANCELLED'}
        if e.type == 'WINDOW_DEACTIVATE':
            self.drag = self.press = self.drag_ratio = self.hover = None
            return {'PASS_THROUGH'}
        x, y = e.mouse_x-self.region.x, e.mouse_y-self.region.y
        hit = next((key for key,(a,b,w,h) in reversed(self.hits.items())
                    if a<=x<a+w and b<=y<b+h), None)
        if e.type in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:
            if not self.drag:
                if self.hover != hit:
                    self.hover = hit
                    self.area.tag_redraw()
                return {'PASS_THROUGH'}
        elif e.type == 'LEFTMOUSE':
            if not self.press and not (hit and e.value == 'PRESS'):
                return {'PASS_THROUGH'}
            if not self._in_editor(context):
                return {'CANCELLED'}
        elif e.type in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and hit == 'slider':
            return None
        else:
            return {'PASS_THROUGH'}
        return None

    def handle(self, context, e):
        from meldor.studio_canvas import MODES
        if self.closed or self.failed or self.invalid:
            return {'CANCELLED'}
        if self.window.screen.as_pointer()!=self.screen_id or self.window.scene.session_uid!=self.origin:
            return {'CANCELLED'}
        if self.inline:
            result = self._editor_event(context, e)
            if result:
                return result
        if e.type == 'TIMER':
            if (self.drag == "slider" and self.drag_ratio is not None and
                    self.drag_ratio != self.review.options["ratio"] and
                    self.review.before.triangles < 8000 and monotonic()-self.last_slide>0.12):
                self._adjust(context,"ratio",self.drag_ratio)
                self.area.tag_redraw()
            return None
        x, y = e.mouse_x-self.region.x, e.mouse_y-self.region.y
        hit = next((key for key,(a,b,w,h) in reversed(self.hits.items())
                    if a<=x<a+w and b<=y<b+h),None)
        if e.type == 'WINDOW_DEACTIVATE':
            self.drag = self.press = self.drag_ratio = None
        elif e.type in {'ESC','RIGHTMOUSE'} and e.value == 'PRESS':
            if self.edit:
                self.edit, self.notice = None, ""
            elif self.picker:
                self.picker = False
            else:
                return {'CANCELLED'}
        elif e.type in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:
            if hit == self.hover and not self.drag:
                return None
            self.keyboard = False
            self.hover = hit
            if self.drag:
                self._move(x,y)
        elif e.type in {'LEFTMOUSE','MIDDLEMOUSE'}:
            if e.value == 'PRESS':
                self.keyboard = False
                if self.edit:
                    self.edit, self.notice = None, ""
                    if hit != "back":
                        self.area.tag_redraw()
                        return None
                self.start = (x,y)
                self.press = hit
                if hit in ('orbit','divider','slider','light'):
                    self.drag = hit
                    if hit == 'orbit' and (e.shift or e.type=='MIDDLEMOUSE'):
                        self.drag = 'pan'
                    if hit in ('slider','divider','light'):
                        self._move(x,y)
            elif e.value == 'RELEASE':
                drag, press = self.drag, self.press
                self.drag = self.press = None
                if drag == 'slider':
                    self._slide(x)
                    value, self.drag_ratio = self.drag_ratio, None
                    if value != self.review.options["ratio"]:
                        self._adjust(context,"ratio",value)
                elif not drag and hit and hit == press and e.type == 'LEFTMOUSE':
                    result = self._action(context,hit)
                    if result:
                        return result
        elif e.type in ('WHEELUPMOUSE','WHEELDOWNMOUSE') and not self.edit:
            direction = 1 if e.type == 'WHEELUPMOUSE' else -1
            if hit in ('orbit','divider'):
                self.orbit.zoom = min(30.0,max(0.15,self.orbit.zoom*(1.15**direction)))
            elif hit == 'slider' or (hit and hit.startswith('value:')):
                self._step(context,'ratio' if hit == 'slider' else hit[6:],direction)
        elif e.value == 'PRESS':
            if self.edit:
                self._input(context,e)
            elif e.type == 'TAB':
                choices = [k for k in self.hits if k not in {'orbit','divider','dismiss'}]
                if choices:
                    index = choices.index(self.tab) if self.tab in choices else (0 if e.shift else -1)
                    self.tab = choices[(index+(-1 if e.shift else 1))%len(choices)]
                    self.keyboard, self.hover = True, None
            elif self.keyboard and self.tab in self.hits and e.type in {'RET','NUMPAD_ENTER','SPACE'}:
                result = self._action(context,self.tab)
                if result:
                    return result
            elif e.type in {'LEFT_ARROW','RIGHT_ARROW'}:
                d = 1 if e.type=='RIGHT_ARROW' else -1
                if self.keyboard and self.tab=='slider' and 'slider' in self.hits:
                    self._step(context,'ratio',d)
                elif self.keyboard and self.tab=='light' and 'light' in self.hits:
                    self.angle = (self.angle+d*0.08726646) % 6.283185307
                elif not self.picker and self.mode=='split':
                    self.cut = max(0.1,min(0.9,self.cut+0.025*d))
            elif not self.picker:
                keys = ('ONE','TWO','THREE','FOUR')
                if e.type in keys and self.review:
                    self._action(context,"mode:"+MODES[keys.index(e.type)])
                elif e.type=='HOME':
                    self._action(context,'reset')
                elif e.type=='W' and self.review:
                    self._shade("material" if self.shade=='wire' else "wire")
        self.area.tag_redraw()
        return None


def _invalidate(*_args):
    if _active and _active.inline:
        _active.invalid = True


def _changed(scene, graph):
    session = _active
    if not session or session.closed or session.origin != scene.session_uid:
        return
    # Free the GPU resources only from the modal event handler, never while evaluating.
    for update in graph.updates:
        block = update.id.original
        if block is None:
            continue
        if block.session_uid in session.watched and (update.is_updated_geometry or update.is_updated_transform):
            session.invalid = True
            return
        if update.is_updated_geometry or update.is_updated_shading or update.is_updated_transform:
            session.orbit.editor_key = None


def _on_load(*_args):
    if _active:
        _active.close(restore=False)


class VIEW3D_OT_meldor_review(bpy.types.Operator):
    bl_idname = "view3d.meldor_review"
    bl_label = "Meldor Compare"
    bl_description = "Inspect the original and the proposed shape at the same scale"
    bl_options = {'UNDO'}

    entry: EnumProperty(items=(('AUTO',"Selection",""),('bevel',"Bevel",""),
                               ('reduce',"Decimate",""),('surface',"Surface",""),('PROPOSAL',"Proposal","")),
                        default='AUTO',options={'SKIP_SAVE','HIDDEN'})

    @classmethod
    def description(cls, context, properties):
        if properties.entry == 'surface':
            return tr("Inspect Surface. Compare edges, render UVs and materials in the current view",
                      "仕上がりを比較。今の視点で辺、レンダリング用のUV、材質を見比べます")
        return tr(cls.bl_description, "変更前と変更案を同じ縮尺で確認します")

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", cls.bl_label): "Meldor 変更を比較",
            ("*", cls.bl_description): "変更前と変更案を同じ縮尺で確認します",
        }})

    @classmethod
    def unregister(cls):
        _on_load()
        bpy.app.translations.unregister(__name__)

    @classmethod
    def poll(cls, context):
        return _active is None and not bpy.app.background and bool(_supported(context))

    def invoke(self, context, event):
        global _active
        area = _area(context.window,context.area)
        session = self.session = _Session(context, area)
        try:
            with context.temp_override(window=context.window,area=area,region=_region(area)):
                session.open(context, self.entry)
            _active = session
            context.window_manager.modal_handler_add(self)
        except Exception as exc:
            session.close()
            self.report({'ERROR'}, _issue(exc))
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        s = self.session
        try:
            result = s.handle(context,event)
        except ReferenceError:
            result = {'CANCELLED'}
        except _ERRORS as exc:
            s.notice = _issue(exc)
            s.drag = s.press = s.drag_ratio = None
            s.area.tag_redraw()
            result = None
        except Exception:
            traceback.print_exc()
            result = {'CANCELLED'}
        if result == {'PASS_THROUGH'}:
            return result
        if result:
            s.close()
            if s.failed:
                self.report({'WARNING'}, tr("Could not draw the preview.", "比較を表示できませんでした"))
            return result
        return {'RUNNING_MODAL'}

    def cancel(self, _context):
        self.session.close()


class VIEW3D_OT_meldor_end_compare(bpy.types.Operator):
    bl_idname = "view3d.meldor_end_compare"
    bl_label = "End Comparison"
    bl_options = {'INTERNAL'}

    @classmethod
    def description(cls, context, properties):
        return tr("End comparison without applying the preview", "変更を加えずに比較を終了します")

    @classmethod
    def poll(cls, context):
        return bool(_active and _active.inline and _active.area == context.area)

    def execute(self, context):
        _active.close()
        return {'FINISHED'}


classes = (VIEW3D_OT_meldor_review, VIEW3D_OT_meldor_end_compare)
