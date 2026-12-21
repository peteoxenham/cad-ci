"""Strict readers for a CAD bundle. No ledger, network, or CAD kernel."""
import json
import math
import re
import struct
from hashlib import sha256
from pathlib import Path

VERSION = 1
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,48}")
EXPRESSION = re.compile(r"[-a-zA-Z0-9 .*/+()^_]{1,80}")


class Invalid(ValueError):
    """A bundle or review failed a check. The message is safe to print."""


def require(ok, why):
    if not ok:
        raise Invalid(why)


def keys(obj, names, optional="", *, where="record"):
    require(type(obj) is dict, f"{where} must be an object")
    missing = set(names.split()) - obj.keys()
    extra = obj.keys() - set((names + " " + optional).split())
    require(not missing, f"{where} is missing {', '.join(sorted(missing))}")
    require(not extra, f"{where} has unexpected fields {', '.join(sorted(extra))}")


def code(value, label="id", pattern=CODE):
    require(type(value) is str and pattern.fullmatch(value), f"invalid {label} {value!r}")
    return value


def array(v, label, nonempty=True):
    require(type(v) is list and (v or not nonempty), f"{label} must be a list" + (" with entries" if nonempty else ""))
    return v


def unique(values, name="entries"):
    seen = set()
    for key in values:
        require(key not in seen, f"duplicate {name} {key!r}")
        seen.add(key)
    return seen


def scalar(n, label):
    require(type(n) in (int, float) and math.isfinite(n) and abs(n) < 10**9, f"invalid {label}")
    return n


def vector(v):
    require(len(array(v, "xyz")) == 3, "three coordinates required")
    return [scalar(x, "coordinate") for x in v]


def _nonfinite(v):
    raise Invalid(f"nonfinite number {v}")


def _pairs(pairs):
    unique((k for k, v in pairs), "JSON field")
    return dict(pairs)


def parse(data):
    return json.loads(data, object_pairs_hook=_pairs, parse_constant=_nonfinite)


def read_with_digest(path):
    """Identify the same bytes that were parsed, including original line endings."""
    try:
        require(path.is_file() and not path.is_symlink(), f"expected a regular file {path}")
        raw = path.read_bytes()
        return parse(raw.decode("utf-8")), sha256(raw).hexdigest()
    except (ValueError, UnicodeError) as exc:
        raise Invalid(f"{path} · {exc}") from exc


def read(path):
    return read_with_digest(path)[0]


def pretty(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def diff(before, after):
    """A bore can change when the outer bounding box does not."""
    first = before["solids"] if before else {}
    second = after["solids"] if after else {}
    crossings = before["overlaps"] if before else {}
    now = after["overlaps"] if after else {}
    a = before["gaps"] if before else {}
    b = after["gaps"] if after else {}
    return {
        "added": sorted(second.keys() - first.keys()),
        "removed": sorted(first.keys() - second.keys()),
        "bounds": sorted(k for k in first.keys() & second.keys() if first[k]["bounds"] != second[k]["bounds"]),
        "bores": sorted(k for k in first.keys() & second.keys() if first[k]["holes"] != second[k]["holes"]),
        "new_intersections": sorted(now.keys() - crossings.keys()),
        "resolved_intersections": sorted(crossings.keys() - now.keys()),
        "changed_intersections": sorted(k for k in now.keys() & crossings.keys() if now[k] != crossings[k]),
        "distances": [[*k, a.get(k), b.get(k)] for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]
    }


def mesh_check(raw, solids, *, visit=None):
    """One named mesh per solid, Z-up millimetres, no extra node transforms."""
    require(len(raw) >= 28, "short GLB")
    magic, version, size, n, tag = struct.unpack_from("<4sIII4s", raw)
    require((magic, version, size, tag) == (b"glTF", 2, len(raw), b"JSON") and n <= size - 28, "invalid GLB")
    doc = parse(raw[20:20 + n])
    length, tag = struct.unpack_from("<I4s", raw, 20 + n)
    buf = memoryview(raw)[28 + n:]
    require(tag == b"BIN\0" and length == len(buf) and doc["buffers"] == [{"byteLength": length}],
            "invalid embedded GLB buffer")
    nodes = doc["nodes"]
    count = len(solids)
    scenes = array(doc["scenes"], "scenes")
    require(len(nodes) == count + 1 and len(doc["meshes"]) == count and len(scenes) == 1
            and type(doc["scene"]) is int and doc["scene"] == 0, "unexpected GLB scene")
    # A glTF scene may carry a display label. Only mesh names identify solids.
    scene = scenes[0]
    keys(scene, "nodes", "name", where="GLB scene")
    require(type(scene.get("name", "")) is str and scene["nodes"] == [0]
            and type(scene["nodes"][0]) is int, "unexpected GLB scene")
    root = nodes[0]
    keys(root, "name children rotation scale", where="GLB root")
    require(root["children"] == list(range(1, count + 1)) and root["scale"] == [.001] * 3 and
            root["rotation"] == [-2 ** -.5, 0, 0, 2 ** -.5], "expected Z-up millimetres in model space")
    seen, arrays = set(), {}

    def values(idx, scalar_type=False):
        accessor = doc["accessors"][idx]
        keys(accessor, "bufferView componentType count type", "min max", where="GLB accessor")
        view = doc["bufferViews"][accessor["bufferView"]]
        keys(view, "buffer byteLength byteOffset target", where="GLB view")
        start = view["byteOffset"]
        end = start + view["byteLength"]
        require(view["buffer"] == 0 and 0 <= start < end <= len(buf) and start % 4 == 0 and
                (accessor["componentType"], accessor["type"]) == ((5125, "SCALAR") if scalar_type else (5126, "VEC3"))
                and end - start == accessor["count"] * (4 if scalar_type else 12), "bad GLB array")
        return accessor, buf[start:end].cast("I" if scalar_type else "f")

    for index, mesh in enumerate(doc["meshes"]):
        name = mesh["name"]
        require(name in solids and name not in seen, "mesh differs from solid list")
        seen.add(name)
        require(nodes[index + 1] == {"name": name, "mesh": index} and len(mesh["primitives"]) == 1,
                f"unexpected body transform or instance · {name}")
        primitive = mesh["primitives"][0]
        keys(primitive, "attributes indices material", where="GLB primitive")
        accessor, coords = values(primitive["attributes"]["POSITION"])
        normals, directions = values(primitive["attributes"]["NORMAL"])
        _, indices = values(primitive["indices"], True)
        require(all(map(math.isfinite, coords)), f"nonfinite mesh · {name}")
        require(normals["count"] == accessor["count"] and len(indices) % 3 == 0 and max(indices) < accessor["count"],
                f"invalid triangles · {name}")
        box = solids[name]["bounds"]
        for key, op in (("min", min), ("max", max)):
            actual = [op(coords[i::3]) for i in range(3)]
            require(actual == vector(accessor[key]) and all(abs(x - y) <= .33 for x, y in zip(actual, box[key])),
                    f"mesh bounds differ from the report · {name}")
        arrays[name] = coords, indices, directions
        if visit is not None:
            visit(name, coords, indices)
    require(seen == solids.keys(), "GLB is missing a named solid")
    return arrays


def bundle(path):
    """Read one committed assembly directory. Identity is the mesh name."""
    folder = Path(path)
    report, review_digest = read_with_digest(folder / "review.json")
    keys(report, "version solids owners",
         "overlaps gaps components parameters fingerprints inputs walls exchanges",
         where="review")
    require(type(report["version"]) is int and report["version"] == VERSION, "unsupported bundle")
    solids = {}
    for name, body in report["solids"].items():
        code(name, "solid")
        keys(body, "bounds holes", where=name)
        keys(body["bounds"], "min max", where=name)
        vector(body["bounds"]["min"])
        vector(body["bounds"]["max"])
        solids[name] = {"bounds": body["bounds"], "holes": array(body["holes"], "holes", False)}
    owners = {code(name, "solid"): code(owner, "component", ID) for name, owner in report["owners"].items()}
    require(owners.keys() == solids.keys(), "owners do not match solids")

    def pairs(rows, label):
        out = {}
        for row in array(rows, label, False):
            require(len(array(row, label)) >= 3, f"short {label}")
            key = tuple(sorted((code(row[0], "solid"), code(row[1], "solid"))))
            require(key[0] != key[1] and key not in out and key[0] in solids and key[1] in solids, f"bad {label}")
            out[key] = scalar(row[2], label)
            require(out[key] >= 0, f"negative {label}")
        return out

    inputs = {}
    for row in array(report.get("inputs", []), "inputs", False):
        require(len(row) == 4, "short input")
        feature, owner, field, value = row
        inputs[(code(feature, "feature"), code(owner, "solid"), code(field, "field"))] = scalar(value, "input")
    walls = {}
    for name, spec in report.get("walls", {}).items():
        require(name in solids and len(array(spec, "wall")) == 4, "bad wall")
        walls[code(name, "solid")] = tuple(scalar(v, "wall") for v in spec)
    exchanges = report.get("exchanges")
    if "exchanges" in report:
        keys(exchanges, "reconciled worst_bbox_mm", where="exchanges")
        require(exchanges["reconciled"] is True, "native and STEP exchange were not reconciled")
        require(0 <= scalar(exchanges["worst_bbox_mm"], "bounds error") <= 0.05, "exchange bounds disagree")
    mesh = folder / "model.glb"
    require(mesh.is_file() and not mesh.is_symlink(), "expected a regular model.glb")
    glb = mesh.read_bytes()
    mesh_check(glb, solids)
    return {
        "solids": solids, "owners": owners, "glb": glb,
        "review_sha256": review_digest,
        "overlaps_reported": "overlaps" in report,
        "overlaps": pairs(report.get("overlaps", []), "overlap"),
        "gaps": pairs(report.get("gaps", []), "gap"),
        "components": {code(k, "component", ID): code(v, "fingerprint") for k, v in report.get("components", {}).items()},
        "parameters": {code(k, "parameter", ID): code(v, "expression", EXPRESSION)
                       for k, v in report.get("parameters", {}).items()},
        "fingerprints": {code(k, "fingerprint"): code(v, "digest")
                         for k, v in report.get("fingerprints", {}).items()},
        "inputs": inputs, "walls": walls, "exchanges": exchanges,
        "sc": folder / "model.sc",
    }
