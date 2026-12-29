# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in local AI commands. Each transform is a native undoable action."""
import atexit
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import bpy
from mathutils import Vector
from bpy_extras.view3d_utils import location_3d_to_region_2d
from .meldor_mesh_ui import text

_session = None
_transform_fields = {
    'move': ('location', 'lock_location'),
    'rotate': ('rotation_euler', 'lock_rotation'),
    'scale': ('scale', 'lock_scale'),
}
_labels = {
    'select': ('Select', '選択'),
    'move': ('Move', '移動'),
    'rotate': ('Rotate', '回転'),
    'scale': ('Scale', '拡縮'),
}


def _write(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf8')
    tmp.replace(path)


def _point(region, space, obj):
    return location_3d_to_region_2d(region, space.region_3d, obj.matrix_world.translation)


def _remove_session_dir(folder):
    # Blender may already have destroyed its UI when Python exits.
    if folder.is_symlink() or folder.is_junction():
        return
    try:
        (folder/'ready.json').unlink(missing_ok=True)
        for p in folder.iterdir():
            if re.fullmatch(r'(ready|[a-f0-9]{32})\.(job|tmp|result|working|send)', p.name):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
        folder.rmdir()
    except OSError:
        pass


def _clear():
    global _session
    s, _session = _session, None
    if s is None:
        return
    if bpy.app.timers.is_registered(_poll):
        bpy.app.timers.unregister(_poll)
    if _before_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_before_load)
    if s['dir'] is not None:
        atexit.unregister(_remove_session_dir)
        _remove_session_dir(s['dir'])


def _before_load(*args):
    try:
        if _session and _session.get('active'):
            _session['active'].finish(bpy.context, False, 'File or view changed')
    finally:
        _clear()


def _same_view(s):
    try:
        win = s['win']
        return (win in tuple(bpy.context.window_manager.windows) and win.scene == s['scene']
                and win.view_layer == s['layer'] and s['area'] in tuple(win.screen.areas)
                and s['area'].type == 'VIEW_3D')
    except ReferenceError:
        return False


def _reply(s, ok, message, **values):
    path = s.pop('path', None)
    s['active'] = None
    s['status'] = message
    if s.get('local'):
        _dialog['reply']=message
        _clear()
    if path:
        try:
            _write(path.with_suffix('.result'), dict(ok=ok, message=message, **values))
            path.unlink(missing_ok=True)
        except OSError:
            s['status'] = text('Could not write reply', '結果の書き込みに失敗しました')
    try:
        s['area'].tag_redraw()
    except ReferenceError:
        pass


def _next_request(s):
    for path in sorted(s['dir'].glob('*.job')):
        if not re.fullmatch('[a-f0-9]{32}', path.stem):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            # Claim before validation so a rejected file gets exactly one reply.
            s['path'] = path.rename(path.with_suffix('.working'))
        except OSError:
            # A writer may still hold the file or have withdrawn it.
            continue
        with s['path'].open('rb') as stream:
            data = stream.read(4097)
        if len(data) > 4096:
            raise ValueError('Request exceeds 4096 bytes')
        job = json.loads(data.decode('utf8'))
        if not isinstance(job, dict) or not -2 <= time.time()-job.get('sent', 0) <= 12:
            raise ValueError('Expired request')
        if set(job)-{'op','target','value','seconds','sent'}:
            raise ValueError('Unsupported request fields')
        return job
    return None


def _poll():
    s = _session
    if not s:
        return None
    if not _same_view(s):
        _before_load()
        return None
    if s.get('active'):
        return 0.1
    try:
        win = s['win']
        area = s['area']
        reg = next(r for r in area.regions if r.type == 'WINDOW')
        if not s.get('local'):
            job = _next_request(s)
            if job is None:
                return 0.12
        with bpy.context.temp_override(window=win, area=area, region=reg):
            ctx = bpy.context
            if s.get('local'):
                job=s['local']
                obj=ctx.view_layer.objects.active
                if not obj or _identity(ctx,obj)!=_dialog.get('identity') or not obj.select_get():
                    raise ValueError(text('Target changed','対象が変わりました'))
            if ctx.mode != 'OBJECT' or any(w.modal_operators for w in ctx.window_manager.windows):
                raise ValueError(text('Editor busy', '操作中のため見送りました'))
            if job.get('op') == 'list':
                _reply(s, True, 'Ready', objects=[o.name for o in ctx.visible_objects])
                return 0.1
            name = job.get('target')
            obj = ctx.view_layer.objects.get(name) if isinstance(name, str) else None
            if not obj or obj not in ctx.selectable_objects or not obj.is_editable or obj.library:
                raise ValueError(text('Choose a visible editable object', '編集可能な表示中の物体を指定してください'))
            op = job.get('op')
            if op not in _labels:
                raise ValueError('Unsupported operation')
            v = job.get('value', [])
            dur = job.get('seconds', 1.2)
            if not isinstance(v, list) or len(v) != (0 if op == 'select' else 3):
                raise ValueError('Expected three axis values')
            if not all(type(x) in (float, int) and math.isfinite(x) and abs(x)<=1e5 for x in [dur]+v):
                raise ValueError('Invalid number')
            if not 0.4 <= dur <= 10 or (op == 'scale' and not all(0.001 <= x <= 100 for x in v)):
                raise ValueError('Out of range')
            if op != 'select':
                if obj.constraints or obj.animation_data or obj.parent or obj.rigid_body:
                    raise ValueError('Choose an unrigged, unparented object')
                if op == 'rotate' and obj.rotation_mode in {'QUATERNION','AXIS_ANGLE'}:
                    raise ValueError('Euler rotation required')
                locks = getattr(obj, _transform_fields[op][1])
                if any(locks):
                    raise ValueError('Transform is locked')
            p = _point(reg, area.spaces.active, obj)
            if p is None or not (0 <= p.x < reg.width and 0 <= p.y < reg.height):
                raise ValueError(text('Frame the object first', '対象を画面内に表示してください'))
            if s.get('local') and _scale_axis(job) is not None:
                dur=2.4
            s.update(job=job, obj=obj, duration=dur)
            result = bpy.ops.meldor.live_action('INVOKE_DEFAULT')
            if 'RUNNING_MODAL' not in result:
                raise ValueError('Cannot start action')
    except (OSError, ReferenceError, TypeError, ValueError, RuntimeError, StopIteration, OverflowError) as error:
        _reply(s, False, str(error))
        if isinstance(error, (ReferenceError,StopIteration)):
            _clear()
            return None
    return None if s.get("local") else 0.12


def _paint(action):
    import blf
    import gpu
    from gpu_extras.batch import batch_for_shader
    ctx = bpy.context
    if not _session or ctx.area != _session['area'] or ctx.region != action.region:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    def polygon(points, color):
        coords = [(points[i][0], points[i][1], 0.0) for k in range(1,len(points)-1) for i in (0,k,k+1)]
        shader.bind()
        shader.uniform_float('color',color)
        batch_for_shader(shader,'TRIS',{'pos':coords}).draw(shader)
    def rect(x,y,w,h,c):
        polygon(((x,y),(x+w,y),(x+w,y+h),(x,y+h)),c)
    def disc(x,y,r,c):
        polygon([(x+r*math.cos(i*math.pi/20),y+r*math.sin(i*math.pi/20)) for i in range(40)],c)
    def capsule(x,y,w,h,c):
        rect(x+h/2,y,w-h,h,c)
        for dx in (h/2,w-h/2):
            disc(x+dx,y+h/2,h/2,c)
    def label(x,y,content,color):
        blf.position(0,x,y,0)
        blf.color(0,*color)
        blf.draw(0,content)
    accent=(0.12,0.92,0.78,1.)
    ink=(0.018,0.043,0.062,0.98)
    white=(0.96,1.,1.,1.)
    points=[]
    for item in action.targets:
        world=item.matrix_world
        for corner in item.bound_box:
            screen=location_3d_to_region_2d(ctx.region,ctx.region_data,world @ Vector(corner))
            if screen is not None:
                points.append(screen)
    if not points:
        return
    rw,rh=ctx.region.width,ctx.region.height
    if rw<140 or rh<96:
        return
    dx=9+7*max(0.,1-action.phase*5)
    x0=max(6,min(p.x for p in points)-dx)
    x1=min(rw-6,max(p.x for p in points)+dx)
    y0=max(6,min(p.y for p in points)-dx)
    y1=min(rh-6,max(p.y for p in points)+dx)
    if x0>=x1 or y0>=y1:
        return
    old=gpu.state.blend_get()
    gpu.state.blend_set('ALPHA')
    try:
        if action.axis is not None and action.obj.type=='MESH':
            i=action.axis
            bounds=action.obj.bound_box
            lo,hi=Vector(bounds[0]),Vector(bounds[6])
            ends=[]
            for side in (lo,hi):
                p=(lo+hi)*.5
                p[i]=side[i]
                ends.append(location_3d_to_region_2d(ctx.region,ctx.region_data,action.obj.matrix_world @ p))
            if None not in ends and (ends[1]-ends[0]).length>6:
                a,b=ends
                normal=Vector((a.y-b.y,b.x-a.x)).normalized()
                tint=((1.,.32,.32,1.),(.46,.95,.31,1.),(.35,.68,1.,1.))[i]
                for w,c in ((2.3,ink),(1.1,tint)):
                    n=normal*w
                    polygon((a+n,a-n,b-n,b+n),c)
                for p in ends:
                    disc(p.x,p.y,5.,ink)
                    disc(p.x,p.y,3.4,tint)
        arm=min(23,(x1-x0)*.28,(y1-y0)*.28)
        for x,sx in ((x0,1),(x1,-1)):
            for y,sy in ((y0,1),(y1,-1)):
                for stroke,c in ((4.6,ink),(2.4,accent)):
                    half=stroke/2
                    rect(min(x,x+sx*arm)-half,y-half,arm+stroke,stroke,c)
                    rect(x-half,min(y,y+sy*arm)-half,stroke,arm+stroke,c)
        blf.size(0,14)
        title=action.obj.name
        suffix='   /   '+action.title
        while title and blf.dimensions(0,title+suffix)[0]>rw-88:
            title=title[:-1]
        if title!=action.obj.name:
            title+='…'
        width=blf.dimensions(0,title+suffix)[0]+58
        left=max(6,min((x0+x1-width)/2,rw-width-6))
        bottom=y1+10 if y1+48<rh else max(8,y0-42)
        capsule(left,bottom,width,32,ink)
        label(left+12,bottom+11,'AI',accent)
        label(left+37,bottom+11,title+suffix,white)
        rect(left+15,bottom+4,width-30,2,(.18,.28,.32,1.))
        rect(left+15,bottom+4,(width-30)*action.phase,2,accent)
    finally:
        gpu.state.blend_set(old)


def _pace(context):
    return int(context.window_manager.meldor_live_speed)


def _speed_key(context,event):
    if event.type not in {'UP_ARROW','DOWN_ARROW'} or event.value!='PRESS':
        return
    if not event.is_repeat:
        step=1 if event.type=='UP_ARROW' else -1
        context.window_manager.meldor_live_speed=str(max(1,min(4,_pace(context)+step)))
        context.area.tag_redraw()


class MELDOR_OT_live_action(bpy.types.Operator):
    bl_idname='meldor.live_action'
    bl_label='AI Live Edit'
    bl_options={'INTERNAL','UNDO','BLOCKING'}

    def invoke(self, context, event):
        s=_session
        if not s or s.get('active') or not (s.get('path') or s.get('local')):
            return {'CANCELLED'}
        self.s=s
        self.obj=s['obj']
        self.region=context.region
        self.area=context.area
        self.op=s['job']['op']
        self.axis=_scale_axis(s['job']) if s.get('local') else None
        self.title=_axis_title(self.axis,1) if self.axis is not None else text(*_labels[self.op])
        if self.op!='select':
            self.field,self.locks=_transform_fields[self.op]
            self.original=getattr(self.obj,self.field).copy()
            self.last_written=tuple(self.original)
        self.selected=list(context.selected_objects)
        self.previous=context.view_layer.objects.active
        self.phase=0.
        self.targets=[self.obj]
        self.targets.extend(o for o in self.obj.children_recursive[:128]
                            if o.visible_get() and o.type in {'MESH','CURVE','FONT','SURFACE'})
        self.chosen=False
        self.closed=False
        self.start=time.perf_counter()
        self.overlay=bpy.types.SpaceView3D.draw_handler_add(_paint,(self,),'WINDOW','POST_PIXEL')
        self.timer=context.window_manager.event_timer_add(1/60,window=context.window)
        s.update(active=self,status=self.title+' · '+self.obj.name)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish(self, context, ok, message):
        if self.closed:
            return {'CANCELLED'}
        self.closed=True
        bpy.types.SpaceView3D.draw_handler_remove(self.overlay,'WINDOW')
        context.window_manager.event_timer_remove(self.timer)
        values={}
        try:
            if not ok and self.chosen:
                if self.op!='select':
                    # Another editor may have changed just one axis during the animation.
                    current=tuple(getattr(self.obj,self.field))
                    restored=[start if now==last else now for start,now,last in
                              zip(self.original,current,self.last_written)]
                    if tuple(restored)!=current:
                        setattr(self.obj,self.field,restored)
                layer=self.s['layer']
                self.obj.select_set(False,view_layer=layer)
                for item in self.selected:item.select_set(True,view_layer=layer)
                layer.objects.active=self.previous
            if ok:
                values=dict(target=self.obj.name,location=list(self.obj.location),
                            rotation=list(self.obj.rotation_euler),scale=list(self.obj.scale))
        except (ReferenceError,RuntimeError):
            ok=False
            message='Object context changed'
        _reply(self.s,ok,message,**values)
        if self.s.get('disconnect') and _session is self.s:
            _clear()
        return {'FINISHED'} if ok else {'CANCELLED'}

    def cancel(self, context):
        self.finish(context,False,'Cancelled')

    def modal(self, context, event):
        if self.closed:
            return {'CANCELLED'}
        if event.type=='ESC' or self.s.pop('cancel',False):
            return self.finish(context,False,text('Cancelled','取り消しました'))
        if event.type!='TIMER':
            if self.s.get('local') and context.area==self.area:
                _speed_key(context,event)
            return {'RUNNING_MODAL'}
        try:
            if context.area!=self.area or not _same_view(self.s) or context.mode!='OBJECT':
                return self.finish(context,False,'View changed')
            if self.op!='select' and (tuple(getattr(self.obj,self.field))!=self.last_written
                                      or any(getattr(self.obj,self.locks))):
                return self.finish(context,False,text('Edit interrupted. Other changes kept.',
                                                      '別の変更を残して操作を中止しました'))
            now=time.perf_counter()
            if self.s.get('local'):
                # Accumulate progress across speed changes. Keep a redraw stall
                # from skipping the entire motion in a single frame.
                delta=(now-self.start)*_pace(context)/self.s['duration']
                limit=.075 if self.axis is not None else .125
                self.phase=min(1.,self.phase+min(limit,max(0.,delta)))
                self.start=now
            else:
                # External agents supply their own duration in seconds.
                self.phase=min(1.,(now-self.start)/self.s['duration'])
            def ease(t):
                t=min(1.,max(0.,t))
                return t*t*(3-2*t)
            if self.phase>=0.25:
                if not self.chosen:
                    for item in self.selected:item.select_set(False)
                    self.obj.select_set(True)
                    context.view_layer.objects.active=self.obj
                    self.chosen=True
                t=ease((self.phase-0.25)/0.68)
                if self.op!='select':
                    v=Vector(self.s['job']['value'])
                    if self.op=='move':self.obj.location=self.original+v*t
                    if self.op=='rotate':
                        self.obj.rotation_euler=[a+math.radians(b)*t for a,b in zip(self.original,v)]
                    if self.op=='scale':
                        if self.axis is not None:
                            self.title=_axis_title(self.axis,1+(self.s['job']['value'][self.axis]-1)*t)
                            self.s['status']=self.title+' · '+self.obj.name
                        self.obj.scale=[a*(1+(b-1)*t) for a,b in zip(self.original,v)]
                    self.last_written=tuple(getattr(self.obj,self.field))
                context.view_layer.update()
            self.area.tag_redraw()
            if self.phase>=1.:
                return self.finish(context,True,text('Done','完了'))
        except (ReferenceError,RuntimeError,ValueError,TypeError) as e:
            return self.finish(context,False,str(e))
        return {'RUNNING_MODAL'}


class MELDOR_OT_live_toggle(bpy.types.Operator):
    bl_idname='meldor.live_toggle'
    bl_label='AI Live'

    def execute(self, context):
        global _session
        if _dialog.get('plan') or _dialog.get('process'):
            return {'CANCELLED'}
        if _session:
            if context.window != _session['win'] or context.area != _session['area']:
                return {'CANCELLED'}
            if _session.get('active'):
                _session['disconnect']=True
                _session['cancel']=True
                return {'FINISHED'}
            _clear()
        else:
            if context.area.type!='VIEW_3D' or context.mode!='OBJECT':
                return {'CANCELLED'}
            base=Path(os.environ.get('LOCALAPPDATA',tempfile.gettempdir()))/'Meldor'/'Live'
            base.mkdir(parents=True,exist_ok=True)
            d=Path(tempfile.mkdtemp(dir=base,prefix='session-'))
            _session=dict(win=context.window,scene=context.scene,layer=context.view_layer,
                          area=context.area,dir=d,status=text('Ready','待機中'))
            atexit.register(_remove_session_dir,d)
            try:
                _write(d/'ready.json',dict(pid=os.getpid(),session=d.name))
            except OSError:
                _clear()
                return {'CANCELLED'}
            bpy.app.handlers.load_pre.append(_before_load)
            bpy.app.timers.register(_poll,first_interval=.12)
        context.area.tag_redraw()
        return {'FINISHED'}



# One in-memory thread per open editor. Credentials are never operator arguments.
from . import meldor_chat as chat
import subprocess
from bpy.app.handlers import persistent

_dialog = {}
_secret = ''
_fields = ('meldor_prompt','meldor_provider','meldor_model','meldor_password','meldor_live_speed')

def _set_password(self,value):
    global _secret
    _secret=value.strip()
    if _secret and not _dialog.get('process'):
        _dialog.pop('reply',None)

def _get_password(self):
    return _secret

def _invalidate(self,context):
    if not _dialog.get('process'):
        _dialog.clear()

def register():
    wm=bpy.types.WindowManager
    wm.meldor_live_speed=bpy.props.EnumProperty(
        name='Playback speed',items=[(str(n),f'{n}×','') for n in range(1,5)],
        default='2',options={'SKIP_SAVE'})
    wm.meldor_prompt=bpy.props.StringProperty(name='Message',maxlen=401,options={'SKIP_SAVE'})
    wm.meldor_provider=bpy.props.EnumProperty(name='Connection',items=[
        ('LOCAL','Local','Offline commands · オフラインの定型指示'),
        ('CODEX','ChatGPT · Codex','Codex CLI with your ChatGPT plan'),
        ('API','OpenAI API','Billed separately · 従量課金')],default='LOCAL',options={'SKIP_SAVE'},update=_invalidate)
    wm.meldor_model=bpy.props.StringProperty(name='Model',default='gpt-4.1-mini',maxlen=81,options={'SKIP_SAVE'})
    wm.meldor_password=bpy.props.StringProperty(name='API key',subtype='PASSWORD',options={'HIDDEN','SKIP_SAVE'},
        maxlen=501,get=_get_password,set=_set_password)
    if _reset_chat not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_reset_chat)
    if _reset_chat_fields not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_reset_chat_fields)

def unregister():
    _before_load()
    _reset_chat(None)
    if _reset_chat in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_reset_chat)
    if _reset_chat_fields in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_reset_chat_fields)
    for name in _fields:
        if hasattr(bpy.types.WindowManager,name):
            delattr(bpy.types.WindowManager,name)

def _contain_worker(pid):
    """Keep a private Windows job for this request until the editor releases it."""
    import ctypes
    from ctypes import wintypes as wt

    class BasicLimits(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                    ('flags', wt.DWORD), ('working_min', ctypes.c_size_t),
                    ('working_max', ctypes.c_size_t), ('active_limit', wt.DWORD),
                    ('affinity', ctypes.c_size_t), ('priority', wt.DWORD),
                    ('scheduling', wt.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [('basic', BasicLimits), ('io', ctypes.c_uint64 * 6),
                    ('memory', ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (wt.LPVOID, wt.LPCWSTR)
    kernel.CreateJobObjectW.restype = wt.HANDLE
    kernel.SetInformationJobObject.argtypes = (wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD)
    kernel.SetInformationJobObject.restype = wt.BOOL
    kernel.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.AssignProcessToJobObject.argtypes = (wt.HANDLE, wt.HANDLE)
    kernel.AssignProcessToJobObject.restype = wt.BOOL
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    kernel.CloseHandle.restype = wt.BOOL

    # The worker blocks on stdin. Assign it before sending any request, so its
    # CLI descendants inherit the job. Only the editor owns the job handle.
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        process = kernel.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel.AssignProcessToJobObject(job, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(process)
    except BaseException:
        kernel.CloseHandle(job)
        raise
    return lambda: kernel.CloseHandle(job)


def _release_worker_job():
    close_job = _dialog.pop('close_job', None)
    if close_job is not None:
        close_job()
    directory = _dialog.pop('worker_directory', None)
    if directory is None:
        return

    # Windows can keep the current directory locked briefly after job close.
    # Never discard a valid proposal because cleanup has to wait.
    attempts = 0

    def cleanup():
        nonlocal attempts
        try:
            os.rmdir(directory)
        except FileNotFoundError:
            pass
        except OSError:
            attempts += 1
            if attempts < 20:
                return 0.25
        return None

    if cleanup() is not None:
        bpy.app.timers.register(cleanup, first_interval=0.25, persistent=True)


def _stop_worker():
    proc=_dialog.pop('process',None)
    _dialog.pop('deadline',None)
    _release_worker_job()
    if proc:
        try:
            if proc.poll() is None:
                proc.terminate()
        finally:
            proc.stdout.close()

def _end_wait(message):
    _stop_worker()
    _dialog.clear()
    _dialog['reply']=message
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()

@persistent
def _reset_chat_fields(*args):
    # Loading without the file's UI reuses the previous window manager.
    # Reset only after a successful load, including any restored UI fields.
    for wm in bpy.data.window_managers:
        for name in ('meldor_prompt', 'meldor_model', 'meldor_provider', 'meldor_live_speed'):
            wm.property_unset(name)


@persistent
def _reset_chat(*args):
    global _secret
    _secret=''
    if bpy.app.timers.is_registered(_watch_plan):
        bpy.app.timers.unregister(_watch_plan)
    _stop_worker()
    _dialog.clear()
    if bpy.app.timers.is_registered(_receive):
        bpy.app.timers.unregister(_receive)

def _scale_axis(job):
    if job['op']!='scale':
        return None
    changed=[i for i,k in enumerate(job['value']) if k!=1]
    return changed[0] if len(changed)==1 else None


def _axis_title(i,ratio):
    return text('Local ','ローカル ')+f"{'XYZ'[i]}  ×{ratio:.3g}"


def _describe(job):
    axis=_scale_axis(job)
    if axis is not None:
        return text('Scale · ','拡縮 · ')+_axis_title(axis,job['value'][axis])
    title=text(*_labels[job['op']])
    if job['op']=='select':
        return title
    return title+'  '+'  '.join(f'{axis} {v:g}' for axis,v in zip('XYZ',job['value']))

def _watch_plan():
    owner=_dialog.get('owner')
    if not owner or not _dialog.get('plan'):
        return None
    if not _same_view(owner):
        _dialog.clear()
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type=='VIEW_3D':
                    area.tag_redraw()
        return None
    return 0.25


def _other_view(context):
    owner=_dialog.get('owner')
    return bool(owner and
                (context.window!=owner['win'] or context.area!=owner['area']))


def _answer(result):
    if 'error' in result:
        err=result['error']
        if err=='login':
            msg=text('Sign in to ChatGPT with Codex','CodexでChatGPTにログインしてください')
        elif err=='cli':
            msg=text('codex.exe not found on PATH','codex.exe が見つかりません')
        elif err=='isolation':
            msg=text('Update Codex. No message sent.','Codexの更新が必要です。送信していません')
        elif err.startswith('http '):
            msg=text('API request failed','APIの接続に失敗しました')+' · '+err
        else:
            msg=text('No valid reply. Check settings.','接続設定を確認してください。操作は行っていません')
        _dialog['reply']=msg
    elif result.get('connected'):
        _dialog['reply']=text('Signed in with ChatGPT','ChatGPTログイン確認済み')
    else:
        plan=chat.valid(result)
        _dialog['reply']=plan['reply']
        if plan['op']!='reply':
            if not _same_view(_dialog['owner']):
                _dialog.clear()
                return
            _dialog['plan']=plan
            if not bpy.app.timers.is_registered(_watch_plan):
                bpy.app.timers.register(_watch_plan,first_interval=.25)

def _receive():
    proc=_dialog.get('process')
    if not proc:
        return None
    if not _online_allowed():
        _end_wait(text('Online access turned off. Reply ignored. Usage may still count.',
                       '通信がオフになったため応答を破棄しました。送信分は利用枠や料金に計上される場合があります'))
        _dialog['offline_stop']=True
        return None
    if _dialog.get('owner') and not _same_view(_dialog['owner']):
        _end_wait(text('Original view closed. Reply ignored.','元のビューが閉じたため応答を破棄しました'))
        return None
    if proc.poll() is None:
        if time.monotonic()>=_dialog['deadline']:
            _end_wait(text('Timed out. No edit made.','応答がないため待機を終了しました。操作はしていません'))
            return None
        return .2
    _dialog.pop('process')
    _dialog.pop('deadline',None)
    _release_worker_job()
    try:
        payload=json.loads(proc.stdout.read(4096))
        if proc.returncode or type(payload) is not dict:
            raise ValueError()
        _answer(payload)
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):
        _dialog['reply']=text('No valid reply','応答を確認できませんでした')
    finally:
        proc.stdout.close()
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()

def _online_allowed():
    # Respect the effective policy, including the command-line override.
    return bpy.app.online_access


def _start_worker(request):
    root=Path(bpy.app.binary_path).parent
    version='%d.%d'%bpy.app.version[:2]
    py=root/version/'python/bin/python.exe'
    data=json.dumps(request,ensure_ascii=False).encode('utf8')
    if len(data)>3900:
        raise ValueError('length')
    env={k:v for k,v in os.environ.items() if k.upper() in {
        'SYSTEMROOT','WINDIR','PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA','APPDATA','PATH',
        'PATHEXT','USERPROFILE','HOME','CODEX_HOME','TEMP','TMP','SYSTEMDRIVE','PROGRAMDATA',
        'COMSPEC','USERNAME','USERDOMAIN','OS','PROCESSOR_ARCHITECTURE'}}
    args = [str(py), '-I', '-B', str(Path(chat.__file__).resolve())]
    managed = os.name == 'nt' and request['provider'] == 'CODEX' and request['action'] == 'ask'
    directory = None
    p = None
    try:
        if managed:
            directory = tempfile.mkdtemp(prefix='meldor-request-')
            _dialog['worker_directory'] = directory
            args.append('--editor-owned-cwd')
        p = subprocess.Popen(args, env=env, cwd=directory,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with p.stdin:
            if managed:
                _dialog['close_job'] = _contain_worker(p.pid)
            p.stdin.write(data)
        _dialog['process']=p
        _dialog['deadline']=time.monotonic()+{'login':210,'status':30}.get(request['action'],135)
        bpy.app.timers.register(_receive,first_interval=.15)
    except Exception:
        _dialog.pop('process',None)
        _dialog.pop('deadline',None)
        _release_worker_job()
        if p is not None:
            if p.poll() is None:
                p.terminate()
            p.stdout.close()
        raise

class MELDOR_OT_chat(bpy.types.Operator):
    bl_idname='meldor.live_chat'
    bl_label='AI Live Chat'
    bl_options={'INTERNAL'}
    action:bpy.props.StringProperty(default='ask',options={'SKIP_SAVE'})

    def execute(self,context):
        global _session
        context.area.tag_redraw()
        wm=context.window_manager
        provider=wm.meldor_provider
        if self.action=='stop_waiting':
            if not _dialog.get('process') or _other_view(context):
                return {'CANCELLED'}
            if bpy.app.timers.is_registered(_receive):
                bpy.app.timers.unregister(_receive)
            _end_wait(text('Stopped waiting. Usage may still count.',
                           '待機を終了しました。送信済みの利用分は取り消せません'))
            return {'FINISHED'}
        if _session or _dialog.get('process') or context.mode!='OBJECT' or (_dialog.get('plan') and _other_view(context)):
            return {'CANCELLED'}
        if self.action=='discard':
            _dialog.clear()
            return {'FINISHED'}
        if self.action=='clear':
            _reset_chat()
            wm.meldor_prompt=''
            return {'FINISHED'}
        if (provider!='LOCAL' and self.action in ('status','login','ask')
                and not _online_allowed()):
            return {'CANCELLED'}
        if self.action in ('status','login') and provider=='CODEX':
            _dialog.clear()
            _dialog['owner']=dict(win=context.window,area=context.area,
                                  scene=context.scene,layer=context.view_layer)
            try:
                _start_worker(dict(action=self.action,provider=provider,prompt=''))
            except (OSError,ValueError):
                _answer({'error':'request'})
            return {'FINISHED'}
        obj=context.active_object
        if self.action=='apply':
            plan=_dialog.pop('plan',None)
            if not plan:
                return {'CANCELLED'}
            if not obj or _identity(context,obj)!=_dialog.get('identity') or not obj.select_get():
                _dialog['reply']=text('Target changed. Ask again.','対象か状態が変わりました。再度指示してください')
                return {'CANCELLED'}
            _session=dict(win=context.window,scene=context.scene,layer=context.view_layer,area=context.area,dir=None,
                status=text('Starting','準備中'),local=dict(op=plan['op'],value=plan['value'],target=obj.name))
            bpy.app.handlers.load_pre.append(_before_load)
            bpy.app.timers.register(_poll,first_interval=.12)
            return {'FINISHED'}
        if self.action!='ask' or _dialog.get('plan'):
            return {'CANCELLED'}
        msg=wm.meldor_prompt.strip()
        if not msg or not obj or not obj.select_get():
            _dialog['reply']=text('Select an object and enter a message','対象を選び、指示を入力してください')
            return {'CANCELLED'}
        _dialog.clear()
        _dialog.update(message=msg,target=obj.name,identity=_identity(context,obj),
                       owner=dict(win=context.window,area=context.area,
                                  scene=context.scene,layer=context.view_layer))
        try:
            if provider=='LOCAL':
                _answer(chat.local(msg))
            else:
                req=dict(provider=provider,action='ask',prompt=msg)
                if provider=='API':
                    key=_secret or os.environ.get('OPENAI_API_KEY','')
                    if not key:
                        _dialog['reply']=text('API key required','APIキーが未設定です')
                        return {'CANCELLED'}
                    req.update(key=key,model=wm.meldor_model.strip())
                _start_worker(req)
        except (ValueError,TypeError,OverflowError,OSError):
            _dialog['reply']=text('Try move 1 0 0, rotate 0 0 30 or scale 2 2 2',
                '例　右に1動かして、Z軸に30度回転、1.2倍にして') if provider=='LOCAL' else text('Connection failed','接続に失敗しました')
            return {'CANCELLED'}
        wm.meldor_prompt=''
        context.area.tag_redraw()
        return {'FINISHED'}

def _identity(ctx,obj):
    return _identity_with_area(ctx.window,ctx.area,ctx.scene,obj)

def _identity_with_area(win,area,scene,obj):
    return (win.as_pointer(),area.as_pointer(),scene.session_uid,win.view_layer.as_pointer(),
            obj.session_uid,obj.name,tuple(obj.location),tuple(obj.rotation_euler),tuple(obj.scale))

def _lines(box,content,context):
    width=max(18,int(context.region.width/(8*context.preferences.system.ui_scale))-8)
    line=''
    for c in content:
        line+=c
        if sum(2 if ord(x)>255 else 1 for x in line)>=width:
            box.label(text=line,translate=False)
            line=''
    if line:
        box.label(text=line,translate=False)

def _chat_ui(layout,ctx):
    if _dialog.get('process') and _other_view(ctx):
        layout.label(text=text('Waiting in another view','別のビューで応答待ちです'),translate=False)
        layout.label(text=text('Return there to stop waiting.','中止は元のビューで行えます'),translate=False)
        return
    if _dialog.get('plan') and _other_view(ctx):
        layout.label(text=text('Review the plan in the original view','操作案は元のビューで確認してください'))
        return
    wm=ctx.window_manager
    busy=bool(_dialog.get('process'))
    provider=wm.meldor_provider
    plan=_dialog.get('plan')
    col=layout.column(align=True)
    col.enabled=not busy
    col.prop(wm,'meldor_provider',text=text('Connect','接続先'))
    if provider!='LOCAL' and not busy and not plan and not _online_allowed():
        if bpy.app.online_access_override:
            col.label(text=text('Started in offline mode','オフライン起動中です'),icon='INFO')
            _lines(col,text('Restart without --offline-mode to connect.',
                            '接続には --offline-mode を外して再起動してください。'),ctx)
        else:
            col.label(text=text('Online access is off','オンラインアクセスはオフです'),icon='INFO')
            _lines(col,text('To connect, enable Allow Online Access in System preferences.',
                            '接続には設定の「システム」でオンラインアクセスを許可してください。'),ctx)
            col.operator('screen.userpref_show',text=text('System preferences','システム設定'),
                         icon='PREFERENCES').section='SYSTEM'
        if _dialog.get('offline_stop') and _dialog.get('reply'):
            _lines(col,_dialog['reply'],ctx)
        if _dialog or _secret or wm.meldor_prompt:
            col.operator('meldor.live_chat',text=text('Clear chat and key','会話とキーを消去'),icon='X').action='clear'
        return
    if provider=='CODEX':
        row=col.row(align=True)
        row.operator('meldor.live_chat',text=text('Check login','ログイン確認')).action='status'
        row.operator('meldor.live_chat',text=text('Sign in','ログイン')).action='login'
        col.label(text=text('Uses your Codex allowance','Codexの利用枠を使用'))
    elif provider=='API':
        col.prop(wm,'meldor_model',text=text('Model','モデル'))
        col.prop(wm,'meldor_password',text=text('API key','APIキー'))
        col.label(text=text('Billed separately · session key','従量課金・キーは一時保持'),icon='INFO')
        if not _secret and os.environ.get('OPENAI_API_KEY'):
            col.label(text='OPENAI_API_KEY',icon='CHECKMARK')
    else:
        col.label(text=text('Offline · move 1 0 0','通信なし・例　右に1動かして'))
        col.label(text=text('Scale one axis · scale x 2','一軸だけ拡縮・例　幅だけ2倍にして'))
    if _dialog:
        box=layout.box().column(align=True)
        if _dialog.get('message'):
            _lines(box,text('You  ','あなた　')+_dialog['message'],ctx)
        if busy:
            box.label(text=text('Waiting for reply…','応答を待っています…'),icon='TIME')
            box.operator('meldor.live_chat',text=text('Stop waiting','応答待ちをやめる'),
                         icon='CANCEL').action='stop_waiting'
        if _dialog.get('reply'):
            _lines(box,_dialog['reply'],ctx)
        if plan:
            box.label(text=_dialog['target'],icon='OBJECT_DATA',translate=False)
            _lines(box,_describe(plan),ctx)
            row=box.row(align=True)
            row.operator('meldor.live_chat',text=text('Apply','適用'),icon='CHECKMARK').action='apply'
            row.operator('meldor.live_chat',text=text('Discard','破棄'),icon='X').action='discard'
    if not busy and not plan:
        target=ctx.active_object
        if target and target.select_get():
            col.label(text=target.name,icon='OBJECT_DATA',translate=False)
        else:
            col.label(text=text('Select an object','対象を選んでください'))
        row=col.row(align=True)
        row.scale_y=1.25
        row.prop(wm,'meldor_prompt',text='',placeholder=text('Message','指示を入力'))
        row=col.row(align=True)
        label={'LOCAL':text('Preview','確認'),'CODEX':text('Send','送信'),'API':text('Send · paid','送信・有料')}[provider]
        row.operator('meldor.live_chat',text=label,icon='FORWARD').action='ask'
        if provider!='LOCAL':
            col.label(text=text('Sends the message only','入力文だけを外部に送信'))
        if _dialog or _secret:
            col.operator('meldor.live_chat',text=text('Clear chat and key','会話とキーを消去'),icon='X').action='clear'


class MELDOR_PT_ai_live(bpy.types.Panel):
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Meldor'
    bl_label='AI Live'
    bl_idname='MELDOR_PT_ai_live'

    def draw(self,context):
        layout=self.layout
        if not _session:
            layout.label(text=text('Chat speed · Default 2×','チャットの動作速度 · 標準 2×'))
            layout.row(align=True).prop(context.window_manager,'meldor_live_speed',expand=True)
            _chat_ui(layout,context)
            if _dialog.get('plan') or _dialog.get('process'):
                return
            layout.separator()
            layout.label(text=text('External local agent','外部エージェント連携'))
            layout.operator('meldor.live_toggle',text=text('Start AI Live','ライブ操作を開始'),icon='PLAY')
        else:
            if context.window != _session['win'] or context.area != _session['area']:
                layout.label(text=text('AI Live is active in another view','別のビューでライブ操作中です'))
                return
            layout.label(text=_session['status'],icon='REC')
            if _session.get('local'):
                layout.label(text=text('Speed','速度')+f'  {_pace(context)}×    ↑ / ↓')
            if _session.get('dir'):
                layout.label(text=_session['dir'].name)
            layout.label(text=text('Esc cancels the current step','Esc で現在の操作を中止'))
            if _session.get('local'):
                return
            layout.operator('meldor.live_toggle',text=text('Stop AI Live','ライブ操作を停止'),icon='PAUSE')


classes=(MELDOR_OT_live_action,MELDOR_OT_live_toggle,MELDOR_OT_chat,MELDOR_PT_ai_live)
