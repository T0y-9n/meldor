# SPDX-License-Identifier: GPL-3.0-or-later
"""Read real mesh corners, UVs and the material sockets used for shape comparisons."""

from contextlib import ExitStack
from dataclasses import dataclass
import math

import bpy
import numpy as np

from . import material_nodes, material_textures, mesh_object, parts

_MAX_TRIANGLES = 1_600_000


def check_count(count):
    if not 0 < count <= _MAX_TRIANGLES:
        raise ValueError("Preview triangle budget exceeded")


@dataclass(frozen=True)
class Finish:
    rgb: tuple = (0.52, 0.62, 0.71)
    metal: float = 0.05
    rough: float = 0.46
    emission: float = 0.0
    images: tuple = ()
    partial: bool = False
    glow: tuple = (0.0, 0.0, 0.0)
    factors: tuple = (1.0, 1.0)


def _scalar_input(link, graph):
    """glTF can multiply either channel of a packed texture by a constant."""
    node, output = link
    if node.bl_idname == "ShaderNodeMath" and node.operation == 'MULTIPLY' and output.identifier == "Value":
        for index in (0,1):
            constant = node.inputs[index]
            if not graph.source(node,constant):
                source = graph.source(node,node.inputs[1-index])
                if source:
                    return source, material_nodes._default(node,constant)
    return link, 1.0


def _finish(mat, uv, uv_names=()):
    if not mat:
        return Finish()
    fallback = Finish(tuple(mat.diffuse_color[:3]), mat.metallic, mat.roughness,
                      partial=bool(mat.node_tree))
    if not mat.node_tree:
        return fallback
    tree = mat.node_tree
    target = tree.get_output_node("CYCLES")
    if not target or target.mute or "Surface" not in target.inputs:
        return fallback
    try:
        textures = material_textures.TextureSet(uv_names or [uv],uv) if uv else None
        graph = material_nodes._Graph(tree, uv, uv, textures)
        source = graph.source(target, target.inputs["Surface"])
        if not source or source[0].bl_idname != "ShaderNodeBsdfPrincipled":
            return fallback
        shader = source[0]
        base = tuple(shader.inputs["Base Color"].default_value[:3])
        metal = shader.inputs["Metallic"].default_value
        rough = shader.inputs["Roughness"].default_value
        emission = shader.inputs["Emission Strength"].default_value
        glow = tuple(shader.inputs['Emission Color'].default_value[:3])
        images = []
        factors = {"Roughness":1.0, "Metallic":1.0}
        partial = bool(target.inputs['Displacement'].is_linked or target.inputs["Volume"].is_linked)
        channels = ("Base Color", "Normal", "Roughness", "Metallic", "Emission Color")
        for name in channels:
            link = graph.source(shader, shader.inputs[name])
            use = None
            if link and textures:
                try:
                    if name in factors:
                        link, factors[name] = _scalar_input(link,graph)
                    resolved = textures._resolve(name, link, graph.source)
                    if resolved:
                        use = resolved[1]
                        material_textures._dimensions(use.image, use.node, material_textures._MAX_PIXELS)
                except (OSError, ValueError, RuntimeError, OverflowError):
                    use = None
            if link and use is None:
                partial = True
            images.append(use)
        if any(sock.is_linked and sock.identifier not in channels for sock in shader.inputs):
            partial = True
        # The shader has one UV input per corner and uses render tangents.
        # Keep its partial preview for a material that needs several UV sets
        # or a normal map with a different tangent basis.
        layers = {use.layer for use in images if use}
        if len(layers) > 1 or (images[1] and images[1].layer != uv):
            images = [use if use and use.layer == uv else None for use in images]
            partial = True
        return Finish(base, metal, rough, emission, tuple(images) if any(images) else (), partial, glow,
                      (factors["Roughness"],factors["Metallic"]))
    except (KeyError, TypeError, AttributeError, ValueError, RuntimeError):
        return fallback


def _get(collection, prop, cols, dtype):
    a = np.empty((len(collection),cols), dtype)
    if len(collection):
        collection.foreach_get(prop, a.ravel())
    return a


def _uv_layer(mesh):
    return next((layer for layer in mesh.uv_layers if layer.active_render), mesh.uv_layers.active)


def _slot_uvs(finishes):
    return tuple(next((use.layer for use in slot.images if use), None) for slot in finishes)


def _geometry(mesh, tangents, slot_uvs=()):
    mesh.calc_loop_triangles()
    check_count(len(mesh.loop_triangles))
    v = _get(mesh.vertices, 'co', 3, np.float32)
    verts = _get(mesh.loop_triangles, 'vertices', 3, np.int32).ravel()
    loops = _get(mesh.loop_triangles, 'loops', 3, np.int32).ravel()
    materials = _get(mesh.loop_triangles, 'material_index', 1, np.int32).ravel()
    edges = _get(mesh.edges, 'vertices', 2, np.int32).ravel()
    layer = _uv_layer(mesh)
    uv = _get(layer.uv,'vector',2,np.float32)[loops] if layer else None
    if layer and slot_uvs:
        # Use each material's UVs only for its triangles. Keep the render
        # layer on the rest, including empty material slots.
        for name in set(slot_uvs) - {None, layer.name}:
            slots = [i for i, value in enumerate(slot_uvs) if value == name]
            mask = np.repeat(np.isin(materials, slots), 3)
            if mask.any():
                coords = _get(mesh.uv_layers[name].uv, 'vector', 2, np.float32)
                uv[mask] = coords[loops[mask]]
    basis = None
    if tangents and layer:
        # Blender's own per-corner tangent and handedness include UV seams and sharp edges.
        mesh.calc_tangents(uvmap=layer.name)
        t = _get(mesh.loops,'tangent',3,np.float32)
        b = _get(mesh.loops,'bitangent_sign',1,np.float32)
        basis = np.concatenate((t,b),axis=1)[loops]
    return (v[verts],_get(mesh.corner_normals,'vector',3,np.float32)[loops],
            v[edges],uv,basis,materials,len(mesh.polygons))


@dataclass
class Piece:
    xyz: object
    normal: object
    edges: object
    uv: object
    tangent: object
    slots: list
    material: object
    faces: int


def _place(data, matrix, translation, finishes):
    points, vectors, edges, uv, tangent, material, faces = data
    # Row vectors. Normals use the inverse transpose for non-uniform scales.
    if abs(float(np.linalg.det(matrix))) < 1e-20:
        raise ValueError("Singular mesh transform")
    nmat = np.linalg.inv(matrix).T
    if tangent is not None:
        tangent = np.column_stack((tangent[:,:3] @ matrix, tangent[:,3]*np.sign(np.linalg.det(matrix))))
    return Piece(points @ matrix + translation, vectors @ nmat, edges @ matrix + translation,
                 uv, tangent, finishes, material, faces)


def _object(obj, cache, materials):
    layer = _uv_layer(obj.data)
    name = layer.name if layer else None
    uv_names = tuple(obj.data.uv_layers.keys())
    finishes = []
    for slot in obj.material_slots:
        mat = slot.material
        key = (mat,name,uv_names)
        if key not in materials:
            materials[key] = _finish(mat,name,uv_names)
        finishes.append(materials[key])
    tangents = any(f.images and f.images[1] for f in finishes)
    slot_uvs = _slot_uvs(finishes) if len(uv_names) > 1 else ()
    key = (obj.data.as_pointer(),tangents,slot_uvs)
    if key not in cache:
        cache[key] = _geometry(obj.data,tangents,slot_uvs)
    matrix = np.array(obj.matrix_world, np.float32)
    return _place(cache[key],matrix[:3,:3].T,matrix[:3,3],finishes or [Finish()])


def _generated(geo, name, temp, cache, finishes):
    pose = geo["instances"][name]
    key = pose["mesh"]
    raw = geo["meshes"][key]
    kind = raw["material"]
    if kind not in finishes:
        params = geo["materials"][kind]
        mat = temp.materials.new(kind)
        mat["polaris_finish"] = kind
        finishes[kind] = (mat, Finish(tuple(params[:3]),*params[3:6],glow=tuple(params[:3])))
    mat, finish = finishes[kind]
    if key not in cache:
        mesh = parts._make_mesh(key,raw,mat,[],database=temp)
        cache[key] = _geometry(mesh,False)
    c, s, m = math.cos(pose["angle"]), math.sin(pose["angle"]), pose["mirror"]
    matrix = np.asarray([[c, s, 0], [-s*m, c*m, 0], [0,0,1]],np.float32)
    return _place(cache[key],matrix,np.asarray(pose["position"],np.float32),[finish])


class Shape:
    """Batch linked parts with a common shader while retaining their real polygon edges."""
    def __init__(self, items):
        self.ranges, self.pieces = {}, {}
        self.xyz, self.normal, self.edges, self.uv = [],[],[],[]
        self.pigment, self.properties, self.glow = [],[],[]
        self.has_uv = self.has_images = self.has_normal = self.partial = False
        self.map_counts = [set() for _ in range(5)]
        self.uv_faces = self.faces = 0
        self.bindings = {}
        self.tangent = None
        size = 0
        for name, part in items:
            count = len(part.xyz)
            check_count((size+count)//3)
            self.ranges[name] = slice(size,size+count)
            self.pieces[name] = part
            self.faces += part.faces
            self.xyz.append(part.xyz)
            self.normal.append(part.normal)
            self.edges.append(part.edges)
            if part.uv is not None:
                self.uv_faces += part.faces
                self.has_uv = True
                self.uv.append(part.uv)
            else:
                self.uv.append(np.zeros((count,2),np.float32))
            ids = part.material
            if ids.min() < 0 or ids.max() >= len(part.slots):
                raise ValueError("Missing mesh material")
            colors = np.array([(*f.rgb,f.emission) for f in part.slots],np.float32)
            properties = np.array([(f.metal,f.rough,float(part.uv is not None)) for f in part.slots],np.float32)
            glow = np.array([f.glow for f in part.slots],np.float32)
            self.glow.append(np.repeat(glow[ids],3,axis=0))
            self.pigment.append(np.repeat(colors[ids],3,axis=0))
            self.properties.append(np.repeat(properties[ids],3,axis=0))
            for i, f in enumerate(part.slots):
                if len(part.slots)==1:
                    loc = slice(size,size+count)
                else:
                    loc = np.flatnonzero(np.repeat(ids==i,3))+size
                    if not len(loc):
                        continue
                self.partial |= f.partial
                self.has_images |= bool(f.images)
                self.has_normal |= bool(f.images and f.images[1])
                for mapped, use in zip(self.map_counts, f.images):
                    if use:
                        mapped.add(use.image)
                self.bindings.setdefault((f.images,f.factors),[]).append(loc)
            size += count
        check_count(size//3)
        for name in ("xyz","normal","edges","uv","pigment","properties","glow"):
            values = np.ascontiguousarray(np.concatenate(getattr(self,name)))
            if not np.isfinite(values).all():
                raise ValueError("Non-finite preview")
            setattr(self,name,values)
        if self.has_normal:
            self.tangent = np.zeros((size,4),np.float32)
            for key, p in self.pieces.items():
                if p.tangent is not None:
                    self.tangent[self.ranges[key]] = p.tangent
        self.low = self.xyz.min(axis=0).astype(float)
        self.high = self.xyz.max(axis=0).astype(float)
        self.extent = self.high-self.low
        self.triangles = size//3

    def groups(self, plan):
        tag = np.zeros(len(self.xyz),dtype=np.float32)
        for index, op in ((1,'update'),(2,'add'),(3,'remove'),(4,'blocked')):
            names = plan["blocked"] if op=='blocked' else plan["changes"][op]
            for name in names:
                if name in self.ranges:
                    tag[self.ranges[name]] = index
        return tag

    @classmethod
    def generated(cls, geo, report, keep=None):
        check_count(report["triangles"])
        cache, finishes = {}, {}
        with bpy.types.BlendData.temp_data() as temp:
            def piece(name):
                if keep and name in keep[0]:
                    return keep[1].pieces[name]
                return _generated(geo,name,temp,cache,finishes)
            return cls((n,piece(n)) for n in geo["instances"])

    @classmethod
    def scene(cls, objects, context):
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        cache, materials = {}, {}
        return cls((n,_object(ob.evaluated_get(depsgraph),cache,materials))
                   for n,ob in objects.items())

    @classmethod
    def edited(cls, src, data, smooth, before, name, *, retain_mesh=False):
        with ExitStack() as owner:
            temp = owner.enter_context(bpy.types.BlendData.temp_data())
            mesh = temp.meshes.new("Compare")
            slots = [temp.materials.new("Slot") for _ in src.slots]
            mesh_object._fill_mesh(mesh,src,data,smooth,slots)
            matrix = np.asarray(src.matrix,np.float32)
            finishes = before.pieces[name].slots
            slot_uvs = _slot_uvs(finishes) if len(mesh.uv_layers) > 1 else ()
            piece = _place(_geometry(mesh,before.has_normal,slot_uvs),matrix[:3,:3].T,
                           matrix[:3,3],finishes)
            shape = cls([(name,piece)])
            if retain_mesh:
                shape.preview_mesh = mesh
                shape._owner = owner.pop_all()
            return shape

    def release(self):
        """Free only the isolated mesh built for the editor comparison."""
        if getattr(self, "_owner", None):
            self.preview_mesh = None
            self._owner.close()
            self._owner = None
