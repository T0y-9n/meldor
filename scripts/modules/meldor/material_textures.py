# SPDX-License-Identifier: GPL-3.0-or-later
"""Read image inputs that can be transferred as linear RGBA with named UVs."""

from array import array
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
from struct import unpack_from

import bpy
from mathutils import Color

from .material_nodes import _default, _fail, _texture_settings


_MAX_SIDE = 8192
_MAX_PIXELS = 16_777_216
_MAX_IMAGES = 128
_MAX_PACKED_BYTES = _MAX_PIXELS * 16 + 1_048_576
_HEADER_END = 1_048_576

_INPUTS = {
    "Base Color": "base_color",
    "Metallic": "metallic",
    "Roughness": "roughness",
    "Normal": "normal",
    "Emission Color": "emission_map",
}
_CHANNELS = {"Red": 0, "Green": 1, "Blue": 2}
_INTERPOLATION = {"Linear": "linear", "Closest": "closest"}
_EXTENSION = {"REPEAT": "repeat", "EXTEND": "extend", "CLIP": "clip", "MIRROR": "mirror"}


@dataclass(frozen=True)
class _Use:
    node: object
    image: object
    layer: str
    interpolation: str
    extension: str
    channel: int
    strength: float
    grayscale: bool


def _uv_name(name):
    return (isinstance(name, str) and bool(name.strip()) and "\0" not in name
            and len(name.encode("utf-8", errors="surrogatepass")) <= 63
            and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in name))


def _input(node, identifier):
    for socket in node.inputs:
        if socket.identifier == identifier and not socket.is_unavailable:
            return socket
    _fail("socket", "Expected an available image socket", "画像に必要なソケットを使用できません",
          node=node, socket=identifier)


def _image_color(link, node, socket):
    if link is None or link[0].bl_idname != "ShaderNodeTexImage" or link[1].identifier != "Color":
        _fail("image_link", "Connect the Color output of an Image Texture here",
              "ここには画像テクスチャのカラー出力を接続してください", node=node, socket=socket)
    return link[0]


def _image_id(node):
    image = node.image
    if not isinstance(image, bpy.types.Image):
        _fail("image", "Choose an image in this file", "ファイル内の画像を指定してください", node=node)
    image = image.original
    library = image.library.filepath if image.library is not None else None
    if bpy.data.images.get((image.name, library)) != image:
        _fail("image", "The referenced image is unavailable", "参照している画像が見つかりません", node=node)
    return image


def _image_uv(node, source, render_uv):
    vector = _input(node, "Vector")
    upstream = source(node, vector)
    if upstream is None:
        if _default(node, vector) != (0.0, 0.0, 0.0):
            _fail("uv", "Use the default image coordinates or link an untransformed UV",
                  "画像の既定座標を使うか、変換していないUVを接続してください", node=node)
        return render_uv
    coord, output = upstream
    if output.identifier == "UV" and not getattr(coord, "from_instancer", False):
        if coord.bl_idname == "ShaderNodeUVMap":
            return coord.uv_map or render_uv
        if coord.bl_idname == "ShaderNodeTexCoord" and coord.object is None:
            return render_uv
    _fail("uv", "Image coordinates must use an untransformed UV map",
          "画像の座標には変換していないUVマップを使用してください", node=coord, socket=output.identifier)


def _jpeg_size(data, end):
    at = 2
    while at + 4 <= end and data[at] == 255:
        at += 1
        while at < end and data[at] == 255:
            at += 1
        if at + 3 > end:
            break
        marker = data[at]
        length = int.from_bytes(data[at + 1:at + 3], "big")
        segment = at + 1 + length
        if marker in (0, 0xD8, 0xD9, 0xDA) or length < 2 or segment > end:
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if length >= 8:
                height, width = unpack_from(">HH", data, at + 4)
                return width, height
            break
        at = segment
    return None


def _exr_size(data, end):
    if end < 8 or int.from_bytes(data[4:8], "little") & 0x1800:
        return None
    at = 8
    while at < end and data[at] != 0:
        name_end = data.find(b"\0", at, end)
        if name_end < 0:
            break
        type_end = data.find(b"\0", name_end + 1, end)
        if type_end < 0 or type_end + 5 > end:
            break
        length = unpack_from("<I", data, type_end + 1)[0]
        start = type_end + 5
        if start + length > end:
            break
        if data[at:name_end] == b"dataWindow" and data[name_end + 1:type_end] == b"box2i" and length == 16:
            x0, y0, x1, y1 = unpack_from("<iiii", data, start)
            return x1 - x0 + 1, y1 - y0 + 1
        at = start + length
    return None


def _packed_size(data):
    end = min(len(data), _HEADER_END)
    if end >= 33 and data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
        return unpack_from(">II", data, 16)
    if data.startswith(b"\xff\xd8"):
        return _jpeg_size(data, end)
    if data.startswith(b"\x76\x2f\x31\x01"):
        return _exr_size(data, end)
    return None


def _check_size(size, remaining, node):
    if (len(size) != 2 or any(not 1 <= v <= _MAX_SIDE for v in size)
            or size[0] * size[1] > remaining):
        _fail("image_limit", "Use image sides of 1 to 8,192 and at most 16,777,216 total image pixels",
              "画像の各辺を1〜8,192、全画像の合計を16,777,216画素以下にしてください", node=node)


def _dimensions(image, node, remaining):
    if image.source not in ("FILE", "GENERATED") or image.use_multiview:
        _fail("image_source", "Use a single still or generated image",
              "単一の静止画像または生成画像を使用してください", node=node)
    expected = None
    if not image.has_data:
        if image.source == "GENERATED":
            expected = (image.generated_width, image.generated_height)
        else:
            packed = image.packed_file
            if packed is None:
                _fail("image_unloaded", "Load or pack the external image before baking",
                      "焼き付ける前に外部画像を読み込むか同梱してください", node=node)
            if not 0 < packed.size <= _MAX_PACKED_BYTES:
                _fail("image_limit", "The packed image data is too large or empty",
                      "同梱画像のデータが大きすぎるか空です", node=node)
            # The size property can trigger a decode. Check the packed header first.
            expected = _packed_size(packed.data)
            if expected is None:
                _fail("image_header", "Load this packed image first or use a packed PNG, JPEG, or OpenEXR image",
                      "この同梱画像を先に読み込むか、PNG・JPEG・OpenEXRの同梱画像を使用してください", node=node)
        _check_size(expected, remaining, node)
    size = tuple(image.size)
    if not image.has_data or 0 in size:
        _fail("image_unreadable", "The image pixels could not be read", "画像の画素を読み取れません", node=node)
    _check_size(size, remaining, node)
    if expected is not None and size != expected:
        _fail("image_size", "The decoded size differs from the image header",
              "読み込んだ寸法が画像ヘッダーと一致しません", node=node)
    return size


@lru_cache(maxsize=1)
def _srgb_table():
    return tuple(tuple(Color((code / 255,) * 3).from_srgb_to_scene_linear()) for code in range(256))


def _linear_pixels(image, node, size):
    colorspace = image.colorspace_settings
    floating = image.is_float
    if floating or colorspace.is_data or colorspace.name in ("Linear Rec.709", "Linear"):
        table = None
    elif colorspace.name == "sRGB":
        table = _srgb_table()
    else:
        _fail("image_color_space", "This byte image color space is unsupported",
              "このバイト画像の色空間には対応していません", node=node, setting=colorspace.name)
    width, height = size
    count = width * height
    channels = image.channels
    pixels = image.pixels
    if not 1 <= channels <= 4 or (not floating and channels != 4) or len(pixels) != count * channels:
        _fail("image_pixels", "The number of image components is unsupported",
              "画像の成分数に対応していません", node=node)
    values = array("f", [0]) * (count * 4)
    if channels == 4:
        pixels.foreach_get(values)
    else:
        pixels.foreach_get(memoryview(values)[:count * channels])
        # Expand from the end so the original samples remain available.
        # A single float channel is gray; missing blue in a two-channel image is zero.
        for pixel in range(count - 1, -1, -1):
            start = pixel * channels
            r = values[start]
            g = values[start + 1] if channels >= 2 else r
            b = values[start + 2] if channels == 3 else 0.0 if channels == 2 else r
            out = pixel * 4
            values[out], values[out + 1], values[out + 2], values[out + 3] = r, g, b, 1.0
    independent_alpha = image.alpha_mode in ("CHANNEL_PACKED", "NONE")
    gray = True
    for i in range(0, len(values), 4):
        r, g, b, a = values[i], values[i + 1], values[i + 2], values[i + 3]
        if not (isfinite(r) and isfinite(g) and isfinite(b) and isfinite(a)):
            _fail("image_pixels", "The image contains non-finite pixels",
                  "画像に有限でない画素値があります", node=node)
        if a != 1.0 and not independent_alpha:
            _fail("image_alpha", "Use opaque pixels or an image with independent alpha",
                  "不透明な画素か、アルファがRGBに影響しない画像を使用してください", node=node)
        if table is not None:
            if not (0 <= r <= 1 and 0 <= g <= 1 and 0 <= b <= 1):
                _fail("image_pixels", "Byte sRGB samples are outside the 0 to 1 range",
                      "sRGBバイト画像の画素値が0〜1の範囲外です", node=node)
            r, g, b = table[round(r * 255)][0], table[round(g * 255)][1], table[round(b * 255)][2]
            values[i], values[i + 1], values[i + 2] = r, g, b
        if a != 1.0:
            values[i + 3] = 1.0
        gray = gray and r == g == b
    return dict(width=width, height=height, pixels=values), gray


class TextureSet:
    """Collect image buffers and one binding dictionary per successful material.

    Supply the bake UV first in uv_names and the actual active render UV as
    render_uv. Read images, bindings and layers after collecting the graphs.
    先頭に焼き先UVを置き、render_uv には実際のレンダー用UVを指定します。
    """

    def __init__(self, uv_names, render_uv):
        if (not isinstance(uv_names, (list, tuple)) or not uv_names
                or any(not _uv_name(name) for name in uv_names) or len(set(uv_names)) != len(uv_names)):
            _fail("uv", "Supply distinct mesh UV names with the bake UV first",
                  "実在するUV名を重複なく渡し、焼き先UVを先頭にしてください")
        self._uv_names = set(uv_names)
        if render_uv is not None and (not _uv_name(render_uv) or render_uv not in self._uv_names):
            _fail("uv", "The render UV is not in the mesh", "レンダー用UVがメッシュにありません")
        self._render_uv = render_uv
        self.layers = [uv_names[0]]
        self.images = []
        self.bindings = []
        self.coats = []
        self._indices = {}
        self._pixel_count = 0

    def _names(self, uv_map, render_uv):
        if uv_map is not None and uv_map != self.layers[0]:
            _fail("uv", "The graph bake UV must match the first UV in the texture set",
                  "グラフの焼き先UVは画像セットの先頭UVと一致させてください")
        if render_uv is not None and render_uv != self._render_uv:
            _fail("uv", "The graph render UV must match the render UV in the texture set",
                  "グラフと画像セットには同じレンダー用UVを指定してください")
        return self.layers[0], self._render_uv

    def _resolve(self, name, upstream, source):
        key = _INPUTS.get(name)
        if key is None:
            return None
        node, output = upstream
        channel, strength, gray = 0, 1.0, False
        tangent_uv = None
        if node.bl_idname == "ShaderNodeNormalMap" and key == "normal":
            if (output.identifier != "Normal" or node.space != "TANGENT"
                    or node.convention != "OPENGL"):
                _fail("normal_map", "Use the Normal output of a tangent-space +Y normal map",
                      "接線空間で緑が+Yの法線マップから法線出力を接続してください", node=node)
            strength_input = _input(node, "Strength")
            if source(node, strength_input) is not None:
                _fail("normal_map", "Normal map strength must be a constant",
                      "法線マップの強さには定数を指定してください", node=node, socket="Strength")
            strength = _default(node, strength_input)
            if not 0 <= strength <= 10:
                _fail("normal_map", "Normal map strength must be 0 to 10",
                      "法線マップの強さは0〜10にしてください", node=node, socket="Strength")
            tangent_uv = node.uv_map or self._render_uv
            if tangent_uv is None:
                _fail("uv", "The normal map needs a tangent UV map",
                      "法線マップの接線基底に使うUVを指定してください", node=node)
            node = _image_color(source(node, _input(node, "Color")), node, "Color")
        elif node.bl_idname == "ShaderNodeSeparateColor" and key in ("metallic", "roughness"):
            if node.mode != "RGB":
                return None
            if output.identifier not in _CHANNELS:
                _fail("image_link", "Choose an RGB channel for the scalar texture",
                      "数値テクスチャにはRGBのいずれかの成分を指定してください", node=node)
            link = source(node, _input(node, "Color"))
            if link is None or link[0].bl_idname != "ShaderNodeTexImage":
                return None
            channel = _CHANNELS[output.identifier]
            node = _image_color(link, node, "Color")
        elif node.bl_idname == "ShaderNodeTexImage":
            if key == "normal" or output.identifier != "Color":
                _fail("image_link", "Use an image Color output, with a Normal Map node for normals",
                      "画像のカラー出力を使い、法線には法線マップノードを挟んでください",
                      node=node, socket=output.identifier)
            gray = key in ("metallic", "roughness")
        else:
            return None

        _texture_settings(node)
        if node.projection != "FLAT" or node.interpolation not in _INTERPOLATION or node.extension not in _EXTENSION:
            _fail("image_setting", "Use flat projection, Linear or Closest interpolation, and a supported extension",
                  "平面投影と、リニアか最近傍の補間、対応する拡張方式を使用してください", node=node)
        layer = _image_uv(node, source, self._render_uv)
        if layer not in self._uv_names:
            _fail("uv", "The image UV is missing from the mesh",
                  "画像が使うUVがメッシュにありません", node=node, setting=layer)
        if key == "normal" and layer != tangent_uv:
            _fail("uv", "Image sampling and the normal map must use the same UV",
                  "画像の参照と法線マップの接線基底には同じUVを使用してください", node=node)
        return key, _Use(node, _image_id(node), layer, _INTERPOLATION[node.interpolation],
                         _EXTENSION[node.extension], channel, strength, gray)

    def _append(self, uses):
        # Keep indices from earlier materials stable and commit this material together.
        layers, indices = self.layers.copy(), self._indices.copy()
        pixel_count = self._pixel_count
        images, bindings = [], {}
        for key, use in uses.items():
            if use.layer not in layers:
                if len(layers) >= 4:
                    _fail("uv_limit", "Use at most four UV maps including the bake UV",
                          "焼き先を含めてUVマップは4層まで使用できます", node=use.node)
                layers.append(use.layer)
            pointer = use.image.as_pointer()
            if pointer not in indices:
                if len(self.images) + len(images) >= _MAX_IMAGES:
                    _fail("image_limit", "Use at most 128 images", "画像は128枚まで使用できます", node=use.node)
                try:
                    size = _dimensions(use.image, use.node, _MAX_PIXELS - pixel_count)
                    payload, gray = _linear_pixels(use.image, use.node, size)
                except (OSError, RuntimeError, OverflowError, MemoryError, ReferenceError):
                    _fail("image_unreadable", "The image pixels could not be read",
                          "画像の画素を読み取れません", node=use.node)
                indices[pointer] = (len(self.images) + len(images), gray)
                images.append(payload)
                pixel_count += size[0] * size[1]
            index, gray = indices[pointer]
            if use.grayscale and not gray:
                _fail("image_channel", "For a color image, use Separate Color in RGB mode to select a channel",
                      "色付き画像はRGBモードのカラー分離で成分を選んでください", node=use.node)
            bindings[key] = dict(image=index, uv_set=layers.index(use.layer), interpolation=use.interpolation,
                                 extension=use.extension, channel=use.channel, strength=use.strength)
        self.images.extend(images)
        self.layers[:] = layers
        self._indices = indices
        self._pixel_count = pixel_count
        self.bindings.append(bindings)
