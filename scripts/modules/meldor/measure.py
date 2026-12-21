# SPDX-License-Identifier: GPL-3.0-or-later
"""Check actual world-space vertices independently of the mesh generator.

宇宙ステーションの実際の頂点をワールド座標で測り、設計と照合します。
"""

import math

from .features import cap_center, support_datum, tube_caps, world


def point(scene, ref):
    name, idx = ref
    return world(
        scene, name, scene["meshes"][scene["instances"][name]["mesh"]]["v"][idx]
    )


def measure_station(scene, s):
    """World assembly checks. Measurement references are contours and connector seats."""

    def measure(part, kind, value, target=0):
        scene["checks"].append(
            {
                "part": part,
                "kind": kind,
                "observed": value,
                "target": target,
                "unit": "m",
            }
        )

    ox, oy, oz = s["origin"]
    k = s["scale"]
    zscale = k * s["height"]
    rscale = k * s["radius"]
    thickness = k * s["thickness"]
    gap = k * s["seam"]
    radius_error = []
    seams = []
    mount_offsets = []
    sockets = []
    embeds = []
    shifts = []
    for i, (z0, z1, low, high, n, _) in enumerate(s["levels"]):
        prefix = "L" + str(i + 1) + "_"
        tag = prefix + "Armor"
        h = (z1 - z0) * zscale
        plate = scene["meshes"][tag]["v"]
        rim = []
        for j in range(3):
            name = f"{tag}.{j}"
            angle = scene["instances"][name]["angle"]
            # Select the outside of the bevel by its radius, not its vertex IDs.
            lip = [
                (math.atan2(y, x), ii)
                for ii, (x, y, z) in enumerate(plate)
                if abs(z) < 1e-7 and math.hypot(x, y) > low * rscale - thickness * 0.5
            ]
            lip.sort()
            a, b, c = [
                point(scene, (name, lip[ii][1])) for ii in [0, len(lip) // 2, -1]
            ]
            x1, y1 = b[0] - a[0], b[1] - a[1]
            x2, y2 = c[0] - a[0], c[1] - a[1]
            det = 2 * (x1 * y2 - x2 * y1)
            if abs(det) < 1e-10:
                raise ValueError("underspecified rim " + name)
            r1 = x1 * x1 + y1 * y1
            r2 = x2 * x2 + y2 * y2
            cx = a[0] + (r1 * y2 - r2 * y1) / det
            cy = a[1] + (r2 * x1 - r1 * x2) / det
            residual = (cx - ox, cy - oy, a[2] - oz - z0 * zscale)
            for axis, value in zip("xyz", residual):
                measure(name, "mount_" + axis, value)
            mount_offsets.append(math.hypot(*residual))
            # An end bevel can only reduce the permitted outer radius.
            protrusion = 0
            angles = []
            for index in range(len(plate)):
                x, y, z = point(scene, (name, index))
                x -= ox
                y -= oy
                z -= oz + z0 * zscale
                max_radius = (low + (high - low) * (z / h)) * rscale
                protrusion = max(protrusion, math.hypot(x, y) - max_radius, -z, z - h)
                if abs(z - residual[2]) < 1e-7:
                    angles.append(math.remainder(math.atan2(y, x) - angle, math.tau))
            if not angles:
                raise ValueError("no lower edge " + name)
            rim.append((angle + min(angles), angle + max(angles)))
            measure(name, "armor_outside", protrusion)
            radius_error.append(protrusion)
        outer = max(math.hypot(x, y) for x, y, z in plate if abs(z) < 1e-7)
        for j in range(3):
            width = math.remainder(rim[(j + 1) % 3][0] - rim[j][1], math.tau) * outer
            measure(f"{tag}.{j}", "installed_seam", width, gap)
            seams.append(width)
        if not n or i == len(s["levels"]) - 1:
            continue
        pitch = math.tau / n
        base = math.radians(s["phase"]) + 0.25 * pitch
        next_z = s["levels"][i + 1][0]
        spar = scene["meshes"][prefix + "Post"]["v"]
        side = min(
            max(abs(y) for x, y, z in spar if z == h0) for h0 in {p[2] for p in spar}
        )
        for j in range(n):
            post = prefix + "Post." + str(j)
            bottom = support_datum(scene, post)
            top = support_datum(scene, post, upper=True)
            for tip, depth, which in [
                (bottom, oz + z1 * zscale - bottom[2], "bottom"),
                (top, top[2] - oz - next_z * zscale, "top"),
            ]:
                dx, dy = tip[0] - ox, tip[1] - oy
                shift = math.remainder(
                    math.atan2(dy, dx) - base - j * pitch, math.tau
                ) * math.hypot(dx, dy)
                measure(post, "seat_" + which, depth, 0.22 * thickness)
                measure(post, "axis_" + which, shift)
                embeds.append(depth)
                shifts.append(abs(shift))
            # Seating is measured in the local frame of the receiving post, not
            # from whether the pipe happens to hit any surface in the assembly.
            obj = scene["instances"][post]
            a = obj["angle"]
            for lane in ["Supply", "Return"]:
                for piece, end, sign in [(j, "in", 1), ((j - 1) % n, "out", -1)]:
                    pipe = prefix + lane + "." + str(piece)
                    tag = scene["instances"][pipe]["mesh"]
                    ids = tube_caps(scene["meshes"][tag])[end]
                    x, y, z = cap_center(scene, pipe, ids)
                    local_y = (y - obj["position"][1]) * math.cos(a) - (
                        x - obj["position"][0]
                    ) * math.sin(a)
                    inset = side - sign * local_y
                    radius = math.dist(point(scene, (pipe, ids[0])), (x, y, z))
                    # Insufficient contact and fully buried ends both fail.
                    measure(
                        pipe,
                        "joint_depth_error",
                        max(0, 0.5 * radius - inset, inset - 0.9 * radius),
                    )
                    sockets.append(inset)
    return {
        "panels": len(seams),
        "min_gap_m": min(seams),
        "max_gap_m": max(seams),
        "max_protrusion_m": max(radius_error),
        "max_off_axis_m": max(mount_offsets),
        "supports": len(shifts) // 2,
        "worst_lateral_error_m": max(shifts, default=None),
        "min_seat_m": min(embeds, default=None),
        "ends": len(sockets),
        "min_insertion_m": min(sockets, default=None),
        "max_insertion_m": max(sockets, default=None),
    }
