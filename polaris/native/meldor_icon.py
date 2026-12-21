# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the Meldor application icon without external artwork or packages."""

import argparse
import math
from pathlib import Path
import struct
import zlib


ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
GRID_SIZE = 32
SUPERSAMPLE = 4
OUTLINE = (
    (5, 23), (5, 5), (10, 5), (16, 13), (22, 5), (27, 5),
    (27, 23), (22, 23), (22, 12), (16, 20), (10, 12), (10, 23),
)
FOLD_FACES = (
    ((0, 139, 152), ((5, 5), (10, 5), (10, 23), (5, 23))),
    ((104, 241, 218), ((10, 5), (16, 13), (16, 20), (10, 12))),
    ((12, 173, 172), ((16, 13), (22, 5), (22, 12), (16, 20))),
    ((56, 215, 192), ((22, 5), (27, 5), (27, 23), (22, 23))),
)


def orbit(pixels, width, start, end):
    """A tapered orbital ribbon passes behind the folded letter and emerges in front."""
    samples = max(30, width // 5)
    points = []
    for i in range(samples + 1):
        t = start + (end - start) * i / samples
        x, y = math.cos(t), math.sin(t)
        weight = max(0, (t + 2.64) / 5.7)
        thickness = 0.36 + 0.64 * weight
        def point(r, offset=0):
            return (16 + 15.55 * r * x, 17.4 + 10.3 * r * y - 4.4 * r * x + offset)
        points.append((point(1, 1.7 * thickness), point(1), point(1 - 0.30 * thickness)))
    for layer in (0, 1):
        first = [p[layer] for p in points]
        last = [p[layer + 1] for p in reversed(points)]
        paint_polygon(pixels, width, (172, 66, 15) if layer == 0 else (255, 137, 43), first + last)


def paint_polygon(pixels, width, color, points):
    """Fill pixels whose centers lie inside a polygon, using half-open edges."""
    scale = width / GRID_SIZE
    vertices = [(x * scale, y * scale) for x, y in points]
    edges = list(zip(vertices, vertices[1:] + vertices[:1]))
    top = math.floor(min(y for _, y in vertices))
    bottom = math.ceil(max(y for _, y in vertices))
    opaque = bytes((*color, 255))
    for row in range(top, bottom):
        y = row + 0.5
        crossings = sorted(
            x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            for (x0, y0), (x1, y1) in edges
            if min(y0, y1) <= y < max(y0, y1)
        )
        for left, right in zip(crossings[::2], crossings[1::2]):
            start = math.ceil(left - 0.5)
            end = math.ceil(right - 0.5)
            offset = (row * width + start) * 4
            pixels[offset:offset + (end - start) * 4] = opaque * (end - start)


def render(size):
    """Draw each frame at its own scale and area-average RGBA coverage."""
    width = size * SUPERSAMPLE
    pixels = bytearray(width * width * 4)

    orbit(pixels, width, -2.64, 0)

    # Project the thickness down and right. Only outward-facing edges are visible.
    depth_x, depth_y = 1, 2
    for (x0, y0), (x1, y1) in zip(OUTLINE, OUTLINE[1:] + OUTLINE[:1]):
        dx, dy = x1 - x0, y1 - y0
        if dy * depth_x - dx * depth_y > 0:
            color = (9, 87, 91) if dx == 0 else (8, 106, 108)
            paint_polygon(pixels, width, color, (
                (x0, y0), (x1, y1),
                (x1 + depth_x, y1 + depth_y), (x0 + depth_x, y0 + depth_y),
            ))

    for color, points in FOLD_FACES:
        paint_polygon(pixels, width, color, points)

    orbit(pixels, width, 0, 3.16)

    result = bytearray()
    area = SUPERSAMPLE ** 2
    for y in range(0, width, SUPERSAMPLE):
        for x in range(0, width, SUPERSAMPLE):
            red = green = blue = covered = 0
            for sy in range(y, y + SUPERSAMPLE):
                offset = (sy * width + x) * 4
                for _ in range(SUPERSAMPLE):
                    r, g, b, alpha = pixels[offset:offset + 4]
                    red += r
                    green += g
                    blue += b
                    covered += alpha == 255
                    offset += 4
            if covered:
                result.extend((
                    (red + covered // 2) // covered,
                    (green + covered // 2) // covered,
                    (blue + covered // 2) // covered,
                    (255 * covered + area // 2) // area,
                ))
            else:
                result.extend(b"\x00" * 4)
    return bytes(result)


def png_chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data)))


def png_bytes(width, height, rgba):
    stride = width * 4
    rows = b"".join(b"\x00" + rgba[i:i + stride] for i in range(0, len(rgba), stride))
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(rows, 9))
        + png_chunk(b"IEND", b"")
    )


def icon_dib(size, rgba):
    """Encode a bottom-up BGRA DIB and DWORD-aligned transparency mask."""
    stride = size * 4
    mask_stride = ((size + 31) // 32) * 4
    color_data = bytearray()
    mask = bytearray(mask_stride * size)
    for row, y in enumerate(range(size - 1, -1, -1)):
        for x in range(size):
            index = y * stride + x * 4
            red, green, blue, alpha = rgba[index:index + 4]
            color_data.extend((blue, green, red, alpha))
            if alpha == 0:
                mask[row * mask_stride + x // 8] |= 0x80 >> (x % 8)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    return header + bytes(color_data) + bytes(mask)


def ico_bytes(frames):
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = len(header) + 16 * len(frames)
    entries = bytearray()
    images = []
    for size, rgba in frames:
        if size == 256:
            image = png_bytes(size, size, rgba)
        else:
            image = icon_dib(size, rgba)
        dimension = size % 256  # The directory encodes 256 as zero.
        entries.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0,
                                   1, 32, len(image), offset))
        images.append(image)
        offset += len(image)
    return header + bytes(entries) + b"".join(images)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    args.path.write_bytes(ico_bytes([(s, render(s)) for s in ICON_SIZES]))


if __name__ == "__main__":
    main()
