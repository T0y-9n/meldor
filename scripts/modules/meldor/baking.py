# SPDX-License-Identifier: GPL-3.0-or-later
"""Array-based texture baking and UV band placement."""

from array import array
from io import StringIO
import math
from struct import Struct, pack

from .dispatch import query
from .modeler import number

__all__ = ["bake_texture", "fit_bake_band"]

_MAX_REQUEST = 32 * 1024 * 1024 - 1
_MAX_RESPONSE = 96 * 1024 * 1024
_MAX_ITEMS = 65_536
_MAX_SIDE = 2048
_MAX_PIXELS = 1_048_576
_MAX_COORD = 1_000_000
_BATCH = 128
_PIXEL = Struct(">ddddBI")
_FRAME = Struct(">7d")
_REPORT = Struct(">3d")
_UV = Struct(">2d")

_KINDS = {"normal": 0, "ao": 1, "color": 2}
_MARGIN_KINDS = {"extend": 0, "adjacent": 1}
_STATUSES = {0: "done", 1: "partial", 3: "unchecked"}
_OVERLAP = ("none", "found", "unknown")
_MESH_KEYS = ("positions", "faces", "uvs", "normals", "flat", "colors")
_DEFAULTS = {
    "uv_set": 0,
    "extrusion": 0.0,
    "max_distance": 0.0,
    "margin": 16,
    "margin_kind": "extend",
    "ao_samples": 64,
    "ao_distance": 10.0,
    "seed": 0,
    "normalize_color": False,
    "repeat_offsets": (),
    "wrap_u": False,
    "flip_green": False,
    "overlap_work": 2_000_000,
}
_TEXTURE_ERRORS = {
    1: "invalid settings",
    2: "invalid counts, UV set, or cage topology",
    3: "invalid coordinate",
    4: "invalid face",
    5: "pixel or calculation limit exceeded",
    6: "high mesh needs corner colors",
}
_BAND_ERRORS = {
    1: "invalid band bounds",
    2: "invalid or repeated face selection, or missing UV set",
    3: "the selected faces have no usable area or band height",
    4: "invalid face",
    5: "invalid position",
}


def _seq(values, name, minimum, maximum):
    if type(values) not in (tuple, list) or not minimum <= len(values) <= maximum:
        raise ValueError(f"{name} must contain {minimum} to {maximum} entries")
    return values


def _int(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def _real(value, name, minimum=-_MAX_COORD, maximum=_MAX_COORD):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a finite number from {minimum} to {maximum}")
    return pack(">d", number(value)).hex()


def _flag(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be a bool")
    return int(value)


def _choice(value, name, choices):
    if type(value) is not str or value not in choices:
        raise ValueError(f"{name} must be one of {', '.join(choices)}")
    return choices[value]


class _Mesh:
    def __init__(self, data, name):
        if type(data) is not dict or any(type(key) is not str or key not in _MESH_KEYS for key in data):
            raise ValueError(f"{name} must be a mesh dict with supported keys")
        self.name = name
        self.positions = _seq(data.get("positions"), f"{name}.positions", 3, _MAX_ITEMS)
        self.faces = _seq(data.get("faces"), f"{name}.faces", 1, _MAX_ITEMS // 3)
        self.corners = 0
        face_name = f"{name}.face"
        for face in self.faces:
            self.corners += len(_seq(face, face_name, 3, 32))
            if self.corners > _MAX_ITEMS:
                raise ValueError(f"{name} exceeds the corner limit")
        self.uvs = _seq(data.get("uvs", ()), f"{name}.uvs", 0, 4)
        for uv in self.uvs:
            _seq(uv, f"{name}.uvs set", self.corners, self.corners)
        self.normals = _seq(data.get("normals", ()), f"{name}.normals", 0, self.corners)
        self.flat = _seq(data.get("flat", ()), f"{name}.flat", 0, len(self.faces))
        self.colors = _seq(data.get("colors", ()), f"{name}.colors", 0, self.corners)
        if ((self.normals and len(self.normals) != self.corners)
                or (self.colors and len(self.colors) != self.corners)
                or (self.flat and len(self.flat) != len(self.faces))):
            raise ValueError(f"{name} has the wrong number of corner or face attributes")
        real_count = (3 * len(self.positions) + 2 * len(self.uvs) * self.corners
                      + 3 * len(self.normals) + 4 * len(self.colors))
        # Token lengths including separators. Use a bound before writing any mesh.
        self.wire_size = 64 + 17 * real_count + 6 * self.corners + 3 * len(self.faces) + 2 * len(self.flat)

    def write(self, write):
        _write_fields(write, (len(self.positions), len(self.faces), self.corners, len(self.uvs),
                              int(bool(self.normals)), int(bool(self.flat)), int(bool(self.colors))))
        _write_vectors(write, self.positions, 3, f"{self.name}.positions")
        top = len(self.positions) - 1
        face_name = f"{self.name}.face index"
        for face in self.faces:
            indices = [_int(index, face_name, 0, top) for index in face]
            if len(set(indices)) != len(indices):
                raise ValueError(f"{self.name} has a face with a repeated vertex")
            _write_fields(write, (len(indices), *indices))
        for uv in self.uvs:
            _write_vectors(write, uv, 2, f"{self.name}.uvs")
        _write_vectors(write, self.normals, 3, f"{self.name}.normals")
        flat_name = f"{self.name}.flat"
        for flat in self.flat:
            write(" 1" if _flag(flat, flat_name) else " 0")
        _write_vectors(write, self.colors, 4, f"{self.name}.colors")


def _write_fields(write, fields):
    write(" " + " ".join(map(str, fields)))


def _write_vectors(write, rows, dimensions, name):
    for row in rows:
        _write_fields(write, (_real(v, name) for v in _seq(row, name, dimensions, dimensions)))


def _command(operation, head, meshes, *, offsets=(), faces=()):
    # Includes the command, headers and per-item separators.
    upper = 1024 + sum(mesh.wire_size for mesh in meshes) + 51 * len(offsets) + 6 * len(faces)
    if upper > _MAX_REQUEST:
        raise ValueError("bake request exceeds the byte limit")
    with StringIO() as out:
        out.write(f"baketex {operation}")
        _write_fields(out.write, head)
        _write_vectors(out.write, offsets, 3, "repeat_offsets")
        for mesh in meshes:
            mesh.write(out.write)
        if faces:
            _write_fields(out.write, (len(faces),))
            top = len(meshes[0].faces) - 1
            chosen = set()
            for face in faces:
                face = _int(face, "band face", 0, top)
                if face in chosen:
                    raise ValueError("band face selection contains a repeated face")
                chosen.add(face)
                _write_fields(out.write, (face,))
        return out.getvalue()


def _out_int(text):
    if len(text) > 9 or (text != "-1" and (not text.isascii() or not text.isdecimal())):
        raise RuntimeError("invalid integer in bake response")
    return int(text)


def _hex(text, size):
    if len(text) != 2 * size:
        raise RuntimeError("invalid binary record size in bake response")
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise RuntimeError("invalid hex in bake response") from exc
    if len(data) != size:
        raise RuntimeError("invalid binary record size in bake response")
    return data


def _unpack(codec, text):
    values = codec.unpack(_hex(text, codec.size))
    if not all(map(math.isfinite, values)):
        raise RuntimeError("nonfinite real in bake response")
    return values


class _Reply:
    def __init__(self, response):
        if not isinstance(response, str) or not 0 < len(response) <= _MAX_RESPONSE:
            raise RuntimeError("missing or oversized bake response")
        self.response = response
        self.start = 0

    def read(self, tag, size=256):
        first = self.start == 0
        end = self.response.find("\n", self.start)
        if end < 0:
            end = len(self.response)
        if not 0 < end - self.start <= size:
            raise RuntimeError("missing or oversized record in bake response")
        line = self.response[self.start:end]
        self.start = min(end + 1, len(self.response))
        word, _, payload = line.partition(" ")
        if word == "rejected" and first:
            fields = payload.split()
            if len(fields) == 1:
                if fields[0] in ("nonfinite_result", "result_shape"):
                    raise RuntimeError(f"invalid engine result ({fields[0]})")
                raise ValueError(f"bake request rejected ({fields[0]})")
            if len(fields) == 3 and fields[0] in ("texture", "band"):
                codes = _TEXTURE_ERRORS if fields[0] == "texture" else _BAND_ERRORS
                reason = codes.get(_out_int(fields[1]))
                bad = _out_int(fields[2])
                if reason is not None:
                    where = f" at index {bad}" if bad >= 0 else ""
                    raise ValueError(f"{fields[0]} request rejected ({reason}{where})")
            raise RuntimeError("invalid rejection in bake response")
        if word != tag:
            raise RuntimeError(f"expected {tag} record in bake response")
        return payload

    def end(self):
        if self.start != len(self.response):
            raise RuntimeError("unexpected extra bake records")


def _read_report(reply, status, mask, mask_counts, low, has_cage):
    fields = reply.read("report").split()
    if len(fields) != 13:
        raise RuntimeError("invalid bake report")
    covered, hit, missed, first, back, margin, across, overlap, outside, cage, collapsed, bad_face = map(_out_int, fields[:12])
    max_distance, color_scale, ao_mean = _unpack(_REPORT, fields[12])
    if (not 0 <= missed <= covered <= len(mask) or covered != hit + missed
            or hit != mask_counts[1] or margin != mask_counts[2]
            or not 0 <= back <= hit or not 0 <= across <= margin
            or not 0 <= overlap < len(_OVERLAP)
            or not 0 <= collapsed <= low.corners - 2 * len(low.faces)
            or (bad_face != -1 if not collapsed else not 0 <= bad_face < len(low.faces))
            or not 0 <= outside <= low.corners - 2 * len(low.faces)
            or not 0 <= cage <= (low.corners if has_cage else 0)
            or max_distance < 0 or color_scale < 1 or not 0 <= ao_mean <= 1
            or status != (1 if covered == 0 or missed or collapsed else 3 if overlap == 2 else 0)):
        raise RuntimeError("inconsistent bake report")
    if ((missed == 0 and first != -1)
            or (missed and (not 0 <= first < len(mask) or mask[first] == 1))):
        raise RuntimeError("invalid first miss in bake report")
    return dict(covered=covered, hit=hit, missed=missed, first_miss=None if first == -1 else first,
                backfaces=back, margin_filled=margin, margin_across=across, overlap=_OVERLAP[overlap],
                uv_collapsed=collapsed, first_collapsed_face=None if bad_face == -1 else bad_face,
                outside=outside, cage_inside=cage, max_hit_distance=max_distance,
                color_scale=color_scale, ao_mean=ao_mean)


def _read_texture(response, kind, width, height, low, has_cage):
    reply = _Reply(response)
    fields = reply.read("texture").split()
    if len(fields) != 4:
        raise RuntimeError("invalid bake response header")
    status, w, h, frames = map(_out_int, fields)
    expected_frames = low.corners if kind == "normal" else 0
    if status not in _STATUSES or (w, h, frames) != (width, height, expected_frames):
        raise RuntimeError("unexpected bake dimensions, status, or frame count")
    n = w * h
    pixels = array("f")
    face = array("i")
    mask = bytearray()
    mask_counts = [0, 0, 0]
    nf = len(low.faces)
    for start in range(0, n, _BATCH):
        count = min(n - start, _BATCH)
        size = _PIXEL.size * count
        data = _hex(reply.read("p", 2 + 2 * size), size)
        for r, g, b, a, use, owner in _PIXEL.iter_unpack(data):
            if use > 2 or (use == 1 and owner >= nf) or (use != 1 and owner != 0xFFFFFFFF):
                raise RuntimeError("invalid pixel mask or face in bake response")
            rgba = (r, g, b, a)
            if not all(math.isfinite(v) and abs(v) <= 3.4028234663852886e38 for v in rgba):
                raise RuntimeError("invalid RGBA value in bake response")
            pixels.extend(rgba)
            mask.append(use)
            mask_counts[use] += 1
            face.append(-1 if owner == 0xFFFFFFFF else owner)
    tangents = []
    corner_normals = []
    for _ in range(frames):
        values = _unpack(_FRAME, reply.read("f"))
        if values[3] not in (-1.0, 1.0):
            raise RuntimeError("invalid tangent sign in bake response")
        tangents.append(values[:4])
        corner_normals.append(values[4:])
    report = _read_report(reply, status, mask, mask_counts, low, has_cage)
    reply.end()
    return dict(status=_STATUSES[status], kind=kind, width=w, height=h, pixels=pixels,
                mask=bytes(mask), face=face, tangents=tangents, corner_normals=corner_normals,
                report=report)


def bake_texture(low, high, *, kind="normal", width=512, height=512, cage=None, **options):
    """Bake high onto low. Return RGBA, coverage, face ownership and diagnostics.

    UVs are sets of flat corner arrays in face order. Colors are per-corner
    RGBA. The image starts at v=0. Face indices are -1 outside baked pixels.
    Collapsed UVs and empty or missed coverage are partial. UV overlap is reported separately.
    Invalid input raises ValueError.
    """
    mode = _choice(kind, "kind", _KINDS)
    width = _int(width, "width", 1, _MAX_SIDE)
    height = _int(height, "height", 1, _MAX_SIDE)
    if width * height > _MAX_PIXELS:
        raise ValueError("bake image exceeds the pixel limit")
    if any(key not in _DEFAULTS for key in options):
        raise ValueError("unknown bake option")
    opts = {**_DEFAULTS, **options}
    uv_set = _int(opts["uv_set"], "uv_set", 0, 3)
    ao_distance = _real(opts["ao_distance"], "ao_distance", 0)
    if opts["ao_distance"] == 0:
        raise ValueError("ao_distance must be positive")
    offsets = _seq(opts["repeat_offsets"], "repeat_offsets", 0, 64)
    head = (mode, width, height, uv_set, _real(opts["extrusion"], "extrusion", 0),
            _real(opts["max_distance"], "max_distance", 0), _int(opts["margin"], "margin", 0, 64),
            _choice(opts["margin_kind"], "margin_kind", _MARGIN_KINDS),
            _int(opts["ao_samples"], "ao_samples", 1, 1024), ao_distance,
            _int(opts["seed"], "seed", 0, (1 << 64) - 1),
            _flag(opts["normalize_color"], "normalize_color"), _flag(opts["wrap_u"], "wrap_u"),
            _flag(opts["flip_green"], "flip_green"), _int(opts["overlap_work"], "overlap_work", 0, 2_000_000),
            int(cage is not None), len(offsets))
    target = _Mesh(low, "low")
    if uv_set >= len(target.uvs):
        raise ValueError("low mesh lacks the requested UV set")
    source = _Mesh(high, "high")
    if kind == "color" and not source.colors:
        raise ValueError("high mesh needs corner colors")
    meshes = [target, source]
    if cage is not None:
        outer = _Mesh(cage, "cage")
        if (len(outer.positions), len(outer.faces), outer.corners) != (
                len(target.positions), len(target.faces), target.corners):
            raise ValueError("cage must have the same topology as low")
        meshes.append(outer)
    response = query(_command("texture", head, meshes, offsets=offsets))
    return _read_texture(response, kind, width, height, target, cage is not None)


def fit_bake_band(mesh, faces, *, v0, v1, uv_set=0, u_start=0.0, padding=0.0):
    """Return a whole UV set with selected faces projected into a trim-sheet band."""
    mesh = _Mesh(mesh, "mesh")
    uv_set = _int(uv_set, "uv_set", 0, 3)
    if uv_set >= len(mesh.uvs):
        raise ValueError("mesh lacks the requested UV set")
    faces = _seq(faces, "band faces", 1, len(mesh.faces))
    head = (uv_set, _real(v0, "v0", 0, 1), _real(v1, "v1", 0, 1),
            _real(u_start, "u_start", -1000, 1000), _real(padding, "padding", 0, 0.5))
    if v0 >= v1 or 2 * padding >= v1 - v0:
        raise ValueError("band must have positive height after padding")
    reply = _Reply(query(_command("band", head, [mesh], faces=faces)))
    fields = reply.read("band").split()
    if len(fields) != 5:
        raise RuntimeError("invalid band response header")
    result_set, count, repeat, slanted = map(_out_int, fields[:4])
    u_end, density, stretch = _unpack(_REPORT, fields[4])
    if (result_set != uv_set or count != mesh.corners or repeat not in (0, 1)
            or not 0 <= slanted <= len(faces) or density <= 0 or stretch < 0
            or bool(repeat) != (u_end > 1 or u_start < 0)):
        raise RuntimeError("inconsistent band response")
    uvs = [_unpack(_UV, reply.read("u")) for _ in range(count)]
    reply.end()
    return dict(status="done", uv_set=uv_set, uvs=uvs, u_end=u_end, repeats=bool(repeat),
                density=density, stretch_max=stretch, slanted_faces=slanted)
