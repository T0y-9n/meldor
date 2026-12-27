# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview scene meshes and generate alternatives in an isolated data-block database."""

from collections import Counter
from math import isfinite

import numpy as np

import meldor as model
from . import mesh_object, parts
from .studio_surface import Shape, check_count


def _assembly_dimensions(design):
    if 'station' in design:
        return {'radius': float(design['station']['radius']),
                'height': float(design['station']['height'])}
    if len(design.get("hulls", ())) == 1:
        sections = design["hulls"][0]["sections"]
        return {'length': sections[-1]["x"] - sections[0]["x"]}
    return {}


def _mesh_stamp(obj):
    roles = [(uv.active, uv.active_render, uv.active_clone) for uv in obj.data.uv_layers]
    return parts.digest([parts._object_stamp(obj, {}, {}), [list(row) for row in obj.matrix_world], roles])


def _mesh_allowed(obj):
    if obj is None or obj.type != 'MESH' or obj.mode != 'OBJECT' or obj.modifiers or obj.constraints or obj.animation_data:
        raise ValueError("Choose a static object in Object Mode")


class Review:
    """Session state is deliberately kept out of the blend file."""
    def __init__(self, context, *, group=None, obj=None, source=None, proposal=None, method='bevel', selection=None, in_editor=False):
        self.in_editor = in_editor
        self.scene_id = context.scene.session_uid
        self.group, self.obj, self.source = group, obj, source
        self.external = proposal is not None
        self.method = method
        self.proposed = {}
        if method not in {'reduce', 'bevel'}:
            raise ValueError("Unknown mesh operation")
        self.options = {}
        self.label = ''
        self.guarded = []
        self.status = None
        self.index = 0
        self.read_only = selection is not None
        if self.read_only:
            if any(x is not None for x in (group, obj, source, proposal)):
                raise ValueError("Choose only one model for inspection")
            self.original = self.design = {}
            self.before = self.after = Shape.scene({ob.name:ob for ob in selection},context)
            self.label = selection[0].name if len(selection)==1 else ''
            self.plan = {'changes': {'update': [], 'add': [], 'remove': [], 'keep': list(self.before.pieces)},
                         'blocked': [], 'modified': []}
            return
        if group is not None:
            if group not in context.scene.collection.children_recursive:
                raise ValueError("Select an assembly in this scene")
            self.state = parts.read(group)
            self.index = self.state['cursor']
            rev = self.state['revisions'][self.index]
            self.design = rev["design"]
            self.label = rev['label']
            check_count(rev["summary"]["triangles"])
            self.before = Shape.scene(parts.members(group, self.state), context)
        elif source:
            geo, self.design, report = model.evaluate(source)
            model._valid(report)
            self.state = {"members": parts._specifications(geo)}
            self.label = source.lstrip('@')
            self.before = Shape.generated(geo, report)
        else:
            _mesh_allowed(obj)
            if obj.get(parts.ID):
                raise ValueError("Select the assembly instead")
            if method == 'reduce' and len(obj.data.uv_layers) > 2:
                raise ValueError("Reduce supports at most two UV maps")
            self.label = obj.name
            self.design = {}
            self.before = Shape.scene({obj.name: obj}, context)
            self.stamp = _mesh_stamp(obj)
        self.original = _assembly_dimensions(self.design)
        if obj is not None:
            self.original = {'ratio': 1.0} if method == 'reduce' else {'width': 0.0, 'segments': 3}
        self.options = self.original.copy()
        if self.external:
            self.options = {}
            self._external(proposal)
        elif obj is not None:
            if method == 'reduce':
                self.adjust('ratio', 0.50, context)
            else:
                extent = np.ptp(np.array([v.co[:] for v in obj.data.vertices]), axis=0)
                self.optimal = float(np.max(extent)) * 0.08
                self.adjust('width', self.optimal, context)
        elif source == '@hull':
            self.adjust('length', self.original['length'] * 1.50, context)
        elif source == '@station':
            self.adjust('radius', self.original['radius'] * 1.25, context)
        else:
            self.compute(context)

    def _external(self, proposal):
        state, plan, geo, resolved, report = model._recheck(self.group, proposal)
        self.proposed = _assembly_dimensions(resolved)
        self.state = state
        self._accept(plan, geo, report)

    def _accept(self, plan, geo, report):
        keep = (set(plan['changes']['keep']), self.before)
        after = Shape.generated(geo, report, keep)
        self.plan, self.after, self.report = plan, after, report
        self.added = Counter('strip' if '_Strip.' in k else
                             'backplate' if '_Backplate.' in k else 'other'
                             for k in plan['changes']['add'])
        self.guarded = list(plan['blocked'])
        if self.group:
            touched = set(plan["changes"]["update"]) | set(plan["changes"]["remove"])
            for n, ob in parts.members(self.group, self.state).items():
                if n in touched and parts.referenced_part(ob):
                    if n not in self.guarded:
                        self.guarded.append(n)

    @property
    def changed(self):
        if self.obj and self.method == 'reduce':
            return self.after.triangles < self.before.triangles
        return any(self.plan['changes'][key] for key in ('add', 'update', 'remove'))

    @property
    def surface_only(self):
        return self.read_only or (not self.changed and not self.options and not self.source)

    @property
    def can_apply(self):
        return not self.read_only and not self.status and not self.guarded and (self.changed or self.source is not None)

    def adjust(self, name, value, context):
        if self.external or name not in self.original or not isfinite(value) or value <= 0:
            raise ValueError("Invalid setting")
        if name == 'ratio' and value > 1:
            raise ValueError("Ratio must be no greater than 100 percent")
        if name == 'segments':
            if not 1 <= value <= 64 or int(value) != value:
                raise ValueError("Segments out of range")
            value = int(value)
        old = self.options.copy()
        self.options[name] = value
        try:
            self.compute(context)
        except Exception:
            self.options = old
            raise

    def compute(self, context):
        if self.obj:
            self._mesh(context)
            return
        changed = {k:v for k,v in self.options.items() if v != self.original[k]}
        if 'station' in self.design:
            args = {'dimensions': {'station.'+k: v for k,v in changed.items()}}
        elif 'length' in changed:
            args = {'length': changed['length']}
        else:
            args = {}
        if self.group:
            state = parts.read(self.group)
            if parts.digest(state) != parts.digest(self.state):
                raise ValueError("Stale revision. Preview the change again")
            plan, geo, _, report = model._proposal(self.group, state, {"type":"resize","options":args})
            if hasattr(self, "plan") and plan['modified'] != self.plan['modified']:
                raise ValueError("The preview or scene has changed")
        else:
            geo, _, report = model.evaluate(self.design, **args)
            model._valid(report)
            plan = {'changes': parts.plan(geo, self.state), 'blocked': [], 'modified': []}
        self._accept(plan, geo, report)
        self.request = args

    def _mesh(self, context):
        _mesh_allowed(self.obj)
        if _mesh_stamp(self.obj) != self.stamp:
            raise ValueError("The mesh has changed")
        if self.method == 'reduce':
            src = mesh_object._snapshot(self.obj, context, group=True, corner_normals=True, collapse=True)
            mesh_object._no_creases(src)
            data, smooth = mesh_object._reduction_data(src, self.options.copy())
        else:
            src, data, smooth = mesh_object._bevel_data(self.obj, context, **self.options)
        check_count(sum(len(f) - 2 for f in data["faces"]))
        candidate = Shape.edited(src,data,smooth,self.before,self.label, retain_mesh=self.in_editor)
        previous = getattr(self, "after", None)
        self.after = candidate
        if previous:
            previous.release()
        self.report = data["report"]
        self.plan = {'changes': {'add': [], 'update':[self.label], 'remove':[], 'keep':[]},
                     'modified':[], 'blocked':[]}
        self.added = Counter()

    def commit(self, context):
        if self.scene_id != context.scene.session_uid or not self.can_apply:
            raise ValueError("The saved preview is unavailable")
        if self.group:
            return model.apply(self.group, self.plan, context=context)
        if self.source:
            return model.create(self.design, context=context, label=self.label, **self.request)
        _mesh_allowed(self.obj)
        if _mesh_stamp(self.obj) != self.stamp:
            raise ValueError("The mesh has changed")
        method = model.reduce_object if self.method == 'reduce' else model.bevel_object
        return method(self.obj, context=context, beside=True, **self.options)
