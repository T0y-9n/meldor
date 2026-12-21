# SPDX-License-Identifier: GPL-3.0-or-later
"""Translate the active material surface to a procedural bake graph."""

import math

from .mesh_material import _MAX_NODES as _MAX_GRAPH_NODES


# Socket identifiers, independent of translated labels and UI order.
_PORTS = {
    "ShaderNodeTexCoord": ("texcoord", (), ("Generated", "Normal", "UV", "Object")),
    "ShaderNodeUVMap": ("texcoord", (), (None, None, "UV", None)),
    "ShaderNodeMapping": ("mapping", ("Vector", "Location", "Rotation", "Scale"), ("Vector",)),
    "ShaderNodeTexNoise": ("noise", ("Vector", "W", "Scale", "Detail", "Roughness",
                                    "Lacunarity", "Distortion"), ("Fac", "Color")),
    "ShaderNodeTexVoronoi": ("voronoi", ("Vector", "W", "Scale", "Detail", "Roughness",
                                        "Lacunarity", "Randomness"),
                            ("Distance", "Color", "Position", "W")),
    "ShaderNodeTexBrick": ("brick", ("Vector", "Color1", "Color2", "Mortar", "Scale",
                                    "Mortar Size", "Mortar Smooth", "Bias", "Brick Width",
                                    "Row Height"), ("Color", "Fac")),
    "ShaderNodeValToRGB": ("ramp", ("Fac",), ("Color", "Alpha")),
    "ShaderNodeMapRange": ("map_range", ("Value", "From Min", "From Max", "To Min", "To Max"),
                           ("Result",)),
    "ShaderNodeMix": ("mix", ("Factor_Float", "A_Color", "B_Color"), ("Result_Color",)),
    "ShaderNodeSeparateColor": ("separate_hsv", ("Color",), ("Red", "Green", "Blue")),
    "ShaderNodeMath": ("math", ("Value", "Value_001"), ("Value",)),
    "ShaderNodeBump": ("bump", ("Strength", "Distance", "Filter Width", "Height", "Normal"), ("Normal",)),
    "ShaderNodeBsdfPrincipled": ("principled", ("Base Color", "Metallic", "Roughness", "IOR",
                                               "Normal", "Transmission Weight", "Emission Color",
                                               "Emission Strength"), ("BSDF",)),
}

_PRINCIPLED_DEFAULTS = {
    "Alpha": 1.0,
    "Thin Wall": False,
    "Diffuse Roughness": 0.0,
    "Subsurface Weight": 0.0,
    "Subsurface Radius": (1.0, 0.2, 0.1),
    "Subsurface Scale": 0.005,
    "Subsurface IOR": 1.4,
    "Subsurface Anisotropy": 0.0,
    "Specular IOR Level": 0.5,
    "Specular Tint": (1.0, 1.0, 1.0, 1.0),
    "Anisotropic": 0.0,
    "Anisotropic Rotation": 0.0,
    "Tangent": (0.0, 0.0, 0.0),
    "Transmission Dispersion Scale": 0.0,
    "Transmission Dispersion Abbe Number": 20.0,
    "Coat Weight": 0.0,
    "Coat Roughness": 0.03,
    "Coat IOR": 1.5,
    "Coat Tint": (1.0, 1.0, 1.0, 1.0),
    "Coat Normal": (0.0, 0.0, 0.0),
    "Sheen Weight": 0.0,
    "Sheen Roughness": 0.5,
    "Sheen Tint": (1.0, 1.0, 1.0, 1.0),
    "Thin Film Thickness": 0.0,
    "Thin Film IOR": 1.33,
}
_BLEND = ("MIX", "ADD", "MULTIPLY", "SUBTRACT", "SCREEN", "DIFFERENCE", "LINEAR_LIGHT")
_MATH = ("ADD", "SUBTRACT", "MULTIPLY", "DIVIDE", "MINIMUM", "MAXIMUM", "ABSOLUTE")
_ZERO_VECTOR = (0.0, 0.0, 0.0)


def _fail(code, en, ja, *, node=None, socket=None, setting=None):
    node_name = node.name if node is not None else None
    details = " | ".join(str(value) for value in (node_name, socket, setting) if value is not None)
    message = f"{en} / {ja}"
    if details:
        message += f" ({details})"
    error = ValueError(message)
    error.code = code
    error.reason_en, error.reason_ja = en, ja
    error.node = node_name
    error.socket, error.setting = socket, setting
    raise error


def _choice(node, field, choices):
    actual = getattr(node, field)
    if actual not in choices:
        _fail("setting", "Unsupported node setting", "未対応のノード設定です",
              node=node, setting=f"{field}={actual}")
    return choices.index(actual)


def _number(value, node, field, limit):
    value = float(value)
    if not math.isfinite(value) or abs(value) > limit:
        _fail("number", "Node value is outside the supported finite range",
              "ノードの値が対応範囲内の有限値ではありません", node=node, socket=field)
    return value


def _default(node, socket):
    width = {"VALUE": 1, "VECTOR": 3, "RGBA": 4}.get(socket.type)
    if width is None:
        _fail("socket", "Unsupported socket value type", "未対応のソケットの値型です",
              node=node, socket=socket.identifier)
    if width == 1:
        return _number(socket.default_value, node, socket.identifier, 1e9)
    values = tuple(socket.default_value)
    if len(values) != width:
        _fail("socket", "Unexpected socket value size", "ソケットの成分数が想定と異なります",
              node=node, socket=socket.identifier)
    return tuple(_number(value, node, socket.identifier, 1e9) for value in values)


def _is_default(node, socket, expected):
    if isinstance(expected, bool):
        return socket.type == "BOOLEAN" and socket.default_value == expected
    actual = _default(node, socket)
    if isinstance(expected, tuple):
        return isinstance(actual, tuple) and len(actual) == len(expected) and all(
            math.isclose(a, b, rel_tol=5e-8, abs_tol=0.0) for a, b in zip(actual, expected))
    return isinstance(actual, float) and math.isclose(actual, expected, rel_tol=5e-8, abs_tol=0.0)


def _texture_settings(node):
    # Procedural textures have embedded mapping controls in RNA in addition
    # to the visible sockets. The bake graph represents neither control set.
    mapping = node.texture_mapping
    if (mapping.vector_type != "POINT" or mapping.mapping != "FLAT"
            or (mapping.mapping_x, mapping.mapping_y, mapping.mapping_z) != ("X", "Y", "Z")
            or tuple(mapping.translation) != _ZERO_VECTOR or tuple(mapping.rotation) != _ZERO_VECTOR
            or tuple(mapping.scale) != (1.0, 1.0, 1.0) or mapping.use_min or mapping.use_max):
        _fail("setting", "Use a Mapping node for texture coordinate transforms",
              "座標変換には独立したマッピングノードを使ってください", node=node, setting="texture_mapping")
    color = node.color_mapping
    if (color.use_color_ramp or color.blend_factor != 0.0
            or (color.brightness, color.contrast, color.saturation) != (1.0, 1.0, 1.0)):
        _fail("setting", "Embedded texture color adjustments are unsupported",
              "テクスチャ内蔵の色調整には対応していません", node=node, setting="color_mapping")


def _settings(node, kind, spec):
    params = ()
    if kind in ("noise", "voronoi", "brick"):
        _texture_settings(node)
    if kind == "mapping":
        _choice(node, "vector_type", ("POINT",))
    elif kind == "noise":
        _choice(node, "noise_type", ("FBM",))
        dimensions = 3 + _choice(node, "noise_dimensions", ("3D", "4D"))
        params = (dimensions, int(node.normalize))
    elif kind == "voronoi":
        dimensions = 3 + _choice(node, "voronoi_dimensions", ("3D", "4D"))
        feature = _choice(node, "feature", ("F1", "DISTANCE_TO_EDGE"))
        metric = _choice(node, "distance", ("EUCLIDEAN", "MANHATTAN", "CHEBYCHEV"))
        params = (dimensions, feature, metric, int(node.normalize))
    elif kind == "brick":
        params = (node.offset, node.offset_frequency, node.squash, node.squash_frequency)
    elif kind == "ramp":
        ramp = node.color_ramp
        if ramp.color_mode != "RGB" or ramp.interpolation != "LINEAR":
            _fail("setting", "Color Ramp requires RGB and Linear", "カラーランプはRGBとリニアにしてください",
                  node=node, setting=f"{ramp.color_mode}/{ramp.interpolation}")
        stops = []
        for element in ramp.elements:
            point = _number(element.position, node, "position", 1.0)
            if point < 0 or (stops and point <= stops[-1][0]):
                _fail("setting", "Color Ramp stops must have distinct increasing positions",
                      "カラーランプの位置は重複のない昇順にしてください", node=node)
            stops.append((point, tuple(_number(c, node, "color", 1e9) for c in element.color)))
        if not 1 <= len(stops) <= 32:
            _fail("setting", "Color Ramp stop count is out of range", "カラーランプの要素数が範囲外です", node=node)
        spec["stops"] = stops
    elif kind == "map_range":
        _choice(node, "data_type", ("FLOAT",))
        _choice(node, "interpolation_type", ("LINEAR",))
        params = (int(node.clamp),)
    elif kind == "mix":
        _choice(node, "data_type", ("RGBA",))
        params = (_choice(node, "blend_type", _BLEND), int(node.clamp_factor), int(node.clamp_result))
    elif kind == "separate_hsv":
        _choice(node, "mode", ("HSV",))
    elif kind == "math":
        params = (_choice(node, "operation", _MATH), int(node.use_clamp))
    elif kind == "bump":
        params = (int(node.invert),)
    elif kind == "principled":
        _choice(node, "distribution", ("MULTI_GGX",))
        _choice(node, "subsurface_method", ("RANDOM_WALK",))
    if params:
        spec["params"] = [_number(p, node, "params", 1e6) for p in params]


class _Graph:
    def __init__(self, tree, uv_map, render_uv, textures=None):
        self.render_uv = render_uv
        self.uv_map = uv_map
        self.textures = textures
        self.image_inputs = {}
        self.coat = {}
        self.links = {}
        for link in tree.links:
            self.links.setdefault(link.to_socket.as_pointer(), []).append(link)
        self.nodes = []
        self.indices = {}

    def source(self, node, socket):
        """Resolve one incoming link, including any number of ordinary reroutes."""
        seen = set()
        while True:
            links = self.links.get(socket.as_pointer(), ())
            if not links:
                return None
            if len(links) != 1:
                _fail("link", "Input has more than one link", "入力に複数のリンクがあります",
                      node=node, socket=socket.identifier)
            link = links[0]
            if not link.is_valid or link.is_muted:
                _fail("link", "Invalid or muted link, possibly part of a cycle",
                      "無効かミュートされたリンクです。循環も確認してください",
                      node=node, socket=socket.identifier)
            if socket.is_unavailable or link.from_socket.is_unavailable:
                _fail("socket", "Link uses an unavailable socket", "リンクが無効なソケットを使用しています",
                      node=node, socket=socket.identifier)
            node, output = link.from_node, link.from_socket
            if node.mute:
                _fail("setting", "Muted nodes are unsupported", "ミュートされたノードには対応していません", node=node)
            if node.bl_idname != "NodeReroute":
                return node, output
            key = node.as_pointer()
            if key in seen:
                _fail("cycle", "Cycle through reroutes", "再ルートの循環があります", node=node)
            seen.add(key)
            socket = node.inputs[0]
            if socket.as_pointer() not in self.links:
                _fail("link", "Reroute has no connected source", "再ルートの入力が未接続です", node=node)

    def output_index(self, node, output):
        port = _PORTS.get(node.bl_idname)
        if port is None:
            _fail("node", "Unsupported node", "未対応のノードです", node=node, setting=node.bl_idname)
        if output.identifier not in port[2] or output.is_unavailable:
            _fail("socket", "Unsupported node output", "未対応のノード出力です",
                  node=node, socket=output.identifier)
        if node.bl_idname == "ShaderNodeTexCoord" and output.identifier == "UV":
            self.check_uv(node, "")
        return port[2].index(output.identifier)

    def check_uv(self, node, name):
        # An implicit input and a named node can refer to the same layer.
        if (name or self.render_uv) != self.uv_map:
            _fail("uv", "The graph needs a different UV map; use one explicit matching map "
                        "or bake the active render UV for implicit coordinates",
                  "別のUVマップが参照されています。名前を一つにそろえるか、既定座標にはレンダー用UVを使ってください",
                  node=node, setting=name or "active render UV")

    def describe(self, node):
        node_type = node.bl_idname
        kind, names, _ = _PORTS[node_type]
        spec = {"kind": kind, "inputs": {}}
        _settings(node, kind, spec)
        if node_type == "ShaderNodeTexCoord" and node.object is not None:
            _fail("object", "Texture Coordinate references a different object space",
                  "テクスチャ座標に別のオブジェクト空間が指定されています", node=node)
        if kind == "texcoord" and node.from_instancer:
            _fail("object", "Instancer coordinates are unsupported", "インスタンサー座標には対応していません", node=node)
        if node_type == "ShaderNodeUVMap":
            self.check_uv(node, node.uv_map)
        by_id = {sock.identifier: sock for sock in node.inputs}
        input_number = {name: i for i, name in enumerate(names)}
        deps = {}
        for name, sock in by_id.items():
            linked = sock.as_pointer() in self.links
            if name not in input_number:
                # A constant coat is a property of the receiving shader.
                # Keep it outside the four baked texture channels.
                if (kind == "principled" and self.textures is not None and not linked
                        and name in ("Coat Weight", "Coat Roughness", "Coat IOR", "Coat Tint")):
                    if not _is_default(node, sock, _PRINCIPLED_DEFAULTS[name]):
                        self.coat[name] = _default(node, sock)
                    continue
                if linked or (not sock.is_unavailable and
                              (kind != "principled" or name not in _PRINCIPLED_DEFAULTS
                               or not _is_default(node, sock, _PRINCIPLED_DEFAULTS[name]))):
                    _fail("socket", "Unsupported or modified input", "未対応か既定値から変更された入力です",
                          node=node, socket=name)
                continue
            number = input_number[name]
            if linked:
                upstream = self.source(node, sock)
                if kind == "principled" and self.textures is not None:
                    use = self.textures._resolve(name, upstream, self.source)
                    if use is not None:
                        key, binding = use
                        self.image_inputs[key] = binding
                        continue
                deps[number] = upstream
            elif not sock.is_unavailable:
                value = _default(node, sock)
                # The kernel supplies Generated for an unlinked texture vector,
                # and the surface normal for an unlinked Normal.
                if name == "Vector" and kind in ("noise", "voronoi", "brick"):
                    if value != _ZERO_VECTOR:
                        _fail("socket", "Unsupported unlinked texture vector value",
                              "未接続のテクスチャ座標に未対応の値が指定されています", node=node, socket=name)
                elif name == "Normal" and kind in ("principled", "bump"):
                    if value != _ZERO_VECTOR:
                        _fail("socket", "Unsupported unlinked normal value",
                              "未接続の法線に未対応の値が指定されています", node=node, socket=name)
                else:
                    if kind == "brick" and name in ("Brick Width", "Row Height") and value <= 0:
                        _fail("number", "Brick dimensions must be positive",
                              "れんがの幅と高さは正の値にしてください", node=node, socket=name)
                    spec["inputs"][number] = value
        for name in names:
            if name not in by_id:
                _fail("socket", "Expected socket is missing", "必要なソケットが見つかりません",
                      node=node, socket=name)
        return spec, deps

    def build(self, root):
        # Postorder DFS with an explicit stack so the accepted graph size does
        # not depend on Python's recursion limit.
        visiting = set()
        stack = [(root, None)]
        while stack:
            node, pending = stack.pop()
            key = node.as_pointer()
            if pending is None:
                if key in self.indices:
                    continue
                if key in visiting:
                    _fail("cycle", "Material graph contains a cycle", "材質グラフに循環があります", node=node)
                if len(visiting) + len(self.nodes) >= _MAX_GRAPH_NODES:
                    _fail("limit", "Material graph exceeds the node limit", "材質グラフのノード数が上限を超えています",
                          node=node)
                visiting.add(key)
                spec, deps = self.describe(node)
                stack.append((node, (spec, deps)))
                for upstream, output in reversed(tuple(deps.values())):
                    self.output_index(upstream, output)
                    if upstream.bl_idname == "ShaderNodeBsdfPrincipled":
                        _fail("surface", "Principled BSDF must appear only at Surface",
                              "プリンシプルBSDFはサーフェスの終端にだけ使用できます", node=upstream)
                    stack.append((upstream, None))
            else:
                spec, deps = pending
                for number, (upstream, output) in deps.items():
                    index = self.indices[upstream.as_pointer()]
                    spec["inputs"][number] = {"link": (index, self.output_index(upstream, output))}
                visiting.remove(key)
                self.indices[key] = len(self.nodes)
                self.nodes.append(spec)
        return self.nodes


def graph_for_material(material, *, uv_map, render_uv=None, textures=None):
    """Translate one material without mutating its nodes or the scene.

    Set render_uv to the name of the active render UV map to resolve implicit
    coordinates. With both names omitted or None, only implicit UVs are allowed.
    IOR and Transmission Weight are preserved in the graph. The four
    baked maps do not encode those properties or a displacement/volume shader.
    A TextureSet collects image bindings instead of those Principled inputs.
    Emission Strength stays in the graph, including for an emission image.

    明示UVは UV Map ノードと同じ名前を指定します。既定UVを参照する場合は
    render_uv にレンダー用UVの名前を渡してください。
    TextureSet を渡した場合、対応する画像入力をグラフから外して登録します。
    発光画像を使う場合も、発光の強さはグラフに残ります。
    """
    for name in (uv_map, render_uv):
        if name is not None and (not isinstance(name, str) or not name.strip()
                                  or "\0" in name or len(name.encode("utf-8")) > 63):
            _fail("uv", "Expected a UV map name or None", "UVマップ名か None を指定してください")
    if textures is not None:
        from .material_textures import TextureSet

        if not isinstance(textures, TextureSet):
            _fail("image", "Supply a TextureSet to collect image inputs",
                  "画像入力を読み取る場合は TextureSet を指定してください")
        uv_map, render_uv = textures._names(uv_map, render_uv)
    tree = material.node_tree if material is not None and getattr(material, "use_nodes", False) else None
    if tree is None or tree.bl_idname != "ShaderNodeTree":
        _fail("material", "A node-based material is required", "ノードを使用する材質を指定してください")
    anim = tree.animation_data
    if anim is not None and (anim.action is not None or anim.drivers or anim.nla_tracks):
        _fail("animation", "Animated material nodes are unsupported", "アニメーション付きの材質ノードには対応していません")
    output = tree.get_output_node("CYCLES")
    if output is None or output.bl_idname != "ShaderNodeOutputMaterial" or not output.is_active_output:
        _fail("surface", "An active material output for the bake renderer is required",
              "焼き付けに使う有効な材質出力がありません")
    if output.mute:
        _fail("setting", "Muted material output is unsupported", "材質出力のミュートには対応していません",
              node=output)
    graph = _Graph(tree, uv_map, render_uv, textures)
    surface = None
    for sock in output.inputs:
        if sock.identifier == "Surface":
            surface = graph.source(output, sock)
        elif sock.as_pointer() in graph.links:
            _fail("socket", "Unsupported material output input", "未対応の材質出力入力です",
                  node=output, socket=sock.identifier)
    if surface is None or surface[0].bl_idname != "ShaderNodeBsdfPrincipled" or surface[1].identifier != "BSDF":
        _fail("surface", "Surface must use a single Principled BSDF",
              "サーフェスにはプリンシプルBSDFを一つ接続してください", node=output, socket="Surface")
    nodes = graph.build(surface[0])
    if textures is not None:
        textures._append(graph.image_inputs)
        textures.coats.append(graph.coat)
    return nodes
