"""Pull the raw per-map assets out of the CS2 VPKs with Source2Viewer-CLI.

Discovers every playable map from the install (``game/csgo/maps/*.vpk``, minus
preview/menu scenes) and, for each, extracts into a flat layout under EXTRACTED:

    extracted/geometry/<map>.glb   collision mesh (glTF, materials kept)
    extracted/radars/<map>.png     radar image (decompiled from .vtex_c)
    extracted/radars/<map>_lower.png  lower-level radar (Nuke/Vertigo/Train only)
    extracted/overviews/<map>.txt  KV overview (pos_x/pos_y/scale)
    extracted/nav/<map>.nav        raw nav-mesh bytes

`process_geometry.py` then turns the `.glb`s into compact `.mesh` files.

Source2Viewer-CLI flags used (from `--help`):
  -i input, -f vpk_filepath filter, -o output dir, -d decompile,
  --gltf_export_format glb, --gltf_export_materials (needed: our occluder
  filter keys off the physics material names).

Source2Viewer mirrors the VPK's internal folder structure under the output dir
and the decompiled name isn't fully predictable, so each step runs into a temp
dir and picks the produced file out by extension.

    python3 scripts/extract_assets.py             # all maps in the install
    python3 scripts/extract_assets.py --maps de_inferno de_mirage
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

import lib


def discover_maps(cs2: Path) -> list[str]:
    maps_dir = cs2 / lib.CSGO / "maps"
    found = []
    for vpk in sorted(maps_dir.glob("*.vpk")):
        name = vpk.stem
        if any(tok in name for tok in lib.MAP_EXCLUDE):
            continue
        found.append(name)
    return found


def _s2v(tool: Path, vpk: Path, internal: str, outdir: Path, *,
         decompile: bool, extra: list[str] | None = None) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [tool, "-i", vpk, "-f", internal, "-o", outdir]
    if decompile:
        cmd.append("-d")
    cmd += extra or []
    lib.run(cmd)


def _harvest(outdir: Path, exts: set[str], map_name: str) -> Path | None:
    """Pick the produced file out of a temp output dir by extension."""
    files = [p for p in outdir.rglob("*") if p.is_file() and p.suffix.lower() in exts]
    if not files:
        return None
    named = [f for f in files if map_name in f.name]
    return max(named or files, key=lambda f: f.stat().st_size)


def _extract_one(tool: Path, vpk: Path, internal: str, kind: str, map_name: str,
                 exts: set[str], dst_dir: Path, out_ext: str, *,
                 decompile: bool, extra: list[str] | None = None,
                 optional: bool = False) -> bool:
    """Extract one asset. ``optional`` assets (e.g. the lower-level radar most
    maps don't have) fail quietly instead of logging a missing-file warning."""
    if not vpk.exists():
        if not optional:
            lib.log(f"{kind}: missing VPK {vpk} for {map_name}")
        return False
    tmp = lib.EXTRACTED / "_tmp" / kind / f"{map_name}{out_ext}"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        _s2v(tool, vpk, internal, tmp, decompile=decompile, extra=extra)
    except subprocess.CalledProcessError:
        if not optional:
            lib.log(f"{kind}: Source2Viewer-CLI failed for {map_name}")
        return False
    found = _harvest(tmp, exts, map_name)
    if not found:
        if not optional:
            lib.log(f"{kind}: nothing produced for {map_name} (check path {internal!r})")
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{map_name}{out_ext}"
    shutil.copy(found, dst)
    shutil.rmtree(tmp, ignore_errors=True)
    lib.log(f"{kind}: {dst.name}")
    return True


def extract(cs2: Path, maps: list[str]) -> dict[str, dict[str, bool]]:
    tool = lib.find_tool(lib.S2V, "SOURCE2VIEWER_CLI")
    pak = cs2 / lib.PAK_VPK
    results: dict[str, dict[str, bool]] = {}
    for m in maps:
        map_vpk = cs2 / lib.MAP_VPK(m)
        results[m] = {
            "geometry": _extract_one(
                tool, map_vpk, lib.WORLD_PHYS.format(map=m), "geometry", m,
                {".glb"}, lib.EXTRACTED / "geometry", ".glb", decompile=True,
                extra=["--gltf_export_format", "glb", "--gltf_export_materials"],
            ),
            "radar": _extract_one(
                tool, pak, lib.RADAR_VTEX.format(map=m), "radars", m,
                {".png"}, lib.EXTRACTED / "radars", ".png", decompile=True,
            ),
            # Lower-level radar: only Nuke/Vertigo/Train have one; optional=True
            # keeps the other ~30 maps from logging a "nothing produced" warning.
            "radar_lower": _extract_one(
                tool, pak, lib.RADAR_LOWER_VTEX.format(map=m), "radars", m,
                {".png"}, lib.EXTRACTED / "radars", "_lower.png",
                decompile=True, optional=True,
            ),
            "overview": _extract_one(
                tool, pak, lib.OVERVIEW_TXT.format(map=m), "overviews", m,
                {".txt"}, lib.EXTRACTED / "overviews", ".txt", decompile=False,
            ),
            "nav": _extract_one(
                tool, map_vpk, lib.NAV_FILE.format(map=m), "nav", m,
                {".nav"}, lib.EXTRACTED / "nav", ".nav", decompile=False,
            ),
        }
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cs2-dir", type=Path, default=lib.cs2_root())
    ap.add_argument("--maps", nargs="*", help="map names (default: discover all)")
    args = ap.parse_args()

    maps = args.maps or discover_maps(args.cs2_dir)
    lib.log(f"processing {len(maps)} maps: {', '.join(maps)}")
    results = extract(args.cs2_dir, maps)
    ok = sum(v["geometry"] for v in results.values())
    lib.log(f"extracted geometry for {ok}/{len(results)} maps")


if __name__ == "__main__":
    main()
