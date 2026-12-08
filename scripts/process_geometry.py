"""Build Awpy visibility and movement meshes from Source2Viewer glTF exports.

Movement files use the AWMV header. They keep full-resolution world geometry,
including player clips and glass. Use --movement to convert a single input.

VRF exports ``world_physics`` (with ``--gltf_export_materials``) as a fully
unwelded triangle soup carrying POSITION + NORMAL + TEXCOORD, grouped into
per-surface materials (~300 MB for Inferno). For visibility we need only
positions, and only the *visual* occluders. This script:

  1. drops primitives whose material marks a non-occluder (see DROP_SUBSTRINGS),
  2. keeps POSITION only,
  3. welds duplicate vertices into an indexed mesh,
  4. decimates it by vertex clustering (unless --no-decimate), and
  5. writes a compact little-endian binary (see FORMAT).

Decimation matters because the physics mesh is far more detailed than
line-of-sight needs — a wall occludes the same whether it's 5000 triangles or
20. Vertex clustering snaps vertices to a grid of ``--grid`` Hammer units and
merges each cell to one point, dropping the triangles that collapse. It is
approximate (it can shift surfaces by up to a cell and open pinhole gaps), so
keep the grid small relative to walls; compare LOS against a --no-decimate mesh
when tuning.

Coordinates pass through unchanged: VRF 19.x exports physics in **Hammer units,
Z-up** — the same frame as demo world positions.

FORMAT (little-endian, ".mesh"):
    magic    4 bytes  b"AWMH"
    version  u32      = 1
    n_verts  u32
    n_tris   u32
    verts    n_verts * 3 * f32   (x, y, z; Hammer units, Z-up)
    tris     n_tris  * 3 * u32   (vertex indices)

    python3 scripts/process_geometry.py --input world_physics.glb --output de_inferno.mesh
    python3 scripts/process_geometry.py       # batch: EXTRACTED/geometry/*.glb -> BUILD/geometry/*.mesh
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from array import array
from collections import Counter
from pathlib import Path

import lib

MAGIC = b"AWMH"
MOVEMENT_MAGIC = b"AWMV"
# Keep world solids, glass, player clips, and unknown collision groups.
# VRF labels meshes that only block grenades with the csgo_grenadeclip group.
MOVEMENT_DROP = ("physics_csgo_grenadeclip_material",)
VERSION = 1

# A material is a non-occluder (dropped) if its name contains any of these.
# Case-insensitive. Everything else — the solid world groups — is kept.
DROP_SUBSTRINGS = ("playerclip", "grenadeclip", "sky", "passbullets", "glass", "window")

# Vertex-clustering cell size, in Hammer units. Smaller = higher fidelity, less
# reduction. 8 keeps walls well inside CS geometry tolerances.
DEFAULT_GRID = 8.0


def load_glb(path: Path) -> tuple[dict, bytes]:
    data = Path(path).read_bytes()
    magic, _version, _length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise SystemExit(f"{path}: not a .glb (magic {magic!r})")
    gltf: dict = {}
    binary = b""
    off = 12
    while off < len(data):
        clen, ctype = struct.unpack_from("<I4s", data, off)
        off += 8
        chunk = data[off:off + clen]
        off += clen
        if ctype == b"JSON":
            gltf = json.loads(chunk)
        elif ctype == b"BIN\x00":
            binary = chunk
    return gltf, binary


def _positions(gltf: dict, binary: bytes, acc_idx: int) -> bytes:
    """Return tightly-packed POSITION bytes (count * 12) for a VEC3/float accessor."""
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    count = acc["count"]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or 12
    if stride == 12:
        return binary[base:base + count * 12]
    out = bytearray(count * 12)
    for i in range(count):
        s = base + i * stride
        out[i * 12:(i + 1) * 12] = binary[s:s + 12]
    return bytes(out)


def _indices(gltf: dict, binary: bytes, acc_idx: int | None, vertex_count: int) -> array:
    if acc_idx is None:  # non-indexed: 0,1,2,...
        return array("I", range(vertex_count))
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    count = acc["count"]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    comp = acc["componentType"]
    if comp == 5125:  # u32
        out = array("I")
        out.frombytes(binary[base:base + count * 4])
        return out
    if comp == 5123:  # u16
        u16 = array("H")
        u16.frombytes(binary[base:base + count * 2])
        return array("I", u16)
    raise SystemExit(f"unsupported index componentType {comp}")


def _material_name(gltf: dict, prim: dict) -> str | None:
    mi = prim.get("material")
    if mi is None:
        return None
    return gltf["materials"][mi].get("name")


def is_occluder(name: str | None, drop: tuple[str, ...]) -> bool:
    if not name:
        return True  # untagged geometry counts as solid
    lowered = name.lower()
    return not any(tok in lowered for tok in drop)


def weld(gltf: dict, binary: bytes, drop: tuple[str, ...]):
    """Filter to occluders, keep positions, weld to an indexed mesh.

    Returns (vertices: array('f'), triangles: array('I'), stats).
    """
    vert_index: dict[bytes, int] = {}
    verts = bytearray()
    tris = array("I")
    in_tris = 0
    dropped: Counter[str] = Counter()

    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            pos_acc = prim["attributes"]["POSITION"]
            vcount = gltf["accessors"][pos_acc]["count"]
            idx = _indices(gltf, binary, prim.get("indices"), vcount)
            in_tris += len(idx) // 3

            name = _material_name(gltf, prim)
            if not is_occluder(name, drop):
                dropped[name or "<none>"] += len(idx) // 3
                continue

            pos = _positions(gltf, binary, pos_acc)
            for j in idx:
                key = pos[j * 12:(j + 1) * 12]
                ni = vert_index.get(key)
                if ni is None:
                    ni = len(vert_index)
                    vert_index[key] = ni
                    verts += key
                tris.append(ni)

    vfloats = array("f")
    vfloats.frombytes(bytes(verts))
    return vfloats, tris, {"in_tris": in_tris, "dropped": dropped}


def decimate(verts: array, tris: array, grid: float) -> tuple[array, array]:
    """Vertex-cluster decimation: snap to a `grid`-unit lattice, merge cells,
    drop degenerate and duplicate triangles. Keeps the first real vertex seen in
    each cell (a point on the surface) as its representative."""
    inv = 1.0 / grid
    cell: dict[tuple[int, int, int], int] = {}
    new_verts = array("f")
    remap = array("I", bytes(4 * (len(verts) // 3)))
    for i in range(len(verts) // 3):
        x, y, z = verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]
        key = (math.floor(x * inv), math.floor(y * inv), math.floor(z * inv))
        ni = cell.get(key)
        if ni is None:
            ni = len(new_verts) // 3
            cell[key] = ni
            new_verts.append(x)
            new_verts.append(y)
            new_verts.append(z)
        remap[i] = ni

    new_tris = array("I")
    seen: set[tuple[int, int, int]] = set()
    for k in range(len(tris) // 3):
        a, b, c = remap[tris[3 * k]], remap[tris[3 * k + 1]], remap[tris[3 * k + 2]]
        if a == b or b == c or a == c:
            continue  # collapsed to a line or point
        key3 = (a, b, c) if a <= b <= c else tuple(sorted((a, b, c)))
        if key3 in seen:
            continue  # coincident triangle (either winding)
        seen.add(key3)
        new_tris.append(a)
        new_tris.append(b)
        new_tris.append(c)
    return new_verts, new_tris


def write_mesh(path: Path, verts: array, tris: array, magic: bytes = MAGIC) -> tuple[int, int]:
    n_verts = len(verts) // 3
    n_tris = len(tris) // 3
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sIII", magic, VERSION, n_verts, n_tris))
        f.write(verts.tobytes())
        f.write(tris.tobytes())
    return n_verts, n_tris


def convert(inp: Path, out: Path, drop: tuple[str, ...], grid: float | None, *, magic: bytes = MAGIC) -> None:
    gltf, binary = load_glb(inp)
    verts, tris, stats = weld(gltf, binary, drop)
    welded_tris = len(tris) // 3

    if grid:
        verts, tris = decimate(verts, tris, grid)

    n_verts, n_tris = write_mesh(out, verts, tris, magic)

    dropped_total = sum(stats["dropped"].values())
    lib.log(f"{inp.name}: {stats['in_tris']} input triangles, dropped {dropped_total}")
    for name, n in stats["dropped"].most_common():
        lib.log(f"    drop {name}: {n}")
    reduce = f", decimated to {n_tris} ({n_tris / welded_tris:.0%})" if grid else ""
    lib.log(
        f"  welded {welded_tris} tris{reduce}; {n_verts} verts, "
        f"{out.stat().st_size / 1e6:.1f} MB -> {out.name}"
    )


def main() -> None:
    if sys.byteorder != "little":
        raise SystemExit("process_geometry requires a little-endian host")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, help="a single .glb (with --output)")
    ap.add_argument("--output", type=Path, help="output .mesh path")
    ap.add_argument("--drop", nargs="*", default=list(DROP_SUBSTRINGS),
                    help="material substrings to treat as non-occluders")
    ap.add_argument("--grid", type=float, default=DEFAULT_GRID,
                    help="decimation cell size in Hammer units")
    ap.add_argument("--no-decimate", action="store_true", help="keep full resolution")
    ap.add_argument("--movement", action="store_true", help="write player collision for a single input")
    args = ap.parse_args()
    drop = tuple(s.lower() for s in args.drop)
    grid = None if args.no_decimate else args.grid

    if args.input:
        if not args.output:
            raise SystemExit("--input requires --output")
        if args.movement:
            convert(args.input, args.output, MOVEMENT_DROP, None, magic=MOVEMENT_MAGIC)
        else:
            convert(args.input, args.output, drop, grid)
        return
    if args.movement:
        ap.error("--movement requires --input and --output")
    batch(drop, grid)


def batch(drop: tuple[str, ...] = DROP_SUBSTRINGS, grid: float | None = DEFAULT_GRID) -> None:
    """Build the visibility mesh and the full-resolution movement mesh for each map."""
    for glb in sorted((lib.EXTRACTED / "geometry").glob("*.glb")):
        convert(glb, lib.BUILD / "geometry" / f"{glb.stem}.mesh", drop, grid)
        convert(glb, lib.BUILD / "movement" / f"{glb.stem}.movement", MOVEMENT_DROP, None,
                magic=MOVEMENT_MAGIC)


if __name__ == "__main__":
    main()
