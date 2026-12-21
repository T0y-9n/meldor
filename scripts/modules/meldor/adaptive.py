# SPDX-License-Identifier: GPL-3.0-or-later
"""Select the lightest tested reduction that meets a screen-space budget."""

from collections.abc import Mapping
import json
import math

import bpy

from . import lod_views
from .bake_check import baked_normal_quality
from .mesh_lod import _discard, _hide_variant, _lod_source, _outline_pins, _surface
from .mesh_object import _reduced, mesh_report
from .normal_image import bake_object
from .surface_quality import map_quality


def _options(pixels, error_px, attempts, max_samples, texture, normal_deg, uv_px,
             map_error, bake_size, maps):
    for name, value, lower, upper in (
        ("pixels", pixels, 16, 1024), ("attempts", attempts, 1, 16),
        ("max_samples", max_samples, 64, 16_384),
    ):
        if type(value) is not int or not lower <= value <= upper:
            raise ValueError(f"{name} must be an integer in {lower}..{upper}")
    for name, value, lower, upper in (
        ("error_px", error_px, 0.001, 32), ("normal_deg", normal_deg, 0, 90),
        ("uv_px", uv_px, 0, 65_536), ("map_error", map_error, 0, 1),
    ):
        if type(value) not in (float, int) or not lower <= value <= upper:
            raise ValueError(f"{name} must be in {lower}..{upper}")
    if (not isinstance(texture, (tuple, list)) or len(texture) != 2
            or any(type(i) is not int or not 1 <= i <= 65_536 for i in texture)):
        raise ValueError("texture needs two integer sides of 1..65536 pixels")
    if bake_size is not None and (type(bake_size) is not int or not 16 <= bake_size <= 1024):
        raise ValueError("bake_size must be an integer in 16..1024")
    if maps is not None and (not isinstance(maps, Mapping) or any(
        key not in ("base_color", "roughness", "metallic", "ao")
        or not isinstance(img, bpy.types.Image) for key, img in maps.items()
    )):
        raise ValueError("Use one image per requested base_color, roughness, metallic or ao map")


def _uv_failure(mesh):
    layer = mesh.uv_layers.active
    if layer is None:
        return False
    # A mirrored island is valid. A zero-area triangle is never a UV sample.
    for face in mesh.loop_triangles:
        a, b, c = (layer.uv[i].vector for i in face.loops)
        area = (b.x-a.x)*(c.y-a.y) - (b.y-a.y)*(c.x-a.x)
        if not math.isfinite(area) or abs(area) <= 1e-14:
            return True
    return False


def _quality_stop(report, settings, has_uv, scale):
    if report["status"] == "unmeasurable" or any(
        "degenerate_triangles" in reason for reason in report["reasons"]
    ):
        return "surface_unmeasurable"
    for name in ("high_to_low", "low_to_high"):
        row = report[name]
        matched = row["matched_samples"]
        if (matched < 0.90 * row["requested_samples"] or "nearby_search_work_limit" in row["rejected"]
                or "no_surface_within_distance" in row["rejected"]):
            return "surface_coverage"
        if row["distance"]["max"] * scale > settings["error_px"]:
            return "surface_distance"
        normal = row["normal_angle_deg"]
        if not normal or normal["count"] != matched:
            return "normal_unmeasurable"
        if settings["bake_size"] is None and normal["p95"] > settings["normal_deg"]:
            return "normal_angle"
        if has_uv:
            drift = row["uv_px"]
            if not drift or drift["count"] < 0.90 * row["requested_samples"]:
                return "uv_coverage"
            if drift["p95"] > settings["uv_px"]:
                return "uv_drift"
        for key, stats in row["maps"].items():
            if stats["unavailable"] or not stats["error"] or stats["error"]["count"] != drift["count"]:
                return key + "_unmeasurable"
            if stats["error"]["max"] > settings["map_error"]:
                return key + "_error"
    return None


def _bake_stop(report, normal_deg):
    if (report["status"] == "unmeasurable" or report["measurement_rate"] < 0.90
            or report["triangle_issues"]["low"] or report["triangle_issues"]["high"]
            or any("work_limit" in code for code in report["reasons"])):
        return "bake_coverage"
    if report["angle_deg"]["p95"] > normal_deg:
        return "bake_angle"
    return None


def _extremes(vertices):
    # One anchor per side is enough even when a whole face shares an extreme.
    return {pick(range(len(vertices)), key=lambda i: vertices[i][axis])
            for axis in range(3) for pick in (min, max)}


def _fit(bounds, vertices, mm_per_unit, limit):
    # Both meshes use the same origin. Subtract before converting to mm so
    # that moving the pair far from the world origin cannot change the result.
    delta = [(a - low, b - high) for (low, high), (a, b) in
             zip(bounds, lod_views._bounds(vertices), strict=True)]
    size = [(b - a) * mm_per_unit for a, b in delta]
    center = [(a + b) * 0.5 * mm_per_unit for a, b in delta]
    return dict(size_delta_mm=size, center_delta_mm=center,
                passed=all(abs(x) <= limit for x in size + center))


def _measure(source, obj, original, reference, scale, settings, maps, images):
    meta = mesh_report(obj)
    count = meta["triangles"]
    kernel = meta["report"]
    current = dict(triangles=count, kernel_stop=kernel["stop"], views=None, quality=None, baked=None)
    if count >= len(original["f"]) or count < 4 or kernel["stop"] == "safety":
        return "no_safe_reduction", current
    reduced = _surface(obj, obj.matrix_world, source.matrix.translation)
    if len(reduced["f"]) != count or len(original["f"]) != meta["triangles_before"]:
        raise ValueError("Triangle count changed during conversion")
    if "fit_mm" in settings:
        current["fit"] = _fit(reference[0], reduced["v"], settings["mm_per_unit"], settings["fit_mm"])
        if not current["fit"]["passed"]:
            return "fit", current
    if _uv_failure(obj.data):
        return "uv_degenerate", current
    views = lod_views.compare_mesh_views(original, reduced, pixels=settings["pixels"],
                                         limit=settings["error_px"], reference=reference)
    current["views"] = views
    if not views["passed"]:
        return "silhouette", current
    samples = settings["max_samples"]
    quality = map_quality(source.obj, obj, maps=maps, texture=settings["texture"], max_samples=samples)
    current["quality"] = quality
    reason = _quality_stop(quality, settings, source.uvs is not None, scale)
    side = settings["bake_size"]
    if reason or side is None:
        return reason, current
    try:
        image = bake_object(source.obj, obj, context=source.ctx, width=side, height=side)
    except ValueError as exc:
        current["bake_error"] = str(exc)
        return "bake_failed", current
    images.append(image)
    report = baked_normal_quality(source.obj, obj, image, max_samples=samples)
    current["baked"] = report
    return _bake_stop(report, settings["normal_deg"]), current


def _remove_image(image):
    if image is not None:
        bpy.data.images.remove(image)


def _drop(objects, images, keep=None, image=None):
    for obj in tuple(objects):
        if obj != keep:
            objects.remove(obj)
            _discard(obj)
    for entry in tuple(images):
        if entry != image:
            images.remove(entry)
            _remove_image(entry)


def auto_reduce(obj, *, pixels=360, error_px=1.0, attempts=7, normal_deg=10.0,
                texture=(1024, 1024), uv_px=8.0, maps=None, map_error=0.04,
                bake_size=None, max_samples=2048, fit_mm=None, context=None):
    """Return the lightest tested mesh meeting the limits, hidden in place.

    pixels is the projected long side in each of six cardinal views. Screen
    outlines and sampled surface distances have a hard pixel limit. UV and
    normal limits use the 95th percentile, with at least 90 percent coverage.
    Pass explicit images to check maximum sample error in the unit UV tile.
    A bake_size requests a packed +Y normal map and checks reconstructed normals
    instead of grading uncorrected normals. Materials stay untouched.

    Set fit_mm to bound each world-axis size and bounding-box center delta in
    millimeters using the scene unit scale. Signed deltas are in Blender XYZ.

    Failed candidates are discarded. A failed search returns the trials and
    no mesh. A successful one includes object, image, quality, views and baked.
    This bounded search cannot guarantee a global minimum or cover every view.
    """
    _options(pixels, error_px, attempts, max_samples, texture, normal_deg, uv_px,
             map_error, bake_size, maps)
    if fit_mm is not None and (type(fit_mm) not in (int, float) or not 0 < fit_mm < math.inf):
        raise ValueError("fit_mm must be a finite positive number")
    source, original = _lod_source(obj, context or bpy.context)
    if (maps or bake_size is not None) and source.uvs is None:
        raise ValueError("The requested map checks need an active UV map")
    if _uv_failure(obj.data):
        raise ValueError("Repair collapsed source UV triangles first")
    settings = dict(pixels=pixels, error_px=error_px, normal_deg=normal_deg,
                    texture=tuple(texture), uv_px=uv_px, map_error=map_error, bake_size=bake_size,
                    max_samples=max_samples, max_attempts=attempts,
                    maps={k: img.name for k, img in (maps or {}).items()})
    anchors = set()
    if fit_mm is not None:
        settings.update(fit_mm=fit_mm, mm_per_unit=source.ctx.scene.unit_settings.scale_length * 1000.0)
        anchors = _extremes(original["v"])
    count = len(original["f"])
    if count <= 4:
        return dict(passed=False, stop="minimum_size", object=None, image=None, before=count,
                    triangles=None, trials=[], attempts=0, settings=settings)
    reference = lod_views._reference_views(original, pixels)
    scale = pixels / max(high - low for low, high in reference[0])
    # Each attempt starts at the source. Test one silhouette repair before
    # raising the face budget. Reuse the six source masks, never a prior mesh.
    low, high = 4, count - 1
    target = (low + high) // 2
    pins, extra_tried = anchors, False
    objects, images, trials = [], [], []
    best, accepted, packed = None, None, None
    try:
        for _ in range(attempts):
            if low > high:
                break
            ratio = (target + 0.25) / count
            candidate = _reduced(source, False, "Auto", dict(ratio=ratio, pins=sorted(pins)))
            objects.append(candidate)
            old_images = len(images)
            reason, current = _measure(source, candidate, original, reference, scale, settings, maps, images)
            views = current["views"]
            actual = current["triangles"]
            trial = dict(target=target, triangles=actual, pins=len(pins), passed=reason is None,
                         reason=reason, maximum_px=views["maximum_px"] if views else None,
                         kernel_stop=current["kernel_stop"])
            if "fit" in current:
                trial["fit"] = current["fit"]
            if current.get("bake_error"):
                trial["bake_error"] = current["bake_error"]
            trials.append(trial)
            if reason is None:
                if best is None or actual < best["triangles"]:
                    best, accepted = current, candidate
                    packed = images[-1] if len(images) > old_images else None
                high = min(target, actual) - 1
            elif (reason == "silhouette" and not extra_tried and len(trials) < attempts - 1
                  and actual <= target and count <= 8192):
                extra_tried = True
                outline = _outline_pins(original, views, pins, all_edges=True)
                if not 0 < len(outline) <= len(source.vertices) * ratio * 0.9:
                    outline = _outline_pins(original, views, pins)
                if outline:
                    pins = anchors | outline
                    _drop(objects, images, accepted, packed)
                    continue
                low = target + 1
            else:
                low = target + 1
            _drop(objects, images, accepted, packed)
            target = (low + high) // 2
            pins = anchors
        summary = dict(before=count, settings=settings, trials=trials, attempts=len(trials),
                       passed=best is not None, source=obj.name)
        if best is None:
            return dict(summary, stop=trials[-1]["reason"], triangles=trials[-1]["triangles"],
                        object=None, image=None, last=current)
        summary.update(best, stop="limits_met", normal_image=packed.name if packed else None)
        _hide_variant(source, accepted)
        accepted["meldor_auto"] = json.dumps(summary, allow_nan=False, separators=(",", ":"))
        return dict(summary, object=accepted, image=packed)
    except Exception:
        _drop(objects, images)
        raise
