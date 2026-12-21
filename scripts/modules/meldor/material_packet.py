# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack image inputs for the material baking request."""

from array import array
from struct import Struct
from sys import byteorder


_MAX_COMMAND = 32 * 1024 * 1024 - 1
_MAX_IMAGES = 128
_MAX_GRAPHS = 128
_MAX_SIDE = 8192
_MAX_PIXELS = 16_777_216
_HEADER = Struct("<III")
_COUNT = Struct("<I")
_BINDING = Struct("<IIIIIId")
_IMAGE = Struct("<II")
_SOCKETS = {"base_color": 0, "metallic": 1, "roughness": 2, "normal": 4, "emission_map": 6}
_INTERPOLATION = {"linear": 0, "closest": 1}
_EXTENSION = {"repeat": 0, "extend": 1, "clip": 2, "mirror": 3}
_BINDING_FIELDS = {"image", "uv_set", "interpolation", "extension", "channel", "strength"}
_IMAGE_FIELDS = {"width", "height", "pixels"}


def _fail(field, en, ja):
    reason_en = f"{field}: {en}"
    reason_ja = f"{field} · {ja}"
    exc = ValueError(f"{reason_en} / {reason_ja}")
    exc.reason_en, exc.reason_ja = reason_en, reason_ja
    exc.diagnostic = {"stage": "input", "field": field, "reason": en}
    raise exc


def _integer(value, first, last, field):
    if type(value) is not int or not first <= value <= last:
        if last < first:
            _fail(field, "No referenced item is available.", "参照先がありません。")
        _fail(field, f"Expected an integer from {first:,} to {last:,}.",
              f"{first:,}〜{last:,}の整数を指定してください。")
    return value


def _choice(value, choices, field):
    if type(value) is not str or value not in choices:
        names = ", ".join(choices)
        _fail(field, f"Choose one of {names}.", f"{names} のいずれかを指定してください。")
    return choices[value]


def _image_specs(images):
    if images is None:
        return []
    if type(images) is not list or len(images) > _MAX_IMAGES:
        _fail("images", "Expected a list of at most 128 images.", "128枚以内の画像のリストを指定してください。")
    total = 0
    specs = []
    for index, image in enumerate(images):
        field = f"images[{index}]"
        if type(image) is not dict or image.keys() != _IMAGE_FIELDS:
            _fail(field, "Expected width, height and pixels.", "width、height、pixels を指定してください。")
        width = _integer(image["width"], 1, _MAX_SIDE, f"{field}.width")
        height = _integer(image["height"], 1, _MAX_SIDE, f"{field}.height")
        count = width * height
        total += count
        if total > _MAX_PIXELS:
            _fail("images", "The images exceed 16,777,216 pixels in total.",
                  "全画像の合計が16,777,216画素を超えています。")
        pixels = image["pixels"]
        float_array = type(pixels) is array and pixels.typecode == "f" and pixels.itemsize == 4
        if (not float_array and type(pixels) not in (list, tuple)) or len(pixels) != 4 * count:
            _fail(f"{field}.pixels", f"Expected {4 * count:,} RGBA components in a float array, list or tuple.",
                  f"浮動小数点の配列、リスト、タプルのいずれかでRGBA {4 * count:,}成分を指定してください。")
        specs.append((width, height, pixels))
    return specs


def _binding_rows(bindings, graphs, image_count, uv_count):
    if bindings is None:
        bindings = ({},) * len(graphs)
    if type(bindings) not in (list, tuple) or len(bindings) != len(graphs):
        _fail("bindings", "Provide one binding dictionary per graph.",
              "グラフごとにバインド指定の辞書を1つ用意してください。")
    for index, (group, graph) in enumerate(zip(bindings, graphs, strict=True)):
        field = f"bindings[{index}]"
        if type(group) is not dict or group.keys() - _SOCKETS.keys():
            _fail(field, "Only base_color, metallic, roughness, normal and emission_map may be bound.",
                  "base_color、metallic、roughness、normal、emission_map だけを指定できます。")
        graph_field = f"graphs[{index}]"
        if type(graph) not in (list, tuple) or not graph or type(graph[-1]) is not dict:
            _fail(graph_field, "Expected a graph ending in a Principled node.",
                  "末尾に Principled ノードがあるグラフを指定してください。")
        inputs = graph[-1].get("inputs", {})
        if graph[-1].get("kind") != "principled" or type(inputs) is not dict:
            _fail(graph_field, "Expected a final Principled node with dictionary inputs.",
                  "末尾に inputs が辞書の Principled ノードを指定してください。")
        yield _COUNT.pack(len(group))
        for name, socket in _SOCKETS.items():
            if name not in group:
                continue
            binding = group[name]
            label = f"{field}.{name}"
            if socket in inputs:
                _fail(label, f"Remove socket {socket} from the final node's inputs before binding an image.",
                      f"画像を指定する前に、末尾ノードの inputs からソケット {socket} を除いてください。")
            if (type(binding) is not dict or binding.keys() - _BINDING_FIELDS
                    or "image" not in binding or "uv_set" not in binding):
                _fail(label, "Specify image and uv_set, with optional interpolation, extension, channel and strength.",
                      "image と uv_set を指定してください。interpolation、extension、channel、strength は省略できます。")
            image = _integer(binding["image"], 0, image_count - 1, f"{label}.image")
            uv = _integer(binding["uv_set"], 0, uv_count - 1, f"{label}.uv_set")
            interpolation = _choice(binding.get("interpolation", "linear"), _INTERPOLATION, f"{label}.interpolation")
            extension = _choice(binding.get("extension", "repeat"), _EXTENSION, f"{label}.extension")
            channel = _integer(binding.get("channel", 0), 0, 2 if name in ("metallic", "roughness") else 0,
                               f"{label}.channel")
            strength = binding.get("strength", 1.0)
            if name == "normal":
                if type(strength) not in (int, float) or not 0 <= strength <= 10:
                    _fail(f"{label}.strength", "Expected a finite normal strength from 0 to 10.",
                          "法線の強度を0〜10の有限な数値で指定してください。")
            elif type(strength) not in (int, float) or strength != 1:
                _fail(f"{label}.strength", "Strength must be 1 for this input.", "この入力の強度には1を指定してください。")
            yield _BINDING.pack(socket, image, uv, interpolation, extension, channel, strength)


def _pixel_bytes(pixels, index):
    try:
        values = pixels if type(pixels) is array else array("f", pixels)
    except (TypeError, ValueError, OverflowError):
        _fail(f"images[{index}].pixels", "Components must be convertible to float32.",
              "float32 に変換できる成分を指定してください。")
    if values.itemsize != 4:
        _fail(f"images[{index}].pixels", "This Python does not provide 32-bit float arrays.",
              "この Python では32ビット浮動小数点の配列を使えません。")
    if byteorder != "little":
        if values is pixels:
            values = values[:]
        values.byteswap()
    # Joining buffer views copies straight into the result. Keep the original
    # float bits, including subnormals and signed zeros, for the native check.
    return memoryview(values).cast("B")


def packet(command, images, bindings, graphs, uv_count):
    """Return the little-endian image packet for an existing text request.

    The request builder validates graph contents; only the final sockets
    are checked here for conflicts. The native consumer checks pixel values.
    """
    if (type(command) is not str or not 1 <= len(command) <= _MAX_COMMAND
            or not command.isascii() or "\0" in command or not command.strip()):
        _fail("command", "Expected a non-empty ASCII request under 32 MiB without NUL.",
              "NUL文字を含まない32 MiB未満のASCII要求を指定してください。")
    if type(graphs) not in (list, tuple) or not 1 <= len(graphs) <= _MAX_GRAPHS:
        _fail("graphs", "Expected 1–128 material graphs.", "1〜128個の材質グラフを指定してください。")
    uv_count = _integer(uv_count, 1, 4, "uv_count")
    specs = _image_specs(images)
    bindings_on_wire = list(_binding_rows(bindings, graphs, len(specs), uv_count))
    parts = [_HEADER.pack(len(command), len(specs), len(graphs)), command.encode("ascii"), *bindings_on_wire]
    for index, (width, height, pixels) in enumerate(specs):
        parts.append(_IMAGE.pack(width, height))
        parts.append(_pixel_bytes(pixels, index))
    return b"".join(parts)
