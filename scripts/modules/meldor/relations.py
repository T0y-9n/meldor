# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve edit addresses and propagate only the dimensions used by each joint."""

from collections import defaultdict
from copy import deepcopy

from .features import catalog, locate
from .hulls import hull_rows
from .modeler import TOKEN, number, require
from .variants import Shape, label, normalize, shape_for, span


class Relations:
    def __init__(self, design, reference):
        self.ref = reference
        self.station = "station" in design
        self.recipes = {row[0]: row for row in design.get("meshes", [])}
        self.hulls = {h["name"]: h for h in design.get("hulls", [])}
        self.book = catalog(reference, design)
        self.sockets = defaultdict(list)
        self.riders = defaultdict(list)
        for key, entry in self.book.items():
            if "socket" in entry:
                self.sockets[entry["socket"]].append(key)
        # Only these station seats use the top plane as a datum. A side
        # connection must not inherit a vertical displacement by proximity.
        if self.station:
            for a, b, kind in reference["joints"]:
                family = (self.base(a), self.base(b), kind)
                if family in {
                    ("Mast", "Crown", "seat"),
                    ("Beacon", "Mast", "lens"),
                    ("RadarBase", "Crown", "seat"),
                }:
                    self.riders[b].append(a)
                elif family == ("RadarBase", "Radar", "seat"):
                    self.riders[a].append(b)
        self.pinned = {
            side[0] for a, b, _ in design.get("anchors", []) for side in (a, b)
        }
        self.solids = {solid["name"] for solid in design.get("solids", [])}

    def base(self, name):
        return self.ref["instances"][name]["mesh"]

    def members(self, scene, request, protected):
        require(
            isinstance(request, dict)
            and {"scope", "target", "set"}
            <= request.keys()
            <= {"scope", "target", "set", "manual"},
            "bad edit request",
        )
        require(
            type(request.get("manual", False)) is bool
            and isinstance(request["set"], dict)
            and request["set"],
            "empty change",
        )
        key = request["target"]
        require(isinstance(key, str), "unknown target")
        binding = locate(self.book, key)
        name = binding.get("part")
        require(name and (name == key or "socket" in binding), "unsupported feature")
        if request["scope"] == "instance":
            require(name not in protected, "protected part: " + name)
            return [key], []
        require(
            request["scope"] == "prototype" and name == key,
            "select a part to edit its prototype",
        )
        tag = scene["instances"][name]["mesh"]
        users = {k for k, v in scene["instances"].items() if v["mesh"] == tag}
        require(users - protected, "all instances are protected")
        return sorted(users - protected), sorted(users & protected)

    def setting(self, key, values):
        binding = locate(self.book, key)
        if "socket" in binding:
            require(
                isinstance(values, dict) and values.keys() == {"port_z_m"},
                "expected port_z_m",
            )
            z = float(number(values["port_z_m"]))
            return {"port_z_m": z} if z else {}
        require(key in self.ref["instances"], "not an editable part")
        tag = self.base(key)
        require(tag not in self.solids, "edit the solid design instead")
        scales = {}
        if tag in self.hulls and "section_width_scale" in values:
            values = dict(values)
            requested = values.pop("section_width_scale")
            require(
                isinstance(requested, dict) and requested, "expected section scales"
            )
            stations = {s["id"]: s for s in self.hulls[tag]["sections"]}
            for section, factor in requested.items():
                require(section in stations, f"unknown section: {tag}/{section}")
                s = stations[section]
                require(not s.get("fixed"), f"fixed section: {tag}/{section}")
                scale = float(number(factor))
                require(scale > 0, "nonpositive width scale")
                width = number(scale * s.get("width", 1))
                require(
                    0 < width and all(abs(y * width) <= 1e6 for y, _ in s["points"]),
                    f"width out of range: {tag}/{section}",
                )
                if scale != 1:
                    scales[section] = scale
            require(
                key not in self.pinned or not scales, "part has fixed vertex anchors"
            )
        params = normalize(
            tag,
            self.recipes.get(tag),
            self.ref["meshes"][tag],
            values,
            self.ref["materials"],
            self.station,
        )
        if scales:
            params["section_width_scale"] = scales
        if {"diameter_m", "height_m"}.intersection(params):
            require(key not in self.pinned, "part has fixed vertex anchors")
            shape_for(tag, self.recipes.get(tag), params)
        if "socket_z_m" in params:
            require(self.sockets.get(key), "missing socket on " + key)
        return params

    def resolve(self, settings):
        effects = defaultdict(dict)
        edges = []
        for address, values in sorted(settings.items()):
            require(
                values and self.setting(address, values) == values,
                "noncanonical setting: " + address,
            )
            if address in self.ref["instances"]:
                for section in values.get("section_width_scale", {}):
                    edges.append([address, f"{address}/section/{section}", "width"])
                effects[address].update(
                    {k: v for k, v in values.items() if k != "socket_z_m"}
                )
        for post, ports in self.sockets.items():
            for key in ports:
                base = settings.get(post, {}).get("socket_z_m", 0.0)
                delta = base + settings.get(key, {}).get("port_z_m", 0.0)
                if not delta:
                    continue
                port = self.book[key]
                pipe = port["part"]
                obj = self.ref["instances"][post]
                z = port["position_m"][2] - obj["position"][2] + delta
                vertices = self.ref["meshes"][obj["mesh"]]["v"]
                # Both rims must remain between the ends of the receiving
                # support. A detached cap cannot be fixed by relabelling it.
                tube = self.ref["meshes"][self.base(pipe)]
                width = (
                    max(p[2] for p in tube["v"]) - min(p[2] for p in tube["v"])
                ) / 2
                require(
                    min(p[2] for p in vertices) + width
                    < z
                    < max(p[2] for p in vertices) - width,
                    "outside socket: " + key,
                )
                effects[pipe][key.rsplit("/", 1)[1]] = delta
                effects[post].setdefault("seats", {})[key] = delta
                edges.append([post, key, "socket"])

        def rise(name, dz):
            for child in self.riders.get(name, ()):
                data = effects[child]
                data["rise"] = data.get("rise", 0.0) + dz
                edges.append([name, child, "top"])
                rise(child, dz)

        for name, values in sorted(settings.items()):
            if "height_m" in values and name in self.riders:
                rise(
                    name, values["height_m"] - span(self.ref["meshes"][self.base(name)])
                )
        return {k: v for k, v in effects.items() if v}, sorted(edges)

    def recipe(self, name, values):
        tag = self.base(name)
        if "section_width_scale" in values:
            spec = deepcopy(self.hulls[tag])
            for s in spec["sections"]:
                scale = values["section_width_scale"].get(s["id"], 1)
                s["width"] = s.get("width", 1) * scale
            row = next(
                hull_rows(
                    {"hulls": [spec], "materials": self.ref["materials"]}, TOKEN, number
                )
            )
            shape = Shape(tag, ("hull", *row[3:]))
        else:
            shape = shape_for(tag, self.recipes.get(tag), values)
        key = label(shape, values)
        require(key == tag or key not in self.ref["meshes"], "reserved mesh label")
        return shape, key

    def propose(self, scene, edits, request):
        protected = set(edits.get("protected", []))
        targets, skipped = self.members(scene, request, protected)
        draft = deepcopy(edits)
        settings = draft.setdefault("parts", {})
        for key in targets:
            previous = settings.get(key, {})
            values = {**previous, **request["set"]}
            if "section_width_scale" in request["set"]:
                updates = request["set"]["section_width_scale"]
                require(
                    isinstance(updates, dict) and updates, "expected section scales"
                )
                values["section_width_scale"] = {
                    **previous.get("section_width_scale", {}),
                    **updates,
                }
            values = self.setting(key, values)
            if values:
                settings[key] = values
            else:
                settings.pop(key, None)
        if not settings:
            del draft["parts"]
        if request.get("manual"):
            draft["protected"] = sorted(
                protected | {self.book[k]["part"] for k in targets}
            )
        return draft, targets, skipped
