"""Create a synthetic v1 bundle with three closed box meshes. Standard library only."""
import argparse
from itertools import combinations
import json
from math import hypot, prod
from pathlib import Path
import struct


def boxes(defect):
    """Design variables in millimetres. Limits live separately in requirements.json."""
    rail = 12.25 if defect == "tight" else 12.75
    stop = {"intrusion": .25, "unseated": -.1}.get(defect, 0)
    return {"cover": ([0, 0, 0], [10, 12, 6]),
            "rail": ([0, rail, 0], [10, 15, 6]),
            "stop": ([-2, 0, 0], [stop, 12, 6])}


def evidence(parts, *, missing=False):
    """Exact only for axis-aligned boxes. A CAD producer supplies its own measurements."""
    gaps, overlaps = [], []
    for a, b in combinations(parts, 2):
        widths = [min(hi, top) - max(lo, base)
                  for lo, hi, base, top in zip(*parts[a], *parts[b])]
        volume = prod(max(0, d) for d in widths)
        if volume:
            overlaps.append([a, b, volume])
        if not (missing and {a, b} == {"rail", "cover"}):
            gaps.append([a, b, hypot(*(min(0, d) for d in widths))])
    solids = {name: dict(bounds=dict(min=lo, max=hi), holes=[]) for name, (lo, hi) in parts.items()}
    return dict(version=1, solids=solids, owners=dict(cover="slide", rail="guide", stop="guide"),
                gaps=gaps, overlaps=overlaps)


def mesh(parts):
    """Minimal glTF 2.0 export in the bundle's named, Z-up millimetre convention."""
    root = dict(name="Slide", scale=[.001]*3, rotation=[-2**-.5, 0, 0, 2**-.5],
                children=list(range(1, len(parts)+1)))
    doc = dict(asset={"version": "2.0"}, scene=0, scenes=[{"nodes": [0]}], nodes=[root],
               accessors=[], bufferViews=[], meshes=[], materials=[{"name": "Fixture"}])
    data = bytearray()

    def store(values, *, indices=False, **bounds):
        index = len(doc["accessors"])
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(data), byteLength=4*len(values),
                                       target=34963 if indices else 34962))
        data.extend(struct.pack(f"<{len(values)}{'I' if indices else 'f'}", *values))
        doc["accessors"].append(dict(bufferView=index, componentType=5125 if indices else 5126,
                                     count=len(values) if indices else len(values)//3,
                                     type="SCALAR" if indices else "VEC3", **bounds))
        return index

    for i, (name, (low, high)) in enumerate(parts.items()):
        vertices, normals, triangles = [], [], []
        for axis in range(3):
            for direction in (-1, 1):
                normal = [0, 0, 0]
                normal[axis] = direction
                first = len(vertices)//3
                for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    corner = [0, 0, 0]
                    corner[axis] = int(direction == 1)
                    corner[(axis+direction) % 3] = u
                    corner[(axis-direction) % 3] = v
                    vertices.extend((low, high)[side][j] for j, side in enumerate(corner))
                    normals.extend(normal)
                triangles.extend(first+n for n in (0, 1, 2, 0, 2, 3))
        # Accessor bounds describe the stored 32-bit values, including non-binary decimals.
        floats = struct.Struct(f"<{len(vertices)}f")
        coords = floats.unpack(floats.pack(*vertices))
        xyz = [coords[j::3] for j in range(3)]
        position = store(coords, min=list(map(min, xyz)), max=list(map(max, xyz)))
        primitive = dict(attributes=dict(POSITION=position, NORMAL=store(normals)),
                         indices=store(triangles, indices=True), material=0)
        doc["nodes"].append(dict(name=name, mesh=i))
        doc["meshes"].append(dict(name=name, primitives=[primitive]))
    doc["buffers"] = [dict(byteLength=len(data))]
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28+len(raw)+len(data), len(raw), b"JSON")
    return header + raw + struct.pack("<I4s", len(data), b"BIN\0") + data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new output directory")
    parser.add_argument("--defect", choices=["tight", "unseated", "intrusion", "missing"])
    args = parser.parse_args()
    parts = boxes(args.defect)
    report = evidence(parts, missing=args.defect == "missing")
    args.directory.mkdir(parents=True)
    (args.directory/"model.glb").write_bytes(mesh(parts))
    (args.directory/"review.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
