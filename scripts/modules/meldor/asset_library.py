# SPDX-License-Identifier: GPL-3.0-or-later
"""A library is a directory of ordinary, self-contained Polaris designs."""

import argparse
import json
import math
import re
from pathlib import Path

DESIGNS = Path(__file__).resolve().parent / "designs"
BUILTIN = {"station": "station", "hull": "hull", "cargo_pod": "cargo_pod"}


def _id(key):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,53}", key) or re.fullmatch(
        r"con|aux|prn|nul|(?:lpt|com)[0-9]", key
    ):
        raise ValueError("use a lowercase asset ID, for example cargo_pod")
    return key


def _read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("format") != "Polaris.Model/1":
        raise ValueError(f"not a Polaris design: {path.name}")
    return data


def _section_list(data):
    if (
        len(data.get("hulls", [])) == 1
        and not data.get("solids")
        and not data.get("meshes")
        and "station" not in data
    ):
        return data["hulls"][0]["sections"]
    return None


def inventory(library=None):
    files = {key: DESIGNS / (stem + ".pma") for key, stem in BUILTIN.items()}
    if library is not None:
        for file in library.glob("*.pma"):
            if file.is_symlink() or not file.is_file():
                continue
            key = _id(file.stem)
            if key in BUILTIN:
                raise ValueError("reserved asset ID: " + key)
            files[key] = file
    rows = []
    for key, path in sorted(files.items()):
        data = _read(path)
        item = {"id": key, "builtin": key in BUILTIN, "parameters": []}
        sections = _section_list(data)
        if sections:
            item.update(
                parameters=["length", "scale"],
                length_m=sections[-1]["x"] - sections[0]["x"],
                fixed=[s["id"] for s in sections if s.get("fixed")],
            )
        elif "station" in data:
            item["parameters"] = ["scale"]
        rows.append(item)
    return rows


def register(path, key, library, validate):
    """Check the design before creating a file. Existing assets are immutable."""
    _id(key)
    if key in BUILTIN or path.suffix.lower() != ".pma":
        raise ValueError("choose a new asset ID and a .pma design")
    data = _read(path)
    validate(data)
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    library.mkdir(parents=True, exist_ok=True)
    with (library / (key + ".pma")).open("x", encoding="utf-8") as stream:
        stream.write(text)


def load_design(source, library=None, *, length=None, scale=None):
    ref = str(source)
    if ref.startswith("@"):
        key = _id(ref[1:])
        if key in BUILTIN:
            source = DESIGNS / (BUILTIN[key] + ".pma")
        elif library is not None:
            source = library / (key + ".pma")
            if source.is_symlink():
                raise ValueError("an asset must be a local design file")
        else:
            raise ValueError(f"unknown built-in asset {ref}, supply --library")
    return resize(_read(Path(source)), length=length, scale=scale)


def resize(data, *, length=None, scale=None):
    """Resize an independent design, including one already embedded in Blender."""
    if length is None and scale is None:
        return data
    value = length if scale is None else scale
    if (
        (length is not None and scale is not None)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError("choose one positive length or scale")
    if "station" in data and scale is not None:
        if any(data.get(k) for k in ("hulls", "meshes", "solids")):
            raise ValueError("resize station and other parts separately")
        data["station"]["scale"] *= scale
        return data
    sections = _section_list(data)
    if not sections or len(sections) < 2:
        raise ValueError("length needs one hull, scale needs one hull or a station")
    start = sections[0]["x"]
    span = sections[-1]["x"] - start
    if span <= 0:
        raise ValueError("invalid hull length")
    factor = scale if length is None else length / span
    # Size the new prototype before fixing its sections. Keep the placement,
    # the first station and the order of points on the seam.
    for section in sections:
        section["x"] = start + (section["x"] - start) * factor
        if scale is not None:
            section["points"] = [[y * scale, z * scale] for y, z in section["points"]]
    return data
