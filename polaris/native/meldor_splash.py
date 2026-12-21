# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the Meldor desktop splash artwork."""

import argparse
import math
from pathlib import Path
import random

from meldor_icon import png_bytes, render


WIDTH = 1280
HEIGHT = 640
LABEL_LEFT = 900
LABEL_BOTTOM = 138


class Canvas:
    def __init__(self):
        self.rgba = bytearray(WIDTH * HEIGHT * 4)

    def blend(self, x, y, color, opacity):
        index = (y * WIDTH + x) * 4
        for channel, value in enumerate(color):
            base = self.rgba[index + channel]
            self.rgba[index + channel] = round(base + (value - base) * opacity)

    def stroke(self, points, color, width=1.0, opacity=1.0):
        margin = width / 2 + 0.5
        coverage = {}
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            dx, dy = x1 - x0, y1 - y0
            length_squared = dx * dx + dy * dy
            if not length_squared:
                continue
            for y in range(max(0, math.floor(min(y0, y1) - margin)),
                           min(HEIGHT, math.ceil(max(y0, y1) + margin))):
                for x in range(max(0, math.floor(min(x0, x1) - margin)),
                               min(WIDTH, math.ceil(max(x0, x1) + margin))):
                    if x >= LABEL_LEFT and y < LABEL_BOTTOM:
                        continue
                    px, py = x + 0.5 - x0, y + 0.5 - y0
                    t = max(0, min(1, (px * dx + py * dy) / length_squared))
                    distance = math.hypot(px - dx * t, py - dy * t)
                    if distance < margin:
                        pixel = (x, y)
                        coverage[pixel] = max(coverage.get(pixel, 0), min(1, margin - distance))
        for (x, y), fraction in coverage.items():
            self.blend(x, y, color, fraction * opacity)

    def composite(self, left, top, size, rgba):
        for y in range(size):
            for x in range(size):
                index = (y * size + x) * 4
                alpha = rgba[index + 3]
                if alpha:
                    self.blend(left + x, top + y, rgba[index:index + 3], alpha / 255)


def atmosphere(canvas):
    """Lay a cool field and a single warm reflection along the tilted plane."""
    for y in range(HEIGHT):
        for x in range(WIDTH):
            tx = x - 920
            ty = y - 331
            halo = math.exp(-((tx / 385) ** 2 + (ty / 282) ** 2))
            ridge = math.exp(-((ty + 0.44 * tx) / 75) ** 2) * halo
            cool = halo * 0.68 + ridge * 0.32
            rx = x - 963
            ry = y - 494
            warm = math.exp(-((rx / 142) ** 2 + ((ry + 0.31 * rx) / 21) ** 2))
            reserve = min(1, max(0, (y - LABEL_BOTTOM + 30) / 106))
            reserve = 1 - (1 - reserve) * min(1, max(0, (x - 820) / 160))
            grain = (((x * 197 + y * 91) ^ (x * y * 79)) & 7) / 7 - 0.5
            index = (y * WIDTH + x) * 4
            canvas.rgba[index:index + 4] = (
                round(5 + reserve * (16 * cool + 69 * warm) + grain),
                round(17 + reserve * (37 * cool + 23 * warm) + grain),
                round(24 + reserve * (43 * cool + 5 * warm) + grain),
                255,
            )


def orbit(cx, cy, rx, ry, start, stop):
    """Project an elliptical orbit at an angle to the drafting plane."""
    tilt = math.radians(-24)
    cosine, sine = math.cos(tilt), math.sin(tilt)
    points = []
    for degrees in range(start, stop + 1, 2):
        angle = math.radians(degrees)
        u, v = rx * math.cos(angle), ry * math.sin(angle)
        points.append((cx + u * cosine - v * sine, cy + u * sine + v * cosine))
    return points


def draw_construction(canvas):
    rng = random.Random(753)
    for _ in range(160):
        x, y = rng.randrange(22, WIDTH - 22), rng.randrange(18, HEIGHT - 18)
        if x < 540 or (x >= LABEL_LEFT - 1 and y < LABEL_BOTTOM + 36):
            continue
        intensity = 0.08 + 0.36 * rng.random() ** 2
        canvas.blend(x, y, (139, 209, 209), intensity)
        if intensity > 0.40:
            canvas.blend(x + 1, y, (139, 209, 209), 0.13)
            canvas.blend(x, y + 1, (139, 209, 209), 0.13)

    def project(u, v):
        return 905 + u + 0.75 * v, 431 - 0.43 * u + 0.52 * v

    grid_color = (77, 150, 156)
    for u in range(-300, 331, 30):
        canvas.stroke([project(u, -140), project(u, 154)], grid_color,
                      opacity=0.20 if u % 90 == 0 else 0.10)
    for v in range(-140, 155, 21):
        canvas.stroke([project(-300, v), project(330, v)], grid_color,
                      opacity=0.18 if (v + 140) % 63 == 0 else 0.09)

    contour = (106, 181, 179)
    for rx, ry, arcs in (
        (346, 138, ((8, 78), (86, 150), (171, 206), (226, 298), (313, 351))),
        (382, 169, ((30, 83), (94, 148), (207, 248), (264, 340))),
    ):
        for start, stop in arcs:
            canvas.stroke(orbit(920, 332, rx, ry, start, stop), contour, opacity=0.27)

    # A diagonal datum line and pairs of perpendicular sighting ticks.
    canvas.stroke([(542, 496), (1239, 194)], (117, 205, 199), opacity=0.41)
    for x, y in ((612, 466), (1214, 205), (1091, 488), (688, 270), (1133, 370)):
        canvas.stroke([(x - 8, y + 3), (x + 8, y - 3)], contour, opacity=0.57)
        canvas.stroke([(x - 3, y - 8), (x + 3, y + 8)], contour, opacity=0.57)

    # The underlay's edge picks up the same warm reflection.
    canvas.stroke([(906, 512), (998, 483)], (232, 147, 93), opacity=0.38)
    canvas.stroke([(963, 506), (1016, 489)], (232, 147, 93), opacity=0.19)


def cubic(start, control1, control2, end):
    """Sample the cubic curves in the vector lettering."""
    points = []
    for step in range(1, 19):
        t = step / 18
        u = 1 - t
        points.append(tuple(
            u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d
            for a, b, c, d in zip(start, control1, control2, end)
        ))
    return points


def draw_wordmark(canvas):
    # Single-weight lettering with open counters and round shoulders.
    bowl = [(0, 0), (16, 0)]
    bowl += cubic((16, 0), (34, 0), (43, 9), (43, 24))
    bowl += cubic((43, 24), (43, 39), (34, 48), (16, 48))
    bowl += [(0, 48), (0, 0)]
    oval = [(23, 0)]
    oval += cubic((23, 0), (37, 0), (46, 10), (46, 24))
    oval += cubic((46, 24), (46, 38), (37, 48), (23, 48))
    oval += cubic((23, 48), (9, 48), (0, 38), (0, 24))
    oval += cubic((0, 24), (0, 10), (9, 0), (23, 0))
    shoulder = [(0, 0), (22, 0)]
    shoulder += cubic((22, 0), (45, 0), (45, 26), (22, 26))
    shoulder += [(0, 26)]
    glyphs = (
        (47, [[(0, 48), (0, 0), (23.5, 29), (47, 0), (47, 48)]]),
        (34, [[(34, 0), (0, 0), (0, 48), (34, 48)], [(0, 23), (29, 23)]]),
        (33, [[(0, 0), (0, 48), (33, 48)]]),
        (43, [bowl]),
        (46, [oval]),
        (42, [[(0, 48), (0, 0)], shoulder, [(20, 26), (42, 48)]]),
    )
    left, top, scale = 109, 276, 1.45
    for advance, paths in glyphs:
        for path in paths:
            canvas.stroke([(left + x * scale, top + y * scale) for x, y in path],
                          (225, 243, 240), width=7.5)
        left += (advance + 14) * scale
    canvas.stroke([(105, 239), (151, 239)], (95, 201, 186), width=2.0)
    canvas.stroke([(159, 239), (174, 239)], (95, 201, 186), width=2.0, opacity=0.34)


def splash_png():
    canvas = Canvas()
    atmosphere(canvas)
    draw_construction(canvas)
    icon_size = 400
    canvas.composite(727, LABEL_BOTTOM, icon_size, render(icon_size))
    draw_wordmark(canvas)
    return png_bytes(WIDTH, HEIGHT, canvas.rgba)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, metavar="PNG_PATH")
    args = parser.parse_args()
    try:
        args.output.write_bytes(splash_png())
    except OSError as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
