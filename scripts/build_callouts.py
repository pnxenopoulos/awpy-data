"""Extract env_cs_place hulls in world coordinates from CS2 map archives."""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import lib
from extract_assets import discover_maps


def vector(value: str) -> tuple[float, float, float]:
    """Read a Source 2 vector from either a KV3 array or a quoted string."""
    x, y, z = map(float, value.strip('[]" ').replace(",", " ").split())
    return x, y, z


def place_entities(directory: Path):
    """Yield named place entities in lump and entity order."""
    for lump in sorted(directory.rglob("*.vents")):
        for record in re.split(r"(?m)^====\d+====$", lump.read_text(encoding="utf-8")):
            fields = dict(re.findall(r"(?m)^(\w+)[ \t]+(.+)$", record))
            if fields.get("classname") != '"env_cs_place"':
                continue
            model = (
                json.loads(fields["model"].removeprefix("resource_name:"))
                .replace("\\", "/")
                .lower()
            )
            if not model.startswith("maps/") or ".." in Path(model).parts:
                raise ValueError(f"unexpected place model path: {model}")
            yield (
                json.loads(fields["place_name"]),
                model + "_c",
                vector(fields["origin"]),
                vector(fields["angles"]),
                vector(fields["scales"]),
            )


def hull_planes(dump: str):
    """Read the face planes of each convex hull from the PHYS block."""
    if re.search(r"m_(meshes|capsules|spheres) =\s*\[\s*[^\s\]]", dump):
        raise ValueError("unexpected collision shape in a place model")
    hulls = re.split(r"\bm_Hull\s*=\s*\{", dump)[1:]
    if not hulls:
        raise ValueError("place model has no convex hulls")
    for hull in hulls:
        # The nested region-search tree also has planes. Only the planes at
        # the same indentation as the face array bound the hull itself.
        planes = re.search(
            r"(?m)^([ \t]*)m_Faces\s*=\s*#\[[^\]]*\]\s*^\1m_Planes\s*=\s*#\[([^\]]+)\]",
            hull,
        )
        if planes is None:
            raise ValueError("place hull has no face planes")
        values = list(struct.iter_unpack("<4f", bytes.fromhex(planes[2])))
        if len(values) < 4:
            raise ValueError("place hull has fewer than four planes")
        yield values


def world_planes(planes, origin, angles, scales):
    """Transform the half-spaces n·p <= d with the entity's scale and rotation."""
    pitch, yaw, roll = map(math.radians, angles)
    sp, sy, sr = map(math.sin, (pitch, yaw, roll))
    cp, cy, cr = map(math.cos, (pitch, yaw, roll))
    # Source QAngle rotation is Rz(yaw) Ry(pitch) Rx(roll).
    rotation = (
        (cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
        (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
        (-sp, cp * sr, cp * cr),
    )
    result = []
    for nx, ny, nz, d in planes:
        normal = (nx / scales[0], ny / scales[1], nz / scales[2])
        world = [sum(a * b for a, b in zip(row, normal)) for row in rotation]
        offset = d + sum(a * b for a, b in zip(world, origin))
        length = math.hypot(*world)
        result.append([v / length for v in (*world, offset)])
    return result


def map_hulls(tool: Path, vpk: Path) -> list[dict]:
    """Extract the place models for one map. Keep disjoint hulls separate."""
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        extract = [tool, "-i", vpk, "-o", directory, "-q"]
        subprocess.run([*extract, "-e", "vents_c", "-d"], check=True)
        entities = list(place_entities(directory))
        if not entities:
            return []
        models = dict.fromkeys(model for _, model, *_ in entities)
        subprocess.run([*extract, "-f", ",".join(models)], check=True)
        result = []
        for name, model, origin, angles, scales in entities:
            dump = subprocess.check_output(
                [tool, "-i", directory / model, "-b", "PHYS"], text=True
            )
            for planes in hull_planes(dump):
                result.append(
                    {
                        "name": name,
                        "planes": world_planes(planes, origin, angles, scales),
                    }
                )
        return result


def build(cs2: Path, maps: list[str] | None = None) -> Path:
    tool = lib.find_tool(lib.S2V, "SOURCE2VIEWER_CLI")
    places = {
        name: map_hulls(tool, cs2 / lib.MAP_VPK(name))
        for name in (maps if maps is not None else discover_maps(cs2))
    }
    lib.BUILD.mkdir(parents=True, exist_ok=True)
    output = lib.BUILD / "callouts.json"
    output.write_text(
        json.dumps(places, separators=(",", ":"), allow_nan=False), encoding="utf-8"
    )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cs2-dir", type=Path, help="path to a local CS2 installation")
    parser.add_argument(
        "--maps", nargs="+", help="map names (default: all playable maps)"
    )
    args = parser.parse_args()
    print(build(args.cs2_dir or lib.cs2_root(), args.maps))
