# SPDX-License-Identifier: GPL-3.0-or-later
"""Array interface for bloom on bottom-up linear RGBA images."""

from array import array
from base64 import b64decode
from math import isfinite
from struct import Struct
from sys import byteorder

from .dispatch import binary_query

_MAX_SIDE = 2048
_MAX_PIXELS = 1_048_576
_MAX_RESPONSE = 96 * 1024 * 1024
_MAX_F32 = 3.4028234663852886e38
_BATCH = 512
_RGBA_BYTES = 16
_PAIR_BYTES = 32
_REQUEST = Struct("<4I9d")
_F64 = Struct(">d")
_QUALITY = {"high": 0, "medium": 1, "low": 2}
_DEFAULTS = {
    "threshold": 1.0, "smoothness": 0.1, "clamp": False, "maximum": 10.0,
    "strength": 1.0, "saturation": 1.0, "tint": (1.0, 1.0, 1.0),
    "size": 0.5, "quality": "medium",
}
_REJECTIONS = {
    ("input", "packet"): ("The bloom packet has the wrong length.", "にじみ処理の入力データ長が不正です。"),
    ("input", "dimensions"): ("The bloom image exceeds the size limits.", "にじみ画像の寸法が上限を超えています。"),
    ("input", "settings"): ("The bloom settings are invalid.", "にじみの設定値が不正です。"),
    ("input", "mask"): ("The light mask contains an invalid value.", "灯具マスクに不正な値があります。"),
    ("input", "pixels"): ("The image contains a non-finite channel.", "画像に有限でない成分が含まれています。"),
    ("input", "response_size"): ("The bloom response would exceed the size limit.", "にじみの応答が容量上限を超えます。"),
    ("kernel", "numeric_range"): ("The bloom settings and pixels exceed the supported numeric range.",
                                  "にじみの設定と画素の組み合わせが計算範囲を超えています。"),
    ("output", "result"): ("The bloom result is inconsistent.", "にじみの計算結果に不整合があります。"),
}


def _error(en, ja, stage):
    exc = ValueError(f"{en} / {ja}")
    exc.reason_en, exc.reason_ja = en, ja
    exc.diagnostic = {"stage": stage}
    return exc


def _require(valid):
    if not valid:
        raise _error("The bloom response is invalid or incomplete.",
                     "にじみの応答が不正か、途中で途切れています。", "response")


def _numeric(value, label, japanese):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and -_MAX_F32 <= value <= _MAX_F32:
        return value
    raise _error(f"{label} must be a finite number in the float32 range.",
                 f"{japanese}には単精度浮動小数点の範囲内の有限な数を指定してください。", "input")


def _settings(options):
    if options.keys() - _DEFAULTS.keys():
        raise _error("Unknown bloom setting.", "未対応のにじみ設定が指定されています。", "input")
    s = {**_DEFAULTS, **options}
    quality = s["quality"]
    if not isinstance(quality, str) or quality not in _QUALITY:
        raise _error("Quality must be high, medium, or low.",
                     "品質には high、medium、low のいずれかを指定してください。", "input")
    if type(s["clamp"]) is not bool:
        raise _error("Clamp must be True or False.", "明るさの上限を使うかどうかを True または False で指定してください。", "input")
    tint = s["tint"]
    if not isinstance(tint, (list, tuple, array)) or len(tint) != 3:
        raise _error("Tint must contain three RGB components.", "色合いにはRGBの3成分を指定してください。", "input")
    values = (
        _numeric(s["threshold"], "Threshold", "しきい値"),
        _numeric(s["smoothness"], "Smoothness", "滑らかさ"),
        _numeric(s["maximum"], "Maximum", "明るさの上限"),
        _numeric(s["strength"], "Strength", "強さ"),
        _numeric(s["saturation"], "Saturation", "彩度"),
        *(_numeric(value, "Tint", "色合い") for value in tint),
        _numeric(s["size"], "Size", "広がり"),
    )
    return _QUALITY[quality], s["clamp"], values


def _pixels(pixels, count):
    if not isinstance(pixels, (array, list, tuple)) or len(pixels) != 4 * count:
        raise _error("Supply four flat RGBA components per pixel.",
                     "画素ごとにRGBAの4成分を一次元の配列で指定してください。", "input")
    if isinstance(pixels, array) and pixels.typecode == "f":
        if not all(map(isfinite, pixels)):
            raise _error("The image contains a non-finite channel.", "画像に有限でない成分が含まれています。", "input")
        values = pixels
    else:
        values = array("f", (_numeric(v, "Pixel component", "画素成分") for v in pixels))
    if values.itemsize != 4:
        raise _error("This runtime does not support float32 arrays.",
                     "この実行環境は単精度浮動小数点配列に対応していません。", "transport")
    if byteorder != "little":
        values = values[:]
        values.byteswap()
    return values.tobytes()


def _mask(lights, count):
    if lights is None:
        return b""
    if (not isinstance(lights, (list, tuple)) or len(lights) != count
            or any(type(flag) is not bool for flag in lights)):
        raise _error("Supply one True or False per pixel in the light mask.",
                     "灯具マスクには画素ごとに True または False を指定してください。", "input")
    return bytes(lights)


def _count(text, maximum):
    _require(0 < len(text) <= len(str(maximum)) and text.isdecimal())
    value = int(text)
    _require(value <= maximum and str(value) == text)
    return value


def _response(response, width, height, quality, non_lights):
    count = width * height
    batches = (count + _BATCH - 1) // _BATCH
    upper = 4 * ((count * _PAIR_BYTES + 2) // 3) + 32 * batches + 512
    _require(type(response) is str and 0 < len(response) <= min(upper, _MAX_RESPONSE)
             and response.isascii())
    position = 0

    def line(limit):
        nonlocal position
        end = response.find("\n", position, position + limit + 1)
        if end < 0:
            end = len(response)
        _require(position < end <= position + limit)
        row = response[position:end]
        position = min(end + 1, len(response))
        return row

    parts = line(256).split(" ")
    if parts[0] == "rejected":
        _require(len(parts) == 3 and position == len(response))
        messages = _REJECTIONS.get(tuple(parts[1:]))
        _require(messages is not None)
        raise _error(*messages, parts[1])
    _require(len(parts) == 9 and parts[:4] == ["bloom", "done", str(width), str(height)])
    factor = 1 << quality
    gw, gh = (width + factor - 1) // factor, (height + factor - 1) // factor
    levels = _count(parts[4], min(gw, gh).bit_length() - 1)
    highlights = _count(parts[5], gw * gh)
    spill = _count(parts[6], non_lights)
    sources = _count(parts[7], non_lights)
    encoded_threshold = parts[8]
    _require(len(encoded_threshold) == 16 and all(c in "0123456789abcdef" for c in encoded_threshold))
    threshold = _F64.unpack(bytes.fromhex(encoded_threshold))[0]
    _require(0 <= threshold <= _MAX_F32 and (non_lights > 0 or threshold == 0))

    image, glare = array("f"), array("f")
    _require(image.itemsize == 4)
    for start in range(0, count, _BATCH):
        stride = min(_BATCH, count - start) * _RGBA_BYTES
        encoded_length = 4 * ((2 * stride + 2) // 3)
        fields = line(encoded_length + 24).split(" ")
        _require(len(fields) == 3 and fields[:2] == ["pixels", str(start)]
                 and len(fields[2]) == encoded_length)
        try:
            block = memoryview(b64decode(fields[2], validate=True))
        except ValueError as exc:
            raise _error("The bloom pixels are encoded incorrectly.",
                         "にじみの画素データの符号化が不正です。", "response") from exc
        _require(len(block) == 2 * stride)
        for target, data in ((image, block[:stride]), (glare, block[stride:])):
            pixels = array("f")
            pixels.frombytes(data)
            if byteorder != "little":
                pixels.byteswap()
            alphas = pixels[3::4]
            _require(all(map(isfinite, pixels))
                     and (all(a == 1 for a in alphas) if target is glare else all(a >= 0 for a in alphas)))
            target.extend(pixels)
    _require(position == len(response))
    return dict(status="done", width=width, height=height, image=image, glare=glare,
                levels=levels, highlight_pixels=highlights, spill=spill, spill_source=sources,
                threshold_for_lights_only=threshold)


def bloom_image(pixels, width, height, *, lights=None, **settings):
    """Add bloom to flat, bottom-up, linear RGBA pixels and return both images.

    Both images are array('f'). A light mask has one bool per pixel and enables
    spill statistics. Each side is at most 2048, with at most 1,048,576 pixels.
    """
    if (type(width) is not int or type(height) is not int
            or not 1 <= width <= _MAX_SIDE or not 1 <= height <= _MAX_SIDE
            or width * height > _MAX_PIXELS):
        raise _error("Image sides must be 1 to 2048, with at most 1,048,576 pixels.",
                     "画像の各辺は1～2048、合計は1,048,576画素以下にしてください。", "input")
    count = width * height
    quality, clamp, values = _settings(settings)
    mask = _mask(lights, count)
    flags = int(clamp) | (2 if mask else 0)
    payload = b"".join((_REQUEST.pack(width, height, quality, flags, *values),
                        _pixels(pixels, count), mask))
    try:
        response = binary_query("bloom 1", payload)
    except (ImportError, ValueError, RuntimeError) as exc:
        raise _error("Bloom communication failed.", "にじみ処理との通信に失敗しました。", "transport") from exc
    return _response(response, width, height, quality, mask.count(0))
