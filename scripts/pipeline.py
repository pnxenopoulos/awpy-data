"""Run the whole pipeline end to end for every map in the install.

    fetch -> extract -> map_data -> geometry -> package

Produces, keyed by CS2 build id: map **images**, **mesh** files (decimated
collision geometry), and **map data**.

Typical local run against an installed copy of the game (no download):

    python3 scripts/pipeline.py --cs2-dir "~/.steam/steam/steamapps/common/Counter-Strike Global Offensive"

Or let steamcmd install CS2 anonymously (large download):

    python3 scripts/pipeline.py

Skip stages while iterating (e.g. re-run geometry without re-extracting):

    python3 scripts/pipeline.py --skip-fetch --skip-extract --skip-mapdata
"""

from __future__ import annotations

import argparse
from pathlib import Path

import lib
import build_callouts
import build_map_data
import extract_assets
import fetch_game_files
import package_release
import process_geometry


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cs2-dir", type=Path, help="existing CS2 install (skips download)")
    ap.add_argument("--version", help="build id to key the release on")
    ap.add_argument("--maps", nargs="*", help="map names (default: discover all)")
    ap.add_argument("--grid", type=float, default=process_geometry.DEFAULT_GRID,
                    help="mesh decimation cell size in Hammer units")
    ap.add_argument("--no-decimate", action="store_true", help="keep full-resolution meshes")
    ap.add_argument("--skip-fetch", action="store_true")
    ap.add_argument("--skip-extract", action="store_true")
    ap.add_argument("--skip-mapdata", action="store_true")
    ap.add_argument("--skip-geometry", action="store_true")
    ap.add_argument("--skip-package", action="store_true")
    args = ap.parse_args()

    if not args.skip_fetch:
        if args.cs2_dir:
            fetch_game_files.use_local_install(args.cs2_dir)
        else:
            fetch_game_files.install_with_steamcmd()

    cs2 = lib.cs2_root()
    if not args.skip_extract:
        maps = args.maps or extract_assets.discover_maps(cs2)
        lib.log(f"processing {len(maps)} maps: {', '.join(maps)}")
        extract_assets.extract(cs2, maps)

    # map_data + radar/nav tree first (this recreates BUILD), then meshes into it.
    if not args.skip_mapdata:
        build_map_data.build()
        build_callouts.build(cs2, args.maps)
    if not args.skip_geometry:
        grid = None if args.no_decimate else args.grid
        process_geometry.batch(grid=grid)
    if not args.skip_package:
        package_release.package(args.version)


if __name__ == "__main__":
    main()
