# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure baked tangent-space normal errors. 焼いた接空間法線の誤差を計測します。"""

from collections import Counter
from dataclasses import dataclass
import json
from math import acos, degrees, dist, hypot, isfinite

from . import surface_quality as geo


__all__ = ["baked_normal_quality"]

_UV_EPS = 2e-7
_UV_WEIGHT_EPS = 2e-6
_UV_WORK_LIMIT = 262_144
_HIGH_TRIANGLE_LIMIT = 262_144
_LABELS = {
    "metadata_missing": ("Bake metadata missing; using the active UV map.",
                         "焼き付け情報がないためアクティブUVを使用しました。"),
    "metadata_invalid": ("Bake metadata is invalid or inconsistent with the image.",
                         "焼き付け情報が無効か、画像と一致しません。"),
    "metadata_object_mismatch": ("Object names differ from the bake metadata.",
                                 "焼き付け情報とオブジェクト名が異なります。"),
    "image_must_be_non_color": ("Use a Non-Color RGB normal image.", "色空間がNon-ColorのRGB法線画像を使ってください。"),
    "mesh_evaluation_failed": ("Evaluated mesh data could not be read.", "評価済みメッシュデータを読み取れませんでした。"),
    "image_read_failed": ("Normal image pixels could not be read.", "法線画像の画素を読み取れませんでした。"),
    "not_an_image": ("Expected an image data block.", "画像データブロックを指定してください。"),
    "requires_single_file_or_generated_image": ("Expected a single 2D image.", "単一タイルの2D画像を指定してください。"),
    "image_has_no_pixels": ("The image has no pixels.", "画像に画素がありません。"),
    "image_pixel_limit": ("The image exceeds the pixel limit.", "画像が画素数の上限を超えています。"),
    "invalid_image_pixel_layout": ("The image pixel layout is invalid.", "画像の画素形式が無効です。"),
    "image_requires_rgb": ("The normal image requires RGB channels.", "法線画像にはRGBが必要です。"),
    "not_a_mesh_object": ("Both inputs must be mesh objects.", "高面・低面ともにメッシュを指定してください。"),
    "not_in_object_mode_or_current_view_layer": ("Use mesh objects in Object Mode and the current view layer.",
                                                "現在のビューレイヤーのオブジェクトモードで測定してください。"),
    "unrealized_instances": ("Realize mesh instances before checking.", "計測前にメッシュのインスタンスを実体化してください。"),
    "unrealized_modifier_instances": ("Realize modifier instances before checking.",
                                      "計測前にモディファイアーのインスタンスを実体化してください。"),
    "different_evaluated_world_transforms_or_origins": ("The evaluated world transforms must match.",
                                                       "両モデルの評価後の原点と変換をそろえてください。"),
    "invalid_evaluated_world_transform": ("The evaluated transform is invalid.", "評価後の変換が無効です。"),
    "singular_evaluated_world_transform": ("The evaluated transform is singular.", "評価後の変換が特異です。"),
    "invalid_evaluated_position": ("An evaluated vertex position is invalid.", "評価後の頂点座標に無効な値があります。"),
    "no_evaluated_mesh": ("No evaluated mesh was available.", "評価済みメッシュを取得できませんでした。"),
    "no_evaluated_faces": ("The mesh has no evaluated faces.", "評価済みメッシュに面がありません。"),
    "evaluated_mesh_limit": ("The evaluated mesh exceeds the work limit.", "評価済みメッシュが処理上限を超えています。"),
    "no_non_degenerate_triangles": ("The mesh has no positive-area triangles.", "面積のある三角形がありません。"),
    "geometry_degenerate": ("A triangle has zero surface area.", "面の面積がゼロの三角形があります。"),
    "mesh_extent_too_small_for_bvh_precision": ("The mesh extent is too small at this coordinate scale.",
                                                "座標の大きさに対して形状が小さく、位置精度が足りません。"),
    "uv_map_unavailable": ("The target UV map is unavailable.", "焼き付け対象のUVマップを取得できません。"),
    "uv_nonfinite": ("A UV corner is nonfinite.", "UVの角に有限でない値があります。"),
    "uv_outside_tile": ("A UV triangle extends outside the 0–1 tile.", "0〜1タイルの外に出たUV三角形があります。"),
    "uv_degenerate": ("A UV triangle is collapsed or numerically unstable.", "つぶれたUV三角形か、精度の足りないUVがあります。"),
    "uv_overlap": ("More than one surface claims a UV point.", "UV上の同じ点に複数の面が重なっています。"),
    "uv_footprint_uncovered": ("UV geometry cannot verify all contributing texels.", "補間に使う画素の帰属をUVから確認できません。"),
    "uv_footprint_other_island": ("The bilinear footprint crosses a UV island boundary.", "画素補間が別のUV島にまたがっています。"),
    "uv_search_limit": ("The UV ownership search reached its work limit.", "UV上の面を探す処理が上限に達しました。"),
    "tangent_evaluation_failed": ("Blender could not calculate target tangents.", "低面モデルのタンジェントを計算できませんでした。"),
    "invalid_tangent_frame": ("The interpolated tangent frame or handedness is invalid.",
                              "補間したタンジェントフレームか手性が無効です。"),
    "no_surface_within_distance": ("There is no high surface within the distance limit.",
                                  "距離上限内に高面モデルの表面がありません。"),
    "surface_normals_disagree": ("The geometric normals disagree.", "両モデルの面の向きが大きく異なります。"),
    "unstable_barycentric_hit": ("The surface hit has unstable barycentric coordinates.",
                                "投影先の重心座標が不安定です。"),
    "hit_open_or_nonmanifold_edge": ("Projection hit an open or non-manifold edge.",
                                    "投影先が開いた辺か非多様体の辺です。"),
    "round_trip_position_or_normal_disagrees": ("Reverse projection disagrees in position or orientation.",
                                                "逆投影した位置か面の向きが一致しません。"),
    "round_trip_hit_a_different_sheet": ("Reverse projection hit a different sheet.",
                                       "逆投影が別の面に当たりました。"),
    "nearby_surface_ambiguous": ("Several nearby surfaces could match.", "近接面が複数あり、対応先を特定できません。"),
    "nearby_search_limit": ("The 3D correspondence search reached its work limit.", "3D上の対応面を探す処理が上限に達しました。"),
    "invalid_source_normal": ("The high mesh's interpolated corner normal is invalid.", "高面モデルの補間法線が無効です。"),
    "invalid_normal_pixel": ("The sampled RGB values cannot be decoded to a normal.", "画素のRGBから法線を復元できません。"),
}


@dataclass(slots=True)
class _Target:
    triangle: geo._Triangle
    edge_keys: tuple
    determinant: float
    tangents: tuple
    signs: tuple
    issue: str | None
    island: int
    index: int

    def uv_weights(self, point):
        a, b, c = self.triangle.uvs
        u, v = geo._sub(b, a), geo._sub(c, a)
        q = geo._sub(point, a)
        w1 = (q[0] * v[1] - q[1] * v[0]) / self.determinant
        w2 = (u[0] * q[1] - u[1] * q[0]) / self.determinant
        return 1 - w1 - w2, w1, w2


def _unit(vec):
    length = hypot(*vec)
    return tuple(value / length for value in vec) if isfinite(length) and length > 1e-8 else None


def _frame(target, weights, transform_sign):
    if (any(value is None for value in target.tangents)
            or not target.signs[0] or len(set(target.signs)) != 1):
        return None
    n = geo._normal(target.triangle, weights)
    if n is None:
        return None
    raw_tangent = _unit(geo._mix(target.tangents, weights))
    if raw_tangent is None:
        return None
    along_normal = geo._dot(raw_tangent, n)
    t = _unit(tuple(value - along_normal * normal for value, normal in zip(raw_tangent, n)))
    if t is None:
        return None
    sign = target.signs[0] * transform_sign
    b = tuple(sign * value for value in geo._cross(n, t))
    return t, b, n


def _uv_details(verts, uvs):
    if any(not all(isfinite(v) for v in uv) for uv in uvs):
        return "uv_nonfinite", 0.0, ()
    outside = any(not 0 <= v <= 1 for uv in uvs for v in uv)
    if outside and any(not geo._bounded(uv, geo._UV_LIMIT) for uv in uvs):
        return "uv_outside_tile", 0.0, ()
    ab, ac = geo._sub(uvs[1], uvs[0]), geo._sub(uvs[2], uvs[0])
    determinant = ab[0] * ac[1] - ab[1] * ac[0]
    longest = max(hypot(*ab), hypot(*ac), dist(uvs[1], uvs[2]))
    if abs(determinant) <= max(1e-20, longest * longest * 1e-8):
        return "uv_outside_tile" if outside else "uv_degenerate", 0.0, ()
    edges = tuple(tuple(sorted(((verts[a], uvs[a]), (verts[b], uvs[b]))))
                  for a, b in ((1, 2), (2, 0), (0, 1)))
    return "uv_outside_tile" if outside else None, determinant, edges


def _surface(evaluated, graph, linear, inverse_transpose, tree_type, *, target=False, uv_name=None):
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    if mesh is None:
        raise geo._CannotMeasure("no_evaluated_mesh")
    try:
        if not mesh.polygons:
            raise geo._CannotMeasure("no_evaluated_faces")
        loop_count = len(mesh.loops)
        triangles_expected = loop_count - 2 * len(mesh.polygons)
        if (len(mesh.vertices) > geo._MESH_LIMIT
                or triangles_expected > _HIGH_TRIANGLE_LIMIT
                or loop_count > (geo._MESH_LIMIT if target else 3 * _HIGH_TRIANGLE_LIMIT)):
            raise geo._CannotMeasure("evaluated_mesh_limit")
        mesh.calc_loop_triangles()
        tangent_failed = False
        uvs, tangents, signs = [], [], []
        if target:
            layer = mesh.uv_layers.get(uv_name) if uv_name is not None else mesh.uv_layers.active
            if layer is None or len(layer.uv) != loop_count:
                raise geo._CannotMeasure("uv_map_unavailable")
            uvs = [tuple(item.vector) for item in layer.uv]
            try:
                mesh.calc_tangents(uvmap=layer.name)
            except (RuntimeError, ValueError):
                tangent_failed = True
            if not tangent_failed:
                for loop in mesh.loops:
                    tangent = geo._multiply(linear, loop.tangent)
                    tangents.append(tangent if geo._bounded(tangent, geo._POSITION_LIMIT) else None)
                    hand = loop.bitangent_sign
                    signs.append(1 if abs(hand - 1) <= 1e-5 else -1 if abs(hand + 1) <= 1e-5 else 0)
        points = [geo._multiply(linear, vert.co) for vert in mesh.vertices]
        if any(not geo._bounded(point, geo._POSITION_LIMIT) for point in points):
            raise geo._CannotMeasure("invalid_evaluated_position")
        normals = [geo._multiply(inverse_transpose, item.vector) for item in mesh.corner_normals]
        normals = [v if any(v) and geo._bounded(v, geo._POSITION_LIMIT) else None for v in normals]
        if len(normals) != loop_count:
            normals = [None] * loop_count

        triangles, targets, issues = [], [], Counter()
        for face in mesh.loop_triangles:
            verts, corners = tuple(face.vertices), tuple(face.loops)
            p, q, r = (points[i] for i in verts)
            cross = geo._cross(geo._sub(q, p), geo._sub(r, p))
            area2 = hypot(*cross)
            if area2 == 0:
                issues["geometry_degenerate"] += 1
                continue
            uv = tuple(uvs[i] for i in corners) if target else None
            triangle = geo._Triangle(
                verts, (p, q, r), tuple(v / area2 for v in cross), area2,
                tuple(normals[i] for i in corners), uv, [None] * 3,
            )
            triangles.append(triangle)
            if target:
                issue, determinant, keys = _uv_details(verts, uv)
                if issue:
                    issues[issue] += 1
                index = len(targets)
                targets.append(_Target(triangle, keys, determinant,
                                       tuple(tangents[i] for i in corners) if not tangent_failed else (None,) * 3,
                                       tuple(signs[i] for i in corners) if not tangent_failed else (0,) * 3,
                                       issue, index, index))
        if not triangles:
            raise geo._CannotMeasure("no_non_degenerate_triangles")

        if not target:
            geo._mark_edges(triangles)
        tree = tree_type.FromPolygons(points, [tri.vertices for tri in triangles], all_triangles=True)
        used = {i for tri in triangles for i in tri.vertices}
        bounds = tuple(tuple(bound(points[i][axis] for i in used) for axis in range(3))
                       for bound in (min, max))
        surface = geo._Surface(triangles, tree, bounds, issues["geometry_degenerate"], target)
        return surface, targets, issues, tangent_failed
    finally:
        evaluated.to_mesh_clear()


class _UvIndex:
    def __init__(self, targets, tree_type):
        self.faces = [face for face in targets if face.determinant != 0]
        self.remaining = _UV_WORK_LIMIT
        self.cache = {}
        points, polygons, edges = [], [], {}
        parent = {face.index: face.index for face in self.faces}

        def root(face):
            while parent[face] != face:
                parent[face] = parent[parent[face]]
                face = parent[face]
            return face

        for face in self.faces:
            start = len(points)
            points.extend((u, v, 0.0) for u, v in face.triangle.uvs)
            polygons.append((start, start + 1, start + 2))
            if face.issue:
                continue
            for edge in face.edge_keys:
                other = edges.setdefault(edge, face.index)
                parent[root(face.index)] = root(other)
        for face in self.faces:
            face.island = root(face.index)
        self.tree = tree_type.FromPolygons(points, polygons, all_triangles=True) if polygons else None

    def _owners(self, uv):
        if self.remaining <= 0:
            return "uv_search_limit", ()
        hits = self.tree.find_nearest_range((*uv, 0.0), _UV_EPS) if self.tree is not None else ()
        self.remaining -= max(1, len(hits))
        if self.remaining < 0:
            return "uv_search_limit", ()
        owners = []
        for _, _, index, _ in hits:
            face = self.faces[index]
            weights = face.uv_weights(uv)
            if min(weights) >= -_UV_WEIGHT_EPS:
                owners.append((face, weights))

        if len(owners) == 1 and min(owners[0][1]) > _UV_WEIGHT_EPS:
            face = owners[0][0]
            return face.issue, (face,)
        if len(owners) == 2:
            (a, wa), (b, wb) = owners
            ea = [i for i, w in enumerate(wa) if w <= _UV_WEIGHT_EPS]
            eb = [i for i, w in enumerate(wb) if w <= _UV_WEIGHT_EPS]
            if (not a.issue and not b.issue and len(ea) == len(eb) == 1
                    and a.edge_keys[ea[0]] == b.edge_keys[eb[0]]
                    and a.uv_weights(b.triangle.uvs[eb[0]])[ea[0]] < -_UV_WEIGHT_EPS):
                return None, (a, b)
        return ("uv_overlap" if len(owners) >= 2 else "uv_footprint_uncovered"), ()

    def sample_issue(self, uv, target):
        issue, owners = self._owners(uv)
        if issue:
            return issue
        if all(owner.index != target.index for owner in owners):
            return "uv_footprint_other_island"
        return None

    def texel_issue(self, x, y, width, height, island):
        key = x, y
        if key not in self.cache:
            self.cache[key] = self._owners(((x + 0.5) / width, (y + 0.5) / height))
        issue, owners = self.cache[key]
        if issue:
            return issue
        return "uv_footprint_other_island" if owners[0].island != island else None


def _baked_normal(data, uv, target, uv_index):
    pixels, width, height, stride = data
    x = min(width - 1, max(0.0, uv[0] * width - 0.5))
    y = min(height - 1, max(0.0, uv[1] * height - 0.5))
    x0, y0 = int(x), int(y)
    x1, y1 = min(x0 + 1, width - 1), min(y0 + 1, height - 1)
    dx, dy = x - x0, y - y0
    normal = [0.0] * 3
    for px, py, weight in (
        (x0, y0, (1 - dx) * (1 - dy)), (x1, y0, dx * (1 - dy)),
        (x0, y1, (1 - dx) * dy), (x1, y1, dx * dy),
    ):
        if weight <= 1e-12:
            continue
        issue = uv_index.texel_issue(px, py, width, height, target.island)
        if issue:
            return issue, None
        offset = (py * width + px) * stride
        for i in range(3):
            component = pixels[offset + i]
            if not isfinite(component) or not 0 <= component <= 1:
                return "invalid_normal_pixel", None
            normal[i] += weight * (2 * component - 1)
    direction = _unit(normal)
    return (None, direction) if direction is not None else ("invalid_normal_pixel", None)


def _bake_image(bpy, high, low, image):
    if not isinstance(image, bpy.types.Image):
        raise geo._CannotMeasure("not_an_image")
    color = image.colorspace_settings
    if not getattr(color, "is_data", False) and color.name != "Non-Color":
        raise geo._CannotMeasure("image_must_be_non_color")
    try:
        data = geo._image_pixels(image, bpy.types.Image, 3, copy=True)
    except geo._CannotMeasure as exc:
        if str(exc) == "base_color_requires_rgb_channels":
            raise geo._CannotMeasure("image_requires_rgb") from exc
        raise
    metadata = image.get("meldor_bake")
    if metadata is None:
        return data, None, None, ["metadata_missing"]
    try:
        if not isinstance(metadata, str) or len(metadata) > 16_384:
            raise ValueError
        record = json.loads(metadata)
        uv = record["uv"]
        distance = record.get("max_distance")
        if ((record["width"], record["height"]) != data[1:3] or not isinstance(uv, str) or not uv
                or distance is not None and (type(distance) not in (int, float)
                                             or not isfinite(distance) or distance < 0)):
            raise ValueError
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise geo._CannotMeasure("metadata_invalid") from exc
    warnings = []
    if record.get("source") != high.name or record.get("target") != low.name:
        warnings.append("metadata_object_mismatch")
    return data, uv, distance, warnings


def _report(result, reasons):
    result["reasons"] = list(dict.fromkeys(reasons))
    result["messages"] = {
        locale: {code: _LABELS.get(code.split(":")[-1], (code, code))[i] for code in result["reasons"]}
        for i, locale in enumerate(("en", "ja"))
    }
    if result["measured_samples"]:
        result["status"] = "partial" if result["reasons"] else "measured"
    return result


def baked_normal_quality(high, low, image, *, max_samples=2048):
    """Measure low-to-high normal error in degrees for one linear +Y normal map.

    Use two current-view-layer mesh objects in Object Mode with the same
    evaluated transform. The baked UV layer comes from the image metadata.
    Without metadata the active UV layer is used and the report is partial.
    Reconstruct normals from the evaluated corner tangent, split normal,
    bitangent sign and a clamped bilinear RGB sample from the 0–1 tile. Compare with the
    high mesh's interpolated split normal after a checked round-trip projection.

    Results contain RMS, maximum and p95 in angle_deg, measured_samples /
    requested_samples as measurement_rate, and counts of UV, frame, sampling
    and projection failures. Compare both errors and measurement rate. The
    checker infers support from the current UVs and uses no bake coverage mask.
    Sampled results cannot guarantee the original image provenance or all texels.

    同じ評価後の変換を持つ高面・低面モデルを指定します。角タンジェント、
    分割法線、手性と画像の線形RGBから法線を復元し、高面側と角度で比較します。
    measurement_rate は試行点に占める計測点の割合です。除外件数と併せて確認できます。
    画素の帰属は評価時のUVから推定します。焼き付け時の画素マスクは使いません。
    """
    if type(max_samples) is not int or not 1 <= max_samples <= 16_384:
        raise ValueError("max_samples must be 1–16384 / max_samples は1〜16384です。")

    import bpy
    from mathutils.bvhtree import BVHTree

    result = {
        "status": "unmeasurable", "requested_samples": max_samples, "measured_samples": 0,
        "measurement_rate": 0.0, "distance_limit": None, "angle_deg": None,
        "triangle_issues": {"high": {}, "low": {}}, "rejected": {}, "projection_rejected": {},
    }
    phase = ""
    try:
        graph, high_eval, low_eval, linear, normal_matrix = geo._eval_inputs(bpy, high, low)
        phase = "image:"
        data, uv_name, bake_limit, reasons = _bake_image(bpy, high, low, image)
        phase = "high:"
        top, _, _, _ = _surface(high_eval, graph, linear, normal_matrix, BVHTree)
        phase = "low:"
        base, targets, issues, tangent_failed = _surface(
            low_eval, graph, linear, normal_matrix, BVHTree, target=True, uv_name=uv_name,
        )
    except geo._CannotMeasure as exc:
        return _report(result, [phase + str(exc)])
    except (RuntimeError, ValueError, ReferenceError, TypeError, OverflowError):
        failure = "image_read_failed" if phase == "image:" else "mesh_evaluation_failed"
        return _report(result, [phase + failure])

    if top.degenerate:
        result["triangle_issues"]["high"]["geometry_degenerate"] = top.degenerate
        reasons.append("high:geometry_degenerate")
    result["triangle_issues"]["low"] = dict(issues)
    reasons.extend(f"low:{issue}" for issue in issues)
    if tangent_failed:
        reasons.append("low:tangent_evaluation_failed")

    lower = tuple(map(min, top.bounds[0], base.bounds[0]))
    upper = tuple(map(max, top.bounds[1], base.bounds[1]))
    diagonal = dist(lower, upper)
    epsilon = max(diagonal * 1e-6, max(abs(v) for v in (*lower, *upper)) * 3e-7)
    if epsilon >= diagonal * 0.02:
        return _report(result, [*reasons, "mesh_extent_too_small_for_bvh_precision"])
    limit = min(diagonal * 0.02, bake_limit) if bake_limit is not None else diagonal * 0.02
    result["distance_limit"] = limit
    handedness = -1 if geo._dot(linear[0], geo._cross(linear[1], linear[2])) < 0 else 1
    uv_index = _UvIndex(targets, BVHTree)
    target_by_triangle = {id(target.triangle): target for target in targets}
    rejected, projection, angles = Counter(), Counter(), []
    nearby_work = 0
    for triangle, weights in geo._samples(base.triangles, max_samples):
        target = target_by_triangle[id(triangle)]
        if target.issue:
            rejected[target.issue] += 1
            continue
        frame = _frame(target, weights, handedness)
        if frame is None:
            rejected["invalid_tangent_frame"] += 1
            continue

        # Include the position-resolution allowance at an exact/zero bake limit.
        problem, hit = geo._correspond(base, top, triangle, weights, max(limit, epsilon), epsilon)
        if problem:
            projection[problem] += 1
            continue
        point, other, projected, _ = hit
        if nearby_work >= geo._NEARBY_LIMIT:
            projection["nearby_search_limit"] += 1
            continue
        nearby = top.tree.find_nearest_range(point, epsilon)
        nearby_work += max(1, len(nearby))
        if nearby_work > geo._NEARBY_LIMIT:
            projection["nearby_search_limit"] += 1
            continue
        if geo._nearby_ambiguous(nearby, other, top, triangle.normal):
            projection["nearby_surface_ambiguous"] += 1
            continue
        expected = geo._normal(other, projected)
        if expected is None:
            rejected["invalid_source_normal"] += 1
            continue

        uv = geo._mix(triangle.uvs, weights)
        issue = uv_index.sample_issue(uv, target)
        if issue:
            rejected[issue] += 1
            continue
        issue, local_normal = _baked_normal(data, uv, target, uv_index)
        if issue:
            rejected[issue] += 1
            continue
        restored = _unit(geo._mix(frame, local_normal))
        if restored is None:
            rejected["invalid_normal_pixel"] += 1
            continue
        angles.append(degrees(acos(max(-1.0, min(1.0, geo._dot(expected, restored))))))

    result.update(
        measured_samples=len(angles), measurement_rate=len(angles) / max_samples,
        angle_deg=geo._stats(angles), rejected=dict(rejected), projection_rejected=dict(projection),
    )
    return _report(result, [*reasons, *rejected, *projection])
