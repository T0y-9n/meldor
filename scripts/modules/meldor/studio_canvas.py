# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw a review in one 3D region. All positions here use top-left layout units."""

from math import cos, pi, sin
import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import parts

INK = (0.93, 0.95, 0.97, 1)
MUTED = (0.63, 0.69, 0.74, 1)
AQUA = (0.41, 0.93, 0.82, 1)
AMBER = (1.0, 0.68, 0.39, 1)
BLUE = (0.49, 0.77, 1.0, 1)
DIM = (0.45, 0.51, 0.56, 1)
PANEL = (0.101, 0.122, 0.145, 1)
TOP = (0.077, 0.092, 0.112, 1)
HAIR = (0.202, 0.241, 0.275, 1)
FIELD = (0.146, 0.177, 0.207, 1)
HOVER = (0.206, 0.246, 0.284, 1)
ACTIVE = (0.107, 0.263, 0.267, 1)
DARK = (0.04, 0.10, 0.12, 1)
MODES = ("before", "split", "pair", "after")
SCALES = ("radius", "height", "ratio")


def tr(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def shade_label(key):
    return {"wire":tr("Wire","ワイヤー"),"solid":tr("Solid","立体"),
            "material":tr("Material","材質"),"light":tr("Lighting","照明"),
            "uv":tr("UV grid","UV格子"),"flat":tr("Flat","面別")}[key]


def _comparison_labels(review):
    if review and review.obj is not None and review.method == 'reduce':
        return tr("Before", "減面前"), tr("After", "減面後")
    return tr("Original", "変更前"), tr("Proposal", "変更案")


def _option_name(name):
    return {"ratio": tr("Keep", "残す割合"), "radius": tr("Radius", "半径"), "height": tr("Height", "高さ"),
            "length": tr("Length", "全長"), "width": tr("Width", "面取り幅"),
            "segments": tr("Segments", "分割数")}[name]


def input_value(name, value):
    return format(value * (100 if name in SCALES else 1), ".8g")


def _display(name, value):
    unit = " %" if name in SCALES else (" m" if name == "length" else "")
    return input_value(name, value) + unit


def _num(value):
    if 0 < abs(value) < 0.01:
        return format(value, ".3g")
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _title(r):
    if r.read_only and not r.label:
        count = len(r.before.pieces)
        return tr(f"{count:,} selected meshes", f"選択中のメッシュ　{count:,} 個")
    if r.obj is not None or r.read_only:
        return r.label
    if r.label in {"station", "Station", "command"}:
        return tr("Space station", "宇宙ステーション")
    if r.label in {"hull", "Hull"}:
        return tr("Hull", "船体")
    return r.label


def _tinted(color, alpha):
    return (*color[:3], alpha)


class Layout:
    def __init__(self, view, region, scale):
        self.w, self.h = region.width / scale, region.height / scale
        self.scale, self.view = scale, view
        self.points, self.colors, self.labels = [], [], []
        self.hits = {}
        self.shader = gpu.shader.from_builtin("SMOOTH_COLOR")
        self.rail = min(316, max(268, self.w * 0.265))
        self.width = self.w - self.rail
        self.head = 54
        self.foot = 40
        self.tight = self.h < 785
        self.pad = 18 if self.rail < 287 else 22
        self.left = self.width + self.pad
        self.right = self.w - self.pad

    def point(self, x, y):
        return (round(x * self.scale), round((self.h - y) * self.scale))

    def box(self, x, y, w, h):
        p, q = self.point(x, y+h)
        r, s = self.point(x+w, y)
        return p, q, r-p, s-q

    def hot(self, key, x, y, w, h):
        self.hits[key] = self.box(x, y, w, h)
        return key == self.view.hover or (key == self.view.tab and self.view.keyboard)

    def rect(self, x, y, w, h, color, bottom=None):
        if w <= 0 or h <= 0:
            return
        a, b, c, d = (self.point(x,y), self.point(x+w,y),
                      self.point(x+w,y+h), self.point(x,y+h))
        self.points.extend((a,b,c,a,c,d))
        self.colors.extend((color, color, bottom or color, color, bottom or color, bottom or color))

    def path(self, points, color, center=None, outer=None):
        if center is None:
            center = points[0]
        origin = self.point(*center)
        for a, b in zip(points, points[1:]):
            self.points.extend((origin, self.point(*a), self.point(*b)))
            self.colors.extend((color, outer or color, outer or color))

    def chip(self, x, y, w, h, color, r=5):
        r = min(r, w/2, h/2)
        p = []
        for i, (a, b) in enumerate(((x+w-r,y+h-r), (x+r,y+h-r), (x+r,y+r), (x+w-r,y+r))):
            for j in range(6):
                t = (i + j/5) * pi/2
                p.append((a+r*cos(t), b+r*sin(t)))
        self.path(p+p[:1], color, (x+w/2, y+h/2))

    def arrow(self, x, y, color, direction=1):
        self.path([(x-direction*3,y-5),(x+direction*2,y),(x-direction*3,y+5),
                   (x-direction,y+5),(x+direction*4,y),(x-direction,y-5),
                   (x-direction*3,y-5)], color, (x+direction*2, y))

    def label(self, x, y, text, size=13, color=INK, align='L', limit=None):
        font = 0
        px = round(size * self.scale)
        blf.size(font, px)
        content = str(text)
        w = blf.dimensions(font, content)[0]
        if limit is not None and w > limit * self.scale:
            hi, lo = len(content), 0
            while hi-lo > 1:
                mid = (hi+lo)//2
                if blf.dimensions(font, content[:mid]+"…")[0] <= limit*self.scale:
                    lo = mid
                else:
                    hi = mid
            content = content[:lo]+"…"
            w = blf.dimensions(font, content)[0]
        x, y = self.point(x,y)
        x -= w * {'L': 0, 'C': 0.5, 'R': 1}[align]
        self.labels.append((px, round(x), round(y - px*0.35), content, color))

    def flush(self):
        if self.points:
            batch_for_shader(self.shader, "TRIS", {"pos":self.points, "color":self.colors}).draw(self.shader)
            self.points.clear()
            self.colors.clear()
        for px, x, y, value, color in self.labels:
            blf.size(0, px)
            blf.color(0, *color)
            blf.position(0, x, y, 0)
            blf.draw(0, value)
        self.labels.clear()

    def button(self, key, x, y, w, h, text, *, active=False, color=AQUA, size=13, flat=False):
        hover = self.hot(key,x,y,w,h)
        if hover or active or not flat:
            self.chip(x,y,w,h,HOVER if hover else ACTIVE if active else FIELD)
        self.label(x+w/2, y+h/2, text, size, color if active else INK if hover or not flat else MUTED,
                   'C',w-8)

    def rule(self, y):
        self.rect(self.left,y,self.right-self.left,1/self.scale,HAIR)

    def disc(self, x, y, r, color, core=None, stretch=1):
        p = [(x+r*stretch*cos(i*pi/18),y+r*sin(i*pi/18)) for i in range(37)]
        self.path(p,core or color,(x,y),color)

    def editor(self):
        """Draw only inside the originating WINDOW region. Keep its native header and tools."""
        s, r = self.view, self.view.review
        space = bpy.context.space_data
        kind = space.shading.type
        if kind != s.native_type:
            s.uv_grid = False
            s.structure = 'wire'
            s.native_type = kind
        s.finish = {'SOLID':'solid','WIREFRAME':'wire','MATERIAL':'material','RENDERED':'light'}[kind]
        s.shade = 'uv' if s.uv_grid else s.finish
        s.stage = self.box(0,0,self.w,self.h)
        s.orbit.from_editor(s.region,bpy.context.region_data)
        if r.in_editor and not s.uv_grid and kind == 'RENDERED' and bpy.context.scene.render.engine not in {
                'BLENDER_EEVEE', 'BLENDER_WORKBENCH'}:
            # External render engines may read the unmodified dependency graph.
            # Keep the original view live without presenting it as a comparison.
            s.orbit.pending_redraw = False
            s.orbit.editor_key = None
            width = min(465, self.w - 16)
            x = (self.w - width) / 2
            self.chip(x, self.h-54, width, 42, TOP, 8)
            if width > 118:
                self.label(x+11, self.h-33,
                           tr("Comparison paused. Switch to Material Preview.",
                              "比較を一時停止中。マテリアルプレビューに切り替えてください"),
                           12, AMBER, 'L', width-96)
            self.button("back", x+width-74, self.h-48, 68, 30, tr("End", "終了"))
            self.flush()
            s.hits = self.hits
            return
        if r.in_editor and not s.uv_grid:
            s.orbit.prepare_editor(bpy.context)
        else:
            s.orbit.draw(s.stage,'split',s.cut,0,s.shade,s.angle,s.inspect,s.structure,'editor')

        # Overlapping regions (the toolbar and N panel) are drawn over the canvas.
        left, right = 0, self.w
        for a in s.area.regions:
            if a.type not in {'TOOLS','UI'} or a.width < 2:
                continue
            if a.type == 'TOOLS':
                left = max(left,(a.x+a.width-s.region.x)/self.scale)
            else:
                right = min(right,(a.x-s.region.x)/self.scale)
        span = right-left
        if span < 228 or self.h < 132:
            self.button("back",max(0,left+6),self.h-34,98,28,tr("End (Esc)","終了  Esc"))
            self.flush()
            s.hits = self.hits
            return
        cut = self.w*s.cut
        bottom = self.h-56
        top = 13 if span > 720 and left+span*.3<=self.w*s.cut<=right-span*.3 else 68
        # Keep the handle reachable even when the sidebar is expanded.
        handle = min(right-20,max(left+20,cut))
        bright = self.hot('divider',handle-11,0,22,bottom)
        self.rect(cut-0.65,0,1.3,bottom+6,AQUA if bright else _tinted(INK,0.78))
        mid = bottom*0.53
        self.chip(handle-18,mid-13,36,26,AQUA if bright else INK,13)
        self.arrow(handle-7,mid,DARK,-1)
        self.arrow(handle+7,mid,DARK,1)
        captions = (shade_label(s.structure),shade_label(s.finish)) if s.inspect else _comparison_labels(r)
        tag_center = min(right-span*0.35,max(left+span*0.35,cut))
        for i,(caption, shape, color) in enumerate(zip(captions, (r.before,r.after),(INK,AQUA))):
            name = caption
            if span > 510:
                count = f"{shape.triangles:,}"
                if not s.inspect:
                    name += "    "+tr(count+" tris",count+" 三角形")
            blf.size(0,round(13*self.scale))
            size = min(span/2-14, blf.dimensions(0,name)[0]/self.scale+24)
            x = min(right-size-6,max(left+6,tag_center+(-size-10 if i==0 else 10)))
            self.chip(x,top,size,28,TOP,6)
            self.label(x+size/2,top+14,name,13,color,"C",size-12)

        actions = []
        if s.inspect and len(s.selection) == 1 and not s.selected.get(parts.ID):
            actions.append(("reduce",tr("Decimate","減面を比較"),105))
        if s.has_uv:
            actions.append(("shade:uv",tr("UV Grid","UV格子"),72))
        if not s.inspect and r.can_apply and not s.notice:
            actions.append(("commit",tr("Create Copy","複製を作成"),104))
        actions.append(("back",tr("End","終了"),60))
        size = sum(width+6 for _,_,width in actions)
        show_ratio = not s.inspect and 'ratio' in r.options
        width = min(span-16,size+(335 if show_ratio else 10))
        rows = 2 if show_ratio and width-size < 218 else 1
        if width < size:
            actions = [(k,t, (width-10)/len(actions)-6) for k,t,_ in actions]
            size = width-10
        x = left+(span-width)/2
        y = bottom-38*(rows-1)
        self.chip(x,y,width,44+38*(rows-1),_tinted(TOP,0.95),8)
        if show_ratio:
            avail = width-size if rows==1 else width
            val = r.options["ratio"] if s.drag_ratio is None else s.drag_ratio
            self.label(x+12,y+22,tr("Keep","残す割合") if avail>250 else tr("Keep","目標"),12,INK)
            start = x+(78 if avail>250 else 52)
            length = avail-(136 if avail>250 else 110)
            hover = self.hot("slider",start,y+6,length,32)
            self.chip(start+6,y+20,length-12,4,HAIR,2)
            self.chip(start+6,y+20,(length-12)*val,4,AQUA,2)
            self.disc(start+6+(length-12)*val,y+22,7 if hover else 6,INK if hover else AQUA)
            self.label(x+avail-11,y+22,f"{val:.0%}",13,AQUA,"R")
        start = x+width-size
        for key,title,box in actions:
            self.button(key,start,bottom+6,box,32,title,active=(key=="commit" or
                        (key=="shade:uv" and s.uv_grid)),size=12)
            start += box+6
        note = s.notice
        if not note and s.uv_grid and r.before.uv_faces < r.before.faces:
            note = tr("Some faces have no UVs","UVがない面を含みます")
        if not note and show_ratio:
            actual = r.after.triangles / max(1,r.before.triangles)
            if actual > r.options['ratio']+0.01:
                note = tr(f"Kept {actual:.1%} to preserve the mesh",f"形を保つため {actual:.1%} で停止")
        if note:
            blf.size(0,round(12*self.scale))
            size = min(span-16,blf.dimensions(0,note)[0]/self.scale+24)
            self.chip(x+(width-size)/2,y-33,size,26,_tinted(TOP,0.90))
            self.label(x+width/2,y-20,note,12,AMBER,'C',size-10)
        self.flush()
        s.hits = self.hits

    def shades(self):
        s = self.view
        if not s.review:
            self.label(self.left,27,"Meldor",16)
            return
        right = self.w-14
        x = self.width+8
        step = (right-x)/5
        for i,key in enumerate(("wire","solid","material","light","uv")):
            start = x+i*step
            enabled = key!='uv' or s.has_uv
            hover = enabled and self.hot("shade:"+key,start,10,step,34)
            active = key == s.shade
            if s.inspect:
                active = ((key==s.structure and s.mode!='after') or
                          (key==s.finish and s.mode!='before'))
            active = active and enabled
            bg = HOVER if hover else ACTIVE if active else FIELD
            if active or hover or i==4:
                self.chip(start,10,step,34,bg,5)
            color = AQUA if active else INK if enabled else DIM
            label = tr("UV","UV") if key=='uv' else tr("Light","照明") if key=='light' else shade_label(key)
            self.label(start+step/2,27,label,11,color,'C',step-3)

    def inspect_panel(self, y, review):
        s = self.view
        l, r = self.left, self.right
        w = r-l
        half = (w-6)/2
        if review.changed:
            self.label(l,y,tr("Inspect the same shape","同じ形状で比較"),13,MUTED)
            y += 28
            for i, (k,t) in enumerate((("before",tr("Original","変更前")),("after",tr("Proposal","変更案")))):
                self.button("inspect:"+k,l+(half+6)*i,y-15,half,30,t,active=s.inspect==k)
            y += 30
        shape = getattr(review,s.inspect)
        self.rule(y)
        y += 21
        self.label(l,y,tr("Mesh","形状"),12,MUTED)
        for name,value in [(tr("Faces","面数"),shape.faces),
                           (tr("Triangles","三角形"),shape.triangles),
                           (tr("Faces with UVs","UVのある面"),shape.uv_faces)]:
            y += 23 if self.tight else 30
            self.label(l,y,name,13)
            self.label(r,y,f"{value:,}",14,INK,"R")
        y += 17 if self.tight else 26
        self.rule(y)
        y += 20
        self.label(l,y,tr("Image maps","画像マップ"),12,MUTED)
        maps = shape.map_counts
        self.label(r,y,tr("Unique images","使用枚数"),12,MUTED,"R")
        labels = (tr("Base color","基本色"),tr("Normal","法線"),tr("Roughness","粗さ"),
                  tr("Metallic","金属"),tr("Emission","発光"))
        step = 22 if self.tight else 29
        for index,(name,images) in enumerate(zip(labels,maps)):
            y += step
            enabled = images and index not in s.orbit.disabled
            bg = PANEL
            if images and self.hot(f"map:{index}",l-5,y-step/2,w+10,step):
                bg = HOVER
                self.chip(l-5,y-step/2+1,w+10,step-2,bg)
            if images:
                self.chip(l,y-5,20,10,ACTIVE if enabled else FIELD,5)
                self.disc(l+(15 if enabled else 5),y,4,AQUA if enabled else MUTED)
            self.label(l+29,y,name,13,INK if enabled else MUTED)
            self.label(r,y,str(len(images)) if images else tr("None","なし"),
                       13,AQUA if enabled else MUTED,'R')
        y += 27 if self.tight else 33
        if any(maps[i] for i in s.orbit.disabled):
            self.label(l,y,tr("Some image maps are off.","一部の画像マップを非表示にしています"),12,AMBER,'L',w)
        elif shape.partial:
            self.label(l,y,tr("Some maps are approximated.","一部の材質は簡易表示です"),12,AMBER,'L',w)
        elif not shape.has_images:
            self.label(l,y,tr("Material colors and mesh normals","材質色とメッシュの法線で表示"),12,MUTED,'L',w)
        else:
            self.label(l,y,tr("Material preview with image maps","画像を使った材質プレビュー"),12,MUTED,'L',w)
        y += 32
        if y < self.h-110:
            self.button("facets",l,y-15,w,30,tr("Show flat faces","面の境目を陰影で確認"),
                        active=s.structure=='flat' and s.mode!='after',size=13)
        self.rule(self.h-95)
        self.label(l,self.h-73,tr("No geometry is changed here.","ここでは形状は変わりません"),12,MUTED,'L',w)
        if review.surface_only:
            self.button("close_view",l,self.h-54,w,37,tr("Back to edit","編集に戻る"))
        else:
            self.button("compare",l,self.h-54,w,37,tr("Compare changes","形状の比較に戻る")
                        if review.changed or review.obj else tr("Adjust dimensions","寸法を変更する"))

    def lighting(self):
        s = self.view
        if not s.review or not s.use_light:
            return
        y = self.h-self.foot-34
        w = min(252,self.width*0.36)
        x = self.width/2-w/2
        self.chip(x-7,y-18,w+14,36,TOP,8)
        self.label(x+5,y,tr("Light","光の向き"),12,INK)
        left, right = x+74,x+w-8
        hot = self.hot("light",left-6,y-15,right-left+12,30)
        self.chip(left,y-2,right-left,4,HOVER)
        px = left+((s.angle%(2*pi))/(2*pi))*(right-left)
        self.disc(px,y,6,INK if hot else AMBER)

    def header(self):
        self.rect(0,0,self.w,self.head,TOP)
        self.rect(0,self.head-1,self.w,1,HAIR)
        if self.hot('back',10,9,124,36):
            self.chip(10,9,124,36,HOVER)
        self.arrow(25,27,AQUA,-1)
        self.label(40,27,tr("Back to edit", "編集に戻る"),14)
        x = min(self.width/2, self.w/2-50)
        step = min(85, (self.width-267)/4)
        x -= step*2
        self.chip(x-2,9,step*4+4,36,(0.042,0.054,0.070,1))
        before, after = _comparison_labels(self.view.review)
        labels = [before, tr("Split", "分割"), tr("Pair", "並べる"), after]
        if self.view.inspect:
            labels[0] = shade_label(self.view.structure)
            labels[-1] = shade_label(self.view.finish)
        for i, (key, label) in enumerate(zip(MODES,labels)):
            self.button('mode:'+key,x+step*i,11,step,32,label,
                        active=self.view.mode==key,flat=True,size=12 if step<82 else 13)
        self.button('reset',self.width-120,10,108,34,tr("Reset view","視点を戻す"),flat=True)
        self.shades()
        self.rect(self.width,14,1,26,HAIR)

    def stage(self):
        s = self.view
        w, h = self.width, self.h-self.head-self.foot
        y = self.head
        self.rect(0,y,w,h,(0.102,0.129,0.163,1),(0.052,0.071,0.092,1))
        cx, cy = w*0.49, y+h*0.45
        points = [(cx+w*0.52*cos(i*pi/48), cy+h*0.53*sin(i*pi/48)) for i in range(97)]
        self.path(points,(0.18,0.244,0.279,1),(cx,cy), (0.12,0.16,0.19,0))
        step = 32
        for i in range(1, int(w / step)+1):
            for j in range(1, int(h / step)+1):
                self.rect(w/2+(i-round(w/step/2))*step, y+j*step, 1, 1, _tinted(MUTED,0.14))
        self.flush()
        self.view.stage = self.box(0,y,w,h)
        if not s.review:
            self.label(w/2, y+h/2-39, tr("Choose a model", "比較するモデルを選択"),21,INK,"C")
            self.label(w/2, y+h/2, s.notice,14,MUTED,"C", w-48)
            self.button("station",w/2-147,y+h/2+38,142,38,tr("Space station","宇宙ステーション"))
            self.button("hull",w/2+5,y+h/2+38,142,38,tr("Hull","船体"))
            return
        s.orbit.draw(s.stage,s.mode,s.cut,s.focus,s.shade,s.angle,s.inspect,s.structure,s.finish)
        cut = w*(0.5 if s.mode=='pair' else s.cut)
        self.hot('orbit',0,y,w,h)
        both = s.mode in ("pair","split")
        if both:
            if s.mode == 'split':
                bright = self.hot('divider',cut-13,y,26,h)
                self.rect(cut-1,y,2,h,AQUA if bright else _tinted(INK,0.80))
                self.chip(cut-19,y+h/2-14,38,28,AQUA if bright else INK,14)
                self.arrow(cut-7,y+h/2,DARK,-1)
                self.arrow(cut+7,y+h/2,DARK,1)
            else:
                self.rect(cut,y+18,1,h-36,_tinted(MUTED,0.23))
        for original in (True,False):
            if not both and (s.mode == 'before') != original:
                continue
            color = MUTED if original else AQUA
            shape = getattr(s.review, s.inspect) if s.inspect else (s.review.before if original else s.review.after)
            label = _comparison_labels(s.review)[0 if original else 1]
            if s.inspect:
                label = shade_label(s.structure if original else s.finish)
            elif s.review.obj is not None and s.review.method == 'reduce':
                count = f"{shape.triangles:,}"
                full = label + "   " + tr(count + " tris", count + " 三角形")
                blf.size(0, round(14*self.scale))
                if blf.dimensions(0, full)[0]/self.scale + 53 < w/2-70:
                    label = full
            x = 20 if original or not both else w-20
            align = 'L' if x==20 else 'R'
            blf.size(0,round(14*self.scale))
            span = blf.dimensions(0,label)[0]/self.scale+30
            self.chip(x-8 if align=='L' else x+8-span,y+11,span,30,_tinted(TOP,0.91),6)
            self.rect(x if align=='L' else x-3,y+18,3,17,color)
            self.label(x+(11 if align=='L' else -11),y+26,label,14,color,align)
            if s.mode == 'pair' and not s.focus and not s.use_light and not s.inspect:
                x = w*(0.25 if original else 0.75)
                units = " m" if not s.review.obj else ""
                self.label(x,y+h-34,_num(shape.extent[0])+units,17,color,"C")
                span = min(w*0.21, 0.41*min(w*0.5,h)*shape.extent[0]/s.orbit.diameter)
                for side in (-1,1):
                    if span > 59:
                        self.rect(x+side*span,y+h-39,1,10,_tinted(color,0.7))
                        self.rect(x-span if side<0 else x+53,y+h-34,span-53,1,_tinted(color,0.5))
        if s.focus:
            tag = _actions()[s.focus%10]
            self.chip(w/2-53,y+12,106,28,TOP)
            self.label(w/2,y+26,tag[0]+"  "+str(s.focus_count),13,tag[1],"C")
            self.button("solo",w/2-72,y+h-50,144,32,
                        tr("Show all parts","全体に重ねる") if s.focus>10 else
                        tr("Isolate","強調部品のみ"),active=s.focus>10,size=13)
        elif not s.inspect:
            self.button("inspect",w/2-70,y+12,140,30,tr("Inspect surface","仕上がりを比較"),size=13)
        elif s.review.changed:
            side = tr("Original","変更前") if s.inspect=="before" else tr("Proposal","変更案")
            self.button("compare",w/2-70,y+12,140,30,side+tr(" surface","の仕上がり"),active=True,size=13)
        self.lighting()

    def fields(self, y, review):
        s = self.view
        l, r = self.left, self.right
        if review.obj is not None:
            for i, (method, name) in enumerate((('bevel',tr('Bevel','面取り')),('reduce',tr('Decimate','減面')))):
                self.button(method,l+i*((r-l+6)/2),y-15,(r-l-6)/2,30,name,
                            active=method==review.method)
            y += 41 if self.tight else 46
        for key, value in review.options.items():
            if key == "ratio" and s.drag_ratio is not None:
                value = s.drag_ratio
            self.label(l,y,_option_name(key),13,INK)
            width = min(161, r-l-72)
            a = r-width
            self.chip(a,y-16,width,32,FIELD)
            for sign, dx, symbol in (("-",0,"−"),("+",width-31,"+")):
                self.button(sign+key,a+dx,y-16,31,32,symbol,flat=True,size=17)
            if self.hot("value:"+key,a+31,y-16,width-62,32) or s.edit == key:
                self.chip(a+31,y-16,width-62,32,ACTIVE)
            label = (s.buffer+"|") if s.edit == key else _display(key,value)
            color = AQUA if value != review.original[key] or s.edit == key else INK
            self.label(a+width/2,y,label,14,color,"C",width-68)
            y += 39 if self.tight else 46
            if key == "ratio":
                left, right = l+6, r-6
                pos = left + value*(right-left)
                hot = self.hot("slider",left-6,y-17,right-left+12,32)
                self.chip(left,y-3,right-left,6,FIELD)
                self.chip(left,y-3,pos-left,6,AQUA)
                self.chip(pos-7,y-7,14,14,INK if hot else AQUA,7)
                y += 26
                self.label(l,y,tr("Actual","残った割合"),13,MUTED)
                actual = 100 * review.after.triangles / review.before.triangles
                self.label(r,y,_num(actual)+" %",15,AQUA,"R")
                y += 33
        return y

    def table(self, y, review):
        l, r = self.left, self.right
        dx = (r-l)*0.326
        self.label(l,y,tr("Measure","実寸") if not review.obj else tr("Mesh","メッシュ"),12,MUTED)
        before, after = _comparison_labels(review)
        self.label(r-dx,y,before,12,MUTED,'R')
        self.label(r,y,after,12,MUTED,'R')
        y += 25 if self.tight else 31
        a, b = review.before, review.after
        rows = [(tr("Width","幅"),a.extent[0],b.extent[0]),
                (tr("Depth","奥行き"),a.extent[1],b.extent[1]),
                (tr("Height","高さ"),a.extent[2],b.extent[2])]
        if not review.obj:
            rows.append((tr("Parts","部品数"),len(a.ranges),len(b.ranges)))
        rows.append((tr("Triangles","三角形"),a.triangles,b.triangles))
        for i, (title, old, new) in enumerate(rows):
            suffix = ' m' if i < 3 and not review.obj else ''
            old, new = _num(old)+suffix, _num(new)+suffix
            self.label(l,y,title,12,INK,'L',r-l-dx*2-4)
            self.label(r-dx,y,old,12,MUTED,"R",dx-2)
            self.label(r,y,new,12,AQUA if old!=new else INK,"R",dx-2)
            y += 21 if self.tight else 26
        return y

    def changes(self, y, r):
        s = self.view
        l, end = self.left, self.right
        w = end-l
        if r.obj is not None:
            if r.method == 'reduce':
                stopped = r.report["stop"]
                if stopped == "blocked":
                    if r.report.get('skipped',{}).get('cost'):
                        note = tr("Stopped to preserve the surface","面の変形を抑えるため停止しました")
                    else:
                        note = tr("No more eligible edges","これ以上縮約できる辺がありません")
                elif stopped == "safety":
                    note = tr("Safety limit reached", "安全上の上限で停止しました")
                else:
                    note = tr("Triangles removed","減らした三角形")
                if stopped in ("blocked","safety"):
                    self.label(l,y,note,12,AMBER,"L",w)
                else:
                    self.label(l,y,note,13)
                    self.label(end,y,f"{r.before.triangles-r.after.triangles:,}",14,AQUA,"R")
                return y+24
            self.label(l,y,tr("Edges beveled","面取りした辺"),13)
            self.label(end,y,str(r.report['beveled']),14,AQUA,'R')
            y += 27
            if r.report.get("clamp",1.0) < 0.99999:
                self.label(l,y,tr("Width limited by geometry","形状に合わせて幅を制限"),12,AMBER)
                y += 23
            return y
        changes = r.plan['changes']
        row = 28 if self.tight else 35
        if not self.tight:
            self.label(l,y,tr("Locate parts","部品を強調表示"),12,MUTED)
            y += 27
        for k, key in ((2,"add"),(1,"update"),(3,"remove"),(4,"protected")):
            names = r.guarded if k==4 else changes[key]
            if not names and k==4:
                continue
            title, color = _actions()[k]
            active = s.focus % 10 == k
            if names:
                hover = self.hot("focus:"+str(k), l-7,y-row/2+1,w+14,row-2)
                if active or hover:
                    self.chip(l-7,y-row/2+1,w+14,row-2,HOVER if hover else FIELD)
            self.chip(l,y-4,8,8,color if names else DIM,4)
            self.label(l+17,y,title,13,color if active else INK if names else DIM)
            self.label(end-17,y,f"{len(names):,}",14,color if names else DIM,"R")
            if names:
                self.arrow(end-4,y,color if active else MUTED)
            y += row
        if r.added and y < self.h-107:
            items = [f"{label} {r.added[k]:,}" for k,label in
                     (('strip',tr("Lights","照明")), ('backplate',tr("Backplates","背板")),
                      ('other',tr("Other","その他"))) if r.added[k]]
            if r.added['strip'] or r.added['backplate']:
                self.label(l,y,"    ".join(items),12,AQUA,"L",w)
                y += 25
        return y

    def rail_content(self):
        s = self.view
        review = s.review
        l, end = self.left, self.right
        w = end-l
        self.rect(self.width,self.head,self.rail,self.h-self.head,PANEL)
        self.rect(self.width,self.head,1,self.h-self.head,HAIR)
        if not review:
            self.label(l,self.head+38,tr("Select a mesh or an assembly","メッシュか組み立てを選択"),14)
            self.label(l,self.head+71,tr("You can also try an example.","見本でも試せます。"),13,MUTED)
            return
        if s.inspect:
            title = tr("Surface inspection","仕上がりの確認")
        elif review.external:
            title = tr("Proposed change","提案された変更")
        elif review.obj:
            title = tr("Selection","選択中")
        elif review.source:
            title = tr("Example","見本")
        else:
            title = tr("Assembly","組み立て")
        y = self.head+24
        self.label(l,y,title,12,AQUA)
        if not review.external:
            self.button("choose",end-96,y-13,96,26,tr("Switch model","モデルを選ぶ"),
                        active=s.picker,flat=True,size=12)
        y += 29 if self.tight else 35
        self.label(l,y,_title(review),18,INK,"L",w)
        y += 38 if self.tight else 49
        if s.inspect:
            self.inspect_panel(y,review)
            return
        if review.external:
            dims = [(k,review.original[k],v) for k,v in review.proposed.items()
                    if k in review.original and review.original[k]!=v]
            for key,old,new in dims:
                self.label(l,y,_option_name(key),13)
                self.label(end,y,_display(key,old)+"  →  "+_display(key,new),13,AQUA,"R",w-72)
                y += 28
        y = self.fields(y,review)
        self.rule(y-9)
        y = self.table(y+13,review)
        self.rule(y+1)
        self.changes(y+(19 if self.tight else 26),review)
        if s.notice:
            notice, color = s.notice, AMBER
        elif review.guarded:
            notice, color = tr("Edited or linked parts protected","手編集・参照中の部品を保護"), AMBER
        elif s.edit:
            notice, color = tr("Enter to set   Esc to cancel","Enter で入力   Esc で取消"), MUTED
        elif review.source:
            notice, color = tr("Example only. Not in your scene.","見本はまだシーンにありません"), MUTED
        elif review.obj and not review.changed:
            notice, color = tr("Triangle count unchanged.","三角形数に変化がありません"), MUTED
        elif review.obj:
            notice, color = tr("Original kept. Copy placed beside it.","元を残し、隣に複製を置きます"), MUTED
        elif not review.changed:
            notice, color = tr("No changes","変更はありません"), MUTED
        else:
            notice, color = tr("Rechecked before applying","反映前にもう一度検査します"), MUTED
        h = self.h
        self.rect(self.width+1,h-99,self.rail-1,99,PANEL)
        self.rule(h-99)
        self.label(l,h-78,notice,12,color,"L",w)
        action = (tr("Add to scene","シーンに追加") if review.source else
                  tr("Create a copy","減面した複製を作成" if review.method=="reduce" else "面取りした複製を作成") if review.obj else
                  tr("Apply change","変更を反映"))
        allowed = review.can_apply and s.edit is None and not s.notice and s.drag_ratio is None
        hot = allowed and self.hot('commit',l,h-57,w,40)
        self.chip(l,h-57,w,40,(0.62,1.0,0.90,1) if hot else AQUA if allowed else FIELD,6)
        self.label((l+end)/2,h-37,action,15,DARK if allowed else DIM,"C")

    def picker(self):
        s = self.view
        self.hits = {}
        self.hot("dismiss",0,0,self.w,self.h)
        x, y = self.left-6,self.head+44
        w = self.right-self.left+12
        items = []
        if s.selected is not None:
            label = s.selected.name if len(s.selection)==1 else str(len(s.selection))
            items.append(("selected",tr("Selection","選択中")+"   "+label))
            if not s.review.read_only and len(s.selection)==1:
                items.append(("surface",tr("Inspect selection","選択中の仕上がり")))
        items.append(("station",tr("Example   Space station","見本   宇宙ステーション")))
        items.append(("hull",tr("Example   Hull","見本   船体")))
        h = 12+36*len(items)
        self.chip(x-1,y-1,w+2,h+2,HAIR,7)
        self.chip(x,y,w,h,TOP,6)
        for i, (key,label) in enumerate(items):
            by = y+6+36*i
            hover = self.hot(key,x+6,by,w-12,34)
            if hover:
                self.chip(x+6,by,w-12,34,ACTIVE)
            self.label(x+16,by+17,label,13,AQUA if hover else INK,"L",w-34)

    def footer(self):
        y = self.h-self.foot
        self.rect(0,y,self.width,self.foot,TOP)
        self.rect(0,y,self.width,1,HAIR)
        short = self.width<694
        self.label(18,y+20,tr("Drag to orbit    Shift + drag to pan    Scroll to zoom",
                              "ドラッグで回転    Shift ＋ ドラッグで移動    ホイールで拡大縮小")
                   if not short else tr("Drag to orbit    Scroll to zoom","ドラッグで回転    ホイールで拡大縮小"),
                   12,MUTED,'L',self.width-164)
        self.label(self.width-18,y+20,tr("Esc  Back","Esc で戻る"),12,MUTED,"R")

    def draw(self):
        self.stage()
        self.header()
        self.footer()
        self.rail_content()
        self.flush()
        if self.view.picker:
            self.picker()
            self.flush()
        self.view.hits = self.hits


def _actions():
    return {1:(tr("Updated","変更"),BLUE), 2:(tr("Added","追加"),AQUA),
            3:(tr("Removed","削除"),AMBER), 4:(tr("Protected","保護"),AMBER)}


def draw(view, region, scale):
    blend = gpu.state.blend_get()
    depth = gpu.state.depth_test_get()
    try:
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("ALPHA")
        if view.inline:
            Layout(view,region,max(0.8,scale)).editor()
            return
        factor = max(0.78, min(scale, region.width / 920, region.height / 612))
        frame = Layout(view, region, factor)
        if frame.w < 900 or frame.h < 602:
            frame.rect(0,0,frame.w,frame.h,TOP)
            frame.label(frame.w/2,frame.h/2-25,tr("Enlarge the window","ウィンドウを広げてください"),
                        15,INK,"C")
            frame.button("back",frame.w/2-70,frame.h/2+7,140,33,tr("Back to edit","編集に戻る"))
            frame.flush()
            view.hits = frame.hits
            view.stage = None
        else:
            frame.draw()
    finally:
        gpu.state.blend_set(blend)
        gpu.state.depth_test_set(depth)
