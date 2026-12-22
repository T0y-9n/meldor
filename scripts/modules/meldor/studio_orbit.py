# SPDX-License-Identifier: GPL-3.0-or-later
"""A shared camera for two independent, depth-tested previews."""

import math

import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_texture_2d
from mathutils import Matrix, Vector


def _shader():
    interface = gpu.types.GPUStageInterfaceInfo("meldor_studio_view")
    interface.smooth('VEC3', "viewNormal")
    interface.smooth('VEC4', "viewTangent")
    interface.smooth('VEC3', "viewPoint")
    interface.smooth('VEC2', "cornerUV")
    interface.flat('VEC4', "materialTint")
    interface.flat('VEC3', "surfaceData")
    interface.flat('FLOAT', "partState")
    interface.flat('VEC3', "glowColor")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "viewProjection")
    info.push_constant('VEC4', "viewRotation")
    info.push_constant('VEC4', "lighting")
    info.push_constant('VEC4', "maps")
    info.push_constant('VEC4', "detailMaps")
    for i, name in enumerate(_MAPS):
        info.sampler(i, 'FLOAT_2D', name)
    info.vertex_in(0, 'VEC3', "pointPosition")
    info.vertex_in(1, 'VEC3', "pointNormal")
    info.vertex_in(2, 'VEC4', "tint")
    info.vertex_in(3, 'FLOAT', "stateIndex")
    info.vertex_in(4, 'VEC2', "pointUV")
    info.vertex_in(5, 'VEC4', "pointTangent")
    info.vertex_in(6, 'VEC3', "pointSurface")
    info.vertex_in(7, 'VEC3', "pointGlow")
    info.vertex_out(interface)
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source("""
    vec3 cameraVector(vec3 v)
    {
      vec3 t = 2.0*cross(viewRotation.xyz,v);
      return v+viewRotation.w*t+cross(viewRotation.xyz,t);
    }
    void main()
    {
      gl_Position = viewProjection * vec4(pointPosition, 1.0);
      viewPoint = cameraVector(pointPosition);
      viewNormal = normalize(cameraVector(pointNormal));
      viewTangent = vec4(cameraVector(pointTangent.xyz),pointTangent.w);
      cornerUV = pointUV;
      materialTint = tint;
      surfaceData = pointSurface;
      partState = stateIndex;
      glowColor = pointGlow;
    }
    """)
    info.fragment_source("""
    vec3 sampleMap(sampler2D tex, float code)
    {
      int setting = int(code);
      int address = setting & 3;
      vec2 uv = cornerUV;
      vec2 dx = dFdx(uv), dy = dFdy(uv);
      if (address == 0) uv = fract(uv);
      if (address == 1) uv = clamp(uv,0.0,1.0);
      if (address == 2 && (min(uv.x,uv.y)<0.0 || max(uv.x,uv.y)>1.0)) return vec3(0);
      if (address == 3) uv = 1.0-abs(mod(uv,2.0)-1.0);
      if ((setting & 4) != 0) {
        ivec2 size = textureSize(tex,0);
        return texelFetch(tex,clamp(ivec2(uv*vec2(size)),ivec2(0),size-1),0).rgb;
      }
      return textureGrad(tex,uv,dx,dy).rgb;
    }
    float scalarMap(sampler2D tex, float code)
    {
      vec3 s = sampleMap(tex,code);
      int channel = int(code) >> 3;
      if (channel >= 3) return dot(s,vec3(0.2126,0.7152,0.0722));
      return s[channel];
    }
    void main()
    {
      int mode = int(lighting.w) & 7;
      float focus = floor(lighting.w / 8.0);
      bool solo = focus > 9.0;
      if (solo) focus -= 10.0;
      bool highlight = (focus > 0.5 && abs(partState-focus) < 0.1);
      if (solo && !highlight) discard;
      bool shaded = mode == 1 || mode == 2;
      vec3 n = normalize(viewNormal);
      vec3 base = shaded ? materialTint.rgb : vec3(0.49,0.56,0.61);
      float metal = shaded ? surfaceData.x : 0.06;
      float rough = shaded ? surfaceData.y : 0.55;
      if (mode == 4) n = normalize(cross(dFdx(viewPoint), dFdy(viewPoint)));
      if (mode == 3) {
        // Use the real corner coordinates, including repeats and offsets.
        vec2 uv = cornerUV*12.0;
        vec2 a = floor(uv);
        vec2 edge = (0.5-abs(fract(uv)-0.5))/max(fwidth(uv),vec2(0.0001));
        float stripe = smoothstep(0.08,1.1,min(edge.x,edge.y));
        float check = mod(a.x+a.y,2.0);
        float farGrid = smoothstep(0.3,1.1,max(fwidth(uv.x),fwidth(uv.y)));
        base = mix(vec3(0.055,0.105,0.16),vec3(0.55,0.85,0.78),mix(check,0.5,farGrid));
        base *= mix(0.42+0.58*stripe,1.0,farGrid);
        if (surfaceData.z < 0.5) base = vec3(0.78,0.23,0.03);
      }
      if (shaded && maps.x>=0.0) base = sampleMap(baseMap,maps.x);
      if (shaded && maps.z>=0.0) rough = clamp(scalarMap(roughMap,maps.z)*detailMaps.z,0.0,1.0);
      if (shaded && maps.w>=0.0) metal = clamp(scalarMap(metalMap,maps.w)*detailMaps.w,0.0,1.0);
      if (shaded && maps.y>=0.0 && abs(viewTangent.w)>0.5) {
        vec3 t = normalize(viewTangent.xyz-n*dot(viewTangent.xyz,n));
        vec3 b = cross(n,t)*sign(viewTangent.w);
        vec3 detail = sampleMap(normalMap,maps.y)*2.0-1.0;
        detail.xy *= detailMaps.x;
        detail.z = mix(1.0,detail.z,clamp(detailMaps.x,0.0,1.0));
        n = normalize(mat3(t,b,n)*detail);
      }
      if (n.z < 0.0) n = -n;
      vec3 key = normalize(lighting.xyz);
      vec3 back = normalize(vec3(0.84, 0.37, -0.32));
      float diffuse = max(dot(n,key),0.0);
      float rim = pow(1.0-clamp(n.z,0.0,1.0),3.0);
      float spec = pow(max(dot(n,normalize(key+vec3(0,0,1))),0.0),
                       3.0+115.0*(1.0-rough)*(1.0-rough));
      float fill = max(dot(n,back),0.0);
      base = clamp(base,0.0,1.0);
      float contrast = mode==2 ? 0.40 : 1.0;
      vec3 c = base*(contrast*vec3(0.105,0.154,0.206)+vec3(0.96,0.93,0.88)*diffuse
              + contrast*vec3(0.42,0.67,0.88)*fill);
      c *= 1.0-0.32*metal;
      c += mix(vec3(0.28,0.32,0.37),base,metal)*spec*(1.0-0.5*rough);
      c += rim*vec3(0.075,0.110,0.135);
      if (shaded && materialTint.a > 0.0 && detailMaps.y > -1.5) {
        vec3 glow = detailMaps.y >= 0.0 ? sampleMap(glowMap,detailMaps.y) : glowColor;
        c += max(vec3(0.0),glow)*materialTint.a;
      }
      c = pow(clamp(c/(1.0+0.22*c),0.0,1.0),vec3(0.4545));
      if (focus > 0.5) {
        vec3 ink = focus < 1.5 ? vec3(0.40,0.76,1.0) :
                  (focus < 2.5 ? vec3(0.22,1.0,0.78) :
                  (focus < 3.5 ? vec3(1.0,0.47,0.21) : vec3(1.0,0.65,0.26)));
        c = highlight ? ink*(0.65+0.35*diffuse) :
            mix(vec3(0.075,0.105,0.135), vec3(0.38,0.43,0.49), dot(c,vec3(0.22,0.66,0.12)));
      }
      fragColor = vec4(c, 1.0);
    }
    """)
    return gpu.shader.create_from_info(info)


_MAPS = ("baseMap","normalMap","roughMap","metalMap","glowMap")
_SHADES = {'wire':0, 'solid':0, 'material':1, 'light':2, 'uv':3, 'flat':4}


def _code(use):
    if use is None:
        return -1.0
    address = {'repeat':0, 'extend':1, 'clip':2, 'mirror':3}[use.extension]
    return float(address + 4*(use.interpolation=='closest') + 8*(3 if use.grayscale else use.channel))


def _wire_shader():
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "viewProjection")
    info.vertex_in(0, 'VEC3', "pointPosition")
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source("""
    void main()
    {
      gl_Position = viewProjection * vec4(pointPosition, 1.0);
      gl_Position.z -= 0.00032*gl_Position.w;
    }
    """)
    info.fragment_source("""
    void main()
    {
      fragColor = vec4(0.04, 0.075, 0.105, 0.77);
    }
    """)
    return gpu.shader.create_from_info(info)


class Orbit:
    def __init__(self, review):
        self.program = self.edges = self.surface = self.blank = None
        self.editor_surfaces = []
        self.editor_key = None
        self.pending_redraw = False
        self.textures = {}
        self.disabled = set()
        self.reset()
        self.change(review)

    def reset(self):
        self.viewport = None
        self.key = None
        self.yaw, self.pitch = 0.48, 0.28
        self.zoom, self.pan_x, self.pan_y = 1.0, 0.0, 0.0

    def change(self, review):
        self.cache = {}
        self.textures.clear()
        self.review = review
        self.key = None
        a, b = review.before, review.after
        low, high = np.minimum(a.low, b.low), np.maximum(a.high, b.high)
        self.mid = (low + high) * 0.5
        self.span = max(1e-9, float(np.max(high - low)))
        # A shared bounding sphere keeps even the corners of a rotated cube in view.
        self.diameter = 1e-9
        for shape in (a, b):
            delta = shape.xyz - self.mid.astype(np.float32)
            radius = float(np.sqrt(np.max(np.einsum("ij,ij->i", delta, delta))))
            self.diameter = max(self.diameter, radius * 2)

    def aim(self, focus):
        """Face the cluster from outside, without changing its real position."""
        r = self.review
        key = {1:'update',2:'add',3:'remove'}.get(focus)
        names = r.guarded if focus==4 else r.plan["changes"][key]
        shape = r.before if focus in (3,4) else r.after
        centers = [shape.xyz[shape.ranges[n]].mean(axis=0) for n in names if n in shape.ranges]
        if not centers:
            return
        dx, dy, dz = (np.mean(centers, axis=0) - self.mid)
        length = math.hypot(dx,dy)
        if length > self.span * 0.04:
            self.yaw = math.atan2(dx,-dy)
            self.pitch = max(-0.74,min(0.74,math.atan2(dz,length)))
        self.pan_x = self.pan_y = 0.0
        self.zoom = 1.0

    def discard_editor(self):
        for surface in self.editor_surfaces:
            try:
                surface.free()
            except (ReferenceError, RuntimeError):
                pass
        self.editor_surfaces.clear()
        self.editor_key = None
        self.pending_redraw = False

    @staticmethod
    def _editor_settings(context):
        region, rv = context.region, context.region_data
        space = context.space_data
        shading, overlay = space.shading, space.overlay
        view = context.scene.view_settings
        # Some lighting enums do not have a value in wireframe mode.
        studio = shading.studio_light if shading.type in {'SOLID', 'MATERIAL'} else None
        return (region.width, region.height, rv.view_matrix.copy(), rv.window_matrix.copy(),
                context.scene.frame_current, context.scene.render.engine, shading.type, studio,
                shading.light, shading.color_type, shading.studiolight_rotate_z,
                shading.studiolight_intensity, shading.studiolight_background_alpha,
                shading.show_xray, shading.show_cavity, shading.show_shadows,
                shading.use_scene_world, shading.use_scene_lights,
                shading.use_scene_lights_render, shading.use_scene_world_render,
                overlay.show_overlays, overlay.show_wireframes, overlay.show_floor,
                overlay.show_axis_x, overlay.show_axis_y, overlay.show_axis_z,
                view.exposure, view.gamma, view.view_transform, view.look)

    def prepare_editor(self, context):
        """Render both halves through the same native color and depth pipeline.

        Blender disallows nested scene drawing. Prepare textures after the viewport
        pass, then present them under the native navigation gizmos on the next draw.
        The split is deliberately not part of the scene cache key.
        """
        key = self._editor_settings(context)
        w, h, view, projection = key[:4]
        if min(w,h) < 2 or self.editor_key == key:
            return
        if self.editor_surfaces and (self.editor_surfaces[0].width,self.editor_surfaces[0].height)!=(w,h):
            self.discard_editor()
        vp, sc = gpu.state.viewport_get(), gpu.state.scissor_get()
        depth, mask, blend = gpu.state.depth_test_get(),gpu.state.depth_mask_get(),gpu.state.blend_get()
        try:
            while len(self.editor_surfaces) < 2:
                self.editor_surfaces.append(gpu.types.GPUOffScreen(w,h))
            for i, surface in enumerate(self.editor_surfaces):
                preview = (self.review.obj,self.review.after.preview_mesh) if i else None
                surface.draw_view3d(context.scene,context.view_layer,context.space_data,context.region,
                                    view,projection,do_color_management=True,meldor_preview=preview)
            self.editor_key = key
            self.pending_redraw = True
        finally:
            gpu.state.viewport_set(*vp)
            gpu.state.scissor_set(*sc)
            gpu.state.depth_mask_set(mask)
            gpu.state.depth_test_set(depth)
            gpu.state.blend_set(blend)

    def present_editor(self, context, split):
        if self.editor_key is None or self.editor_key != self._editor_settings(context):
            return
        w,h = self.editor_key[:2]
        cut = round(w*split)
        sc = gpu.state.scissor_get()
        depth, mask, blend = gpu.state.depth_test_get(),gpu.state.depth_mask_get(),gpu.state.blend_get()
        try:
            gpu.state.depth_mask_set(False)
            gpu.state.depth_test_set('NONE')
            gpu.state.blend_set('NONE')
            gpu.state.scissor_test_set(True)
            with gpu.matrix.push_pop(),gpu.matrix.push_pop_projection():
                gpu.matrix.load_matrix(Matrix.Identity(4))
                gpu.matrix.load_projection_matrix(Matrix.Identity(4))
                for surface,(start,end) in zip(self.editor_surfaces,((0,cut),(cut,w))):
                    gpu.state.scissor_set(start,0,end-start,h)
                    draw_texture_2d(surface.texture_color,(-1,-1),2,2)
            self.pending_redraw = False
        finally:
            gpu.state.scissor_test_set(False)
            gpu.state.scissor_set(*sc)
            gpu.state.depth_mask_set(mask)
            gpu.state.depth_test_set(depth)
            gpu.state.blend_set(blend)

    def close(self):
        self.discard_editor()
        self.cache.clear()
        self.program = self.edges = self.blank = None
        self.textures.clear()
        if self.surface is not None:
            try:
                self.surface.free()
            except (ReferenceError, RuntimeError):
                pass
            self.surface = None

    def _batch(self, side):
        if side not in self.cache:
            shape = getattr(self.review, side)
            state = shape.groups(self.review.plan)
            if self.review.guarded:
                for name in self.review.guarded:
                    if name in shape.ranges:
                        state[shape.ranges[name]] = 4
            tangent = shape.tangent if shape.tangent is not None else np.zeros_like(shape.pigment)
            attributes = {"pointPosition":shape.xyz,"pointNormal":shape.normal,
                          "tint":shape.pigment,"stateIndex":state,"pointUV":shape.uv,
                          "pointGlow":shape.glow,"pointSurface":shape.properties,"pointTangent":tangent}
            groups = []
            for binding, locations in shape.bindings.items():
                values = attributes
                if len(shape.bindings)>1:
                    idx = np.concatenate([np.arange(x.start,x.stop) if isinstance(x,slice) else x
                                          for x in locations])
                    values = {key:data[idx] for key,data in attributes.items()}
                groups.append((binding,batch_for_shader(self.program,"TRIS",values)))
            self.cache[side] = groups
        return self.cache[side]

    def _render_groups(self, side, shade, angle, disabled, focus):
        program = self.program
        light = (math.cos(angle), math.sin(angle), 0.36) if shade=='light' else (-0.54,0.72,0.72)
        # Reserve the low three bits for the shading mode within the 128-byte constant budget.
        program.uniform_float("lighting",(*light,float(_SHADES[shade]+8*focus)))
        if self.blank is None:
            self.blank = gpu.types.GPUTexture((1,1),format="RGBA8")
        for (group, factors), batch in self._batch(side):
            uses = group if group and shade in ('material','light') else (None,)*len(_MAPS)
            emission = -2.0 if uses[4] and 4 in disabled else _code(uses[4])
            if disabled:
                uses = tuple(None if i in disabled else u for i,u in enumerate(uses))
            program.uniform_float("maps",tuple(_code(use) for use in uses[:4]))
            program.uniform_float("detailMaps",(uses[1].strength if uses[1] else 0.0,emission,*factors))
            for name,use in zip(_MAPS,uses):
                texture = self.blank
                if use:
                    if use.image not in self.textures:
                        self.textures[use.image] = gpu.texture.from_image(use.image)
                    texture = self.textures[use.image]
                program.uniform_sampler(name,texture)
            batch.draw(program)

    def _view(self, w, h, mode):
        ca, sa = math.cos(self.yaw), math.sin(self.yaw)
        ce, se = math.cos(self.pitch), math.sin(self.pitch)
        gap = 2 if mode == 'pair' else 1
        if self.viewport:
            # Preserve the center ray, projection and roll of the editor that opened
            # the shading popover. Fit the shorter edge when the window is resized.
            source, projection, width, height, pivot = self.viewport
            view = (source @ Matrix.Translation(pivot) @ Matrix.Rotation(self.pitch,4,'X')
                    @ Matrix.Rotation(self.yaw,4,'Z') @ Matrix.Translation(-pivot))
            fit = self.zoom*min(w/(gap*width),h/height)
            projection = Matrix.Diagonal((fit*width/w,fit*height/h,1.0,1.0)) @ projection
            # Tighten the depth interval for overlays on distant, large models.
            if projection[3][2] < -0.99:
                depth = -(view @ Vector(self.mid)).z
                near = max(self.diameter*0.0001,depth-self.diameter*0.51)
                far = max(near*2,depth+self.diameter*0.51)
                projection[2][2] = -(far+near)/(far-near)
                projection[2][3] = -2.0*near*far/(far-near)
        else:
            view = Matrix(((ca, sa, 0.0, 0.0),
                           (-sa*se, ca*se, ce, 0.0),
                           (sa*ce, -ca*ce, se, 0.0),
                           (0.0, 0.0, 0.0, 1.0))) @ Matrix.Translation(-self.mid)
            radius = min(1.78*w/gap, 1.60*h) * self.zoom / self.diameter
            projection = Matrix.Diagonal((radius/w, radius/h, -0.81/self.span, 1.0))
        pan = Matrix.Translation((2.0*self.pan_x/gap, 2.0*self.pan_y, 0.0))
        q = view.to_quaternion()
        return pan @ projection @ view, (q.x,q.y,q.z,q.w)

    def from_editor(self,region,rv3d):
        """Track the actual editor projection, including orthographic and rolled views."""
        current = (rv3d.view_matrix.copy(),rv3d.window_matrix.copy(),
                   max(1,region.width),max(1,region.height),rv3d.view_location.copy())
        if current == self.viewport:
            return
        self.viewport = current
        self.yaw = self.pitch = self.pan_x = self.pan_y = 0.0
        self.zoom = 1.0
        self.key = None

    def draw(self, box, mode, split, focus, shade, angle, inspect=None, structure='wire', finish='material'):
        x, y, w, h = box
        if min(w,h) < 2:
            return
        if self.program is None:
            self.program = _shader()
        # Supersample fine seams; stay inside a fixed offscreen budget on high-DPI displays.
        factor = min(2.0, math.sqrt(5_500_000/(w*h)), 4096/max(w,h))
        width, height = max(2,round(w*factor)), max(2,round(h*factor))
        if self.surface and (width, height) != (self.surface.width, self.surface.height):
            self.surface.free()
            self.surface = None
        if self.surface is None:
            self.surface = gpu.types.GPUOffScreen(width, height)
            self.key = None
        disabled = frozenset(self.disabled) if inspect else ()
        key = (self.yaw, self.pitch, self.zoom, self.pan_x, self.pan_y, mode, split, focus, shade,
               angle, inspect, structure, finish, disabled)
        if self.key != key:
            viewport = gpu.state.viewport_get()
            scissors = gpu.state.scissor_get()
            depth = gpu.state.depth_test_get()
            mask = gpu.state.depth_mask_get()
            blend = gpu.state.blend_get()
            try:
                with self.surface.bind():
                    fb = gpu.state.active_framebuffer_get()
                    gpu.state.viewport_set(0, 0, width, height)
                    gpu.state.scissor_set(0, 0, width, height)
                    gpu.state.depth_mask_set(True)
                    gpu.state.depth_test_set('LESS_EQUAL')
                    gpu.state.blend_set('NONE')
                    fb.clear(color=(0.0,0.0,0.0,0.0), depth=1.0)
                    matrix, rotation = self._view(width, height, mode)
                    def render(side, left, right, bias=0.0):
                        local = Matrix.Translation((bias,0,0)) @ matrix if bias else matrix
                        gpu.state.scissor_set(left, 0, right-left, height)
                        self.program.uniform_float("viewProjection", local)
                        self.program.uniform_float("viewRotation", rotation)
                        style = shade
                        if inspect:
                            style = structure if side == "before" else finish
                            side = inspect
                        self._render_groups(side, style, angle, disabled, focus)
                        shape = getattr(self.review, side)
                        if style == 'wire':
                            if self.edges is None:
                                self.edges = _wire_shader()
                            name = side + "_edges"
                            if name not in self.cache:
                                self.cache[name] = batch_for_shader(self.edges, 'LINES',
                                                                    {"pointPosition": shape.edges})
                            gpu.state.blend_set("ALPHA")
                            self.edges.uniform_float("viewProjection", local)
                            self.cache[name].draw(self.edges)
                            gpu.state.blend_set("NONE")
                    if mode in ('split', 'pair'):
                        cut = round(width*(split if mode=='split' else 0.5))
                        offset = 0.5 if mode == 'pair' else 0.0
                        gpu.state.scissor_test_set(True)
                        try:
                            render("before", 0, cut, -offset)
                            if not inspect or finish != "editor":
                                render("after", cut, width, offset)
                        finally:
                            gpu.state.scissor_test_set(False)
                    else:
                        render(mode, 0, width)
            finally:
                gpu.state.viewport_set(*viewport)
                gpu.state.scissor_set(*scissors)
                gpu.state.depth_test_set(depth)
                gpu.state.depth_mask_set(mask)
                gpu.state.blend_set(blend)
            self.key = key
        draw_texture_2d(self.surface.texture_color, (x, y), w, h)
