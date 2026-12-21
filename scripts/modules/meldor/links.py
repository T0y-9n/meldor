# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview a linked edit, then materialize it against the same revision."""

from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import marshal
import math

from .features import cap_center, tube_caps
from .fit import digest, undo
from .hull_data import measure_hull
from .modeler import check, generate, require
from .relations import Relations
from .variants import generate_missing, variant


def protect_fit(source, record):
    """Import a checked v0.5 decision. Never infer a protected part from a tag."""
    old = undo(source, record)
    require(
        record["decision"] == "repair" and "edits" not in source,
        "expected an applied repair",
    )
    wins = [
        a
        for a in record["attempts"]
        if a.get("reason") == "selected" and a["id"] == record["winner"]
    ]
    require(len(wins) == 1 and wins[0].get("changed"), "missing repair selection")

    def placements(design):
        rows = {row[0]: row for row in design["meshes"]}
        return {p[1]: (p, rows[p[2]]) for p in design["layout"] if p[0] == "place"}

    a, b = placements(old), placements(source)
    require(a.keys() == b.keys(), "fit changed instance names")
    changed = sorted(k for k in a if a[k] != b[k])
    require(changed == wins[0]["changed"], "fit selection disagrees with changes")
    return {**source, "edits": {"protected": changed}}


def undo_edit(current, record):
    require(
        record["format"] == "Polaris.Edit/1"
        and digest(current) == record["result_sha256"],
        "design changed since edit",
    )
    original = deepcopy(current)
    original.pop("edits", None)
    if record["before"]:
        original["edits"] = deepcopy(record["before"])
    require(digest(original) == record["source_sha256"], "reverse edit mismatch")
    return original


def joints(scene):
    relation = defaultdict(set)
    for a, b, why in scene["joints"]:
        relation[a].add((why, b))
        relation[b].add((why, a))
    for port, (seat, offset) in scene.get("seats", {}).items():
        relation[seat].add(("socket_z", port, offset))
        relation[port.split("/")[0]].add(("port_z", port, seat, offset))
    return relation


def differences(a, b):
    """Compare realized parts, ignoring mesh labels. Never consult a preview."""
    links_a, links_b = joints(a), joints(b)
    ia, ib = a["instances"], b["instances"]
    changed = set(ia) ^ set(ib)
    compared = {}
    for k in ia.keys() & ib.keys():
        x, y = ia[k], ib[k]
        if links_a[k] != links_b[k] or any(
            x[f] != y[f] for f in ("position", "angle", "mirror")
        ):
            changed.add(k)
            continue
        key = (x["mesh"], y["mesh"])
        if key not in compared:
            ma, mb = a["meshes"][key[0]], b["meshes"][key[1]]
            compared[key] = (
                ma == mb
                and a["materials"][ma["material"]] == b["materials"][mb["material"]]
            )
        if not compared[key]:
            changed.add(k)
    return sorted(changed)


def validate_state(edits, reference):
    require(
        isinstance(edits, dict)
        and edits.keys() <= {"parts", "protected"}
        and isinstance(edits.get("parts", {}), dict),
        "invalid edit data",
    )
    locked = edits.get("protected", [])
    require(
        isinstance(locked, list)
        and all(isinstance(name, str) for name in locked)
        and locked == sorted(set(locked))
        and set(locked) <= reference["instances"].keys(),
        "unknown or duplicate protected part",
    )


def split(design):
    base = deepcopy(design)
    edits = base.pop("edits", {})
    return base, edits


def assemble(design, edits):
    return {**design, "edits": edits} if edits else design


class Session:
    """An immutable working revision. Keep its unedited source for exact relinking."""

    def __init__(self, rules, base, base_report, edits, scene, report, geometry):
        self.rules = rules
        self.base = base
        self.base_report = base_report
        self.edits = edits
        self.design = assemble(base, edits)
        self.scene = scene
        self.report = report
        self.geometry = geometry
        self.protected = set(edits.get("protected", []))
        self.effects, self.edges = rules.resolve(edits.get("parts", {}))
        self._seal = self._fingerprint()

    def _fingerprint(self):
        # A process-local guard against accidental mutation of shared lists.
        # This binary encoding never crosses a file or process boundary.
        # Revision files and edit plans use separate, portable checksums.
        data = (
            self.design,
            self.scene,
            self.rules.ref if self.scene is not self.rules.ref else None,
        )
        return sha256(marshal.dumps(data, 2)).digest()

    def verify_unchanged(self):
        require(
            self._fingerprint() == self._seal, "design or scene changed since opening"
        )

    @classmethod
    def start(cls, source, kernel):
        base, edits = split(source)
        ref, base, report = generate(base, kernel, repair=False)
        require(report["valid"], "use a valid resolved design")
        validate_state(edits, ref)
        out = cls(Relations(base, ref), base, report, {}, ref, report, {})
        if edits:
            out, _ = out._build(edits, kernel)
        return out

    @classmethod
    def reopen(cls, design, reference, base_report, scene, report):
        base, edits = split(design)
        validate_state(edits, reference)
        rules = Relations(base, reference)
        effects, _ = rules.resolve(edits.get("parts", {}))
        geometry = {}
        require(
            scene["instances"].keys() == reference["instances"].keys(),
            "missing cached parts",
        )
        for name, item in scene["instances"].items():
            shape, tag = rules.recipe(name, effects.get(name, {}))
            require(
                item["mesh"] == tag and tag in scene["meshes"], "unexpected cached mesh"
            )
            if shape.operation and shape not in geometry:
                m = scene["meshes"][tag]
                keys = ("v", "f", "smooth", "uv", "rings", "source_points")
                geometry[shape] = {k: m[k] for k in keys if k in m}
                geometry[shape]["material"] = reference["meshes"][shape.base][
                    "material"
                ]
        return cls(rules, base, base_report, edits, scene, report, geometry)

    def _plan(self, request):
        self.verify_unchanged()
        draft, targets, skipped = self.rules.propose(self.scene, self.edits, request)
        values, edges = self.rules.resolve(draft.get("parts", {}))
        affected = sorted(
            k
            for k in self.effects.keys() | values.keys()
            if self.effects.get(k) != values.get(k)
        )
        blocked = sorted(self.protected.intersection(affected))
        require(not blocked, "protected dependency: " + ", ".join(blocked))
        relations = sorted(
            {
                tuple(edge)
                for edge in self.edges + edges
                if edge[0] in affected or edge[1].split("/")[0] in affected
            }
        )
        plan = {
            "format": "Polaris.Preview/1",
            "source_sha256": digest(self.design),
            "request": deepcopy(request),
            "targets": targets,
            "skipped": skipped,
            "affected": affected,
            "dependencies": [list(edge) for edge in relations],
            "result_sha256": digest(assemble(self.base, draft)),
        }
        return plan, draft

    def preview(self, request):
        return self._plan(request)[0]

    def apply(self, plan, kernel):
        require(
            isinstance(plan, dict) and plan.get("source_sha256") == digest(self.design),
            "stale edit preview",
        )
        expected, draft = self._plan(plan["request"])
        require(digest(expected) == digest(plan), "changed preview")
        new, generated = self._build(draft, kernel)
        actual = differences(self.scene, new.scene)
        require(actual == plan["affected"], f"preview mismatch: {actual!r}")
        return new, {
            **expected,
            "format": "Polaris.Edit/1",
            "before": deepcopy(self.edits),
            "actual": actual,
            "generated": generated,
            "meshes_before": len(self.scene["meshes"]),
            "meshes_after": len(new.scene["meshes"]),
        }

    def _build(self, edits, kernel):
        ref = self.rules.ref
        effects, _ = self.rules.resolve(edits.get("parts", {}))
        parts = dict(ref["instances"])
        variants = {}
        required = {}
        seats = {}
        for name, params in sorted(effects.items()):
            shape, tag = self.rules.recipe(name, params)
            original = parts[name]
            item = dict(original, mesh=tag)
            if "rise" in params:
                item["position"] = list(original["position"])
                item["position"][2] += params["rise"]
            parts[name] = item
            for port, dz in params.get("seats", {}).items():
                seats[port] = [name, dz]
            if tag != shape.base:
                variants[tag] = (shape, params)
            if shape.operation and shape not in required:
                required[shape] = tag

        built = generate_missing(
            ref, [s for s in required if s not in self.geometry], kernel
        )
        geometry = {
            s: self.geometry[s] if s in self.geometry else built[s] for s in required
        }
        users = {item["mesh"] for item in parts.values()}
        meshes = {k: v for k, v in ref["meshes"].items() if k in users}
        reuse = {
            e["mesh"]: e for r in (self.base_report, self.report) for e in r["topology"]
        }
        for tag, (shape, params) in sorted(variants.items()):
            if tag in self.scene["meshes"]:
                meshes[tag] = self.scene["meshes"][tag]
            else:
                mesh = geometry[shape] if shape.operation else ref["meshes"][shape.base]
                meshes[tag] = variant(mesh, params, shape.base)
                if not shape.operation:
                    reuse[tag] = dict(reuse[shape.base], mesh=tag)
        require(users == meshes.keys(), "unresolved prototype")
        scene = {**ref, "instances": parts, "meshes": meshes}
        if seats:
            scene["seats"] = seats
        # Check both ends of every altered pipe, including the fixed end.
        extra = []
        for name, params in sorted(effects.items()):
            if not ("in" in params or "out" in params):
                continue
            caps = tube_caps(meshes[parts[name]["mesh"]])
            for side, indices in caps.items():
                key = f"{name}/port/{side}"
                expected = list(self.rules.book[key]["position_m"])
                expected[2] += params.get(side, 0.0)
                observed = cap_center(scene, name, indices)
                extra.append(
                    {
                        "part": key,
                        "kind": "edited_port",
                        "observed": math.dist(observed, expected),
                        "target": 0.0,
                        "unit": "m",
                    }
                )
        if extra:
            scene["checks"] = ref["checks"] + extra
        metrics = check(scene, reuse)
        require(
            not metrics["topology_errors"] and not metrics["out_of_tolerance"],
            "invalid local geometry",
        )
        generated = [required[s] for s in built]
        report = {
            **self.base_report,
            **metrics,
            "local_shapes": list(required.values()),
        }
        if self.rules.hulls:
            report["hulls"] = {}
            for tag, mesh in meshes.items():
                base = variants[tag][0].base if tag in variants else tag
                if base in self.rules.hulls:
                    report["hulls"][tag] = measure_hull(mesh, self.rules.hulls[base])
        return Session(
            self.rules, self.base, self.base_report, edits, scene, report, geometry
        ), generated
