"""Bundle the built artifacts into per-type zips plus a manifest.

Produces, under DIST (matching the original Awpy's R2 layout of one zip per
asset type, so consumers download only what they need):

    dist/images.zip     # radars/<map>.png
    dist/navs.zip       # <map>.nav
    dist/geometry.zip   # <map>.mesh
    dist/movement.zip   # <map>.movement, full-resolution player collision
    dist/map_data.json  # the one canonical coordinate table, at the root
    dist/callouts.json  # world-space planes for named places, by map
    dist/manifest.json  # version identifiers + per-file sha256 + map list

Releases are pinned to the game's **ClientVersion** (from steam.inf), with the
engine **SourceRevision** and the Steam **buildid** also recorded in the manifest.
ClientVersion is chosen as the release key because it is always readable from an
install (no steamcmd needed) and is the human-facing game version. Override the
key with --version.

    python3 scripts/package_release.py --version 2000873
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import struct
import zipfile
from pathlib import Path

import lib
from process_geometry import MAGIC, MOVEMENT_MAGIC, VERSION

# Visibility maps shipped in the last complete Inferno release (2000946).
# Change this contract explicitly if Valve removes a supported map.
REQUIRED_GEOMETRY = frozenset("""
    ar_baggage ar_pool_day ar_shoots ar_shoots_night cs_italy cs_office
    de_ancient de_ancient_night de_anubis de_cache de_debris de_dust2
    de_eldorado de_inferno de_mirage de_nuke de_overpass de_poseidon
    de_train de_vertigo rush_001
""".split())


def gather_versions() -> dict[str, str | None]:
    """Collect every version identifier for the manifest.

    ClientVersion/ServerVersion/PatchVersion/SourceRevision come from the
    install's steam.inf; buildid comes from CI ($LATEST_PATCH_ID, the value the
    pre-download gate read from steamcmd). Any that can't be resolved are null.
    """
    import game_version
    versions: dict[str, str | None] = {
        "client_version": None,
        "server_version": None,
        "patch_version": None,
        "source_revision": None,
        "version_date": None,
        "version_time": None,
        "buildid": os.environ.get("LATEST_PATCH_ID"),
    }
    try:
        versions.update(game_version.versions_from_install(lib.cs2_root()))
    except SystemExit:
        lib.log("package: no steam.inf found; version fields will be null")
    return versions


def resolve_key(versions: dict[str, str | None], override: str | None) -> str:
    """The value the release is pinned to: --version, else ClientVersion, else buildid."""
    return override or versions.get("client_version") or versions.get("buildid") or "unknown"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _zip(dst: Path, members: list[tuple[Path, str]]) -> None:
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for path, arcname in members:
            z.write(path, arcname)


def geometry_maps(path: Path, required: frozenset[str], *, suffix: str = ".mesh",
                  expected_magic: bytes = MAGIC) -> list[str]:
    """Check the flat archive that Awpy reads, not just its input files."""
    maps = []
    header = struct.Struct("<4sIII")
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            name = Path(member.filename)
            if name.name != member.filename or name.suffix != suffix:
                raise ValueError(f"{path.name}: unexpected member {member.filename!r}")
            with archive.open(member) as stream:
                data = stream.read(header.size)
            if len(data) != header.size:
                raise ValueError(f"{name}: missing mesh header")
            magic, version, vertices, triangles = header.unpack(data)
            if (magic != expected_magic or version != VERSION or not vertices or not triangles
                    or member.file_size != header.size + 12 * (vertices + triangles)):
                raise ValueError(f"{name}: invalid or empty mesh (expected {expected_magic.decode()})")
            maps.append(name.stem)
    missing = required.difference(maps)
    if missing:
        raise ValueError(f"{path.name}: missing required meshes: {', '.join(sorted(missing))}")
    return sorted(maps)


def package(version: str | None = None, *, release: bool = False) -> str:
    versions = gather_versions()
    key = resolve_key(versions, version)
    if not lib.BUILD.exists():
        raise SystemExit("no build/ tree; run build_map_data.py first")
    lib.DIST.mkdir(parents=True, exist_ok=True)

    radars = sorted((lib.BUILD / "radars").glob("*.png"))
    # <map>_lower.png is a second radar for the same map (Nuke/Vertigo/Train),
    # not its own map, so it's shipped but not counted as a map.
    base_radars = [p for p in radars if not p.stem.endswith("_lower")]
    navs = sorted((lib.BUILD / "nav").glob("*.nav"))
    meshes = sorted((lib.BUILD / "geometry").glob("*.mesh"))
    map_data = lib.BUILD / "map_data.json"

    # images.zip: per-map image sets. radars/ today; the flat top level leaves
    # room for other image kinds (e.g. lower-level radars) as sibling folders.
    _zip(lib.DIST / "images.zip", [(p, f"radars/{p.name}") for p in radars])

    # navs.zip: nav meshes, flat.
    _zip(lib.DIST / "navs.zip", [(p, p.name) for p in navs])

    # geometry.zip: collision meshes for line-of-sight, flat.
    _zip(lib.DIST / "geometry.zip", [(p, p.name) for p in meshes])

    by_archive = {
        "images.zip": sorted(p.stem for p in base_radars),
        "navs.zip": sorted(p.stem for p in navs),
        "geometry.zip": geometry_maps(lib.DIST / "geometry.zip",
                                      REQUIRED_GEOMETRY if release else frozenset()),
    }
    movement = sorted((lib.BUILD / "movement").glob("*.movement"))
    if movement or release:
        archive = lib.DIST / "movement.zip"
        _zip(archive, [(p, p.name) for p in movement])
        required = frozenset(by_archive["geometry.zip"]) if release else frozenset()
        by_archive[archive.name] = geometry_maps(archive, required, suffix=".movement",
                                                 expected_magic=MOVEMENT_MAGIC)
    if map_data.exists():
        (lib.DIST / "map_data.json").write_bytes(map_data.read_bytes())

    artifacts = {
        name: {"sha256": _sha256(lib.DIST / name), "bytes": (lib.DIST / name).stat().st_size,
               "maps": members}
        for name, members in by_archive.items()
    }
    callouts = lib.BUILD / "callouts.json"
    if callouts.is_file():
        callout_maps = sorted(json.loads(callouts.read_bytes()))
        if release and not set(by_archive["geometry.zip"]) <= set(callout_maps):
            raise ValueError("callouts.json is missing one or more geometry maps")
        (lib.DIST / callouts.name).write_bytes(callouts.read_bytes())
        artifacts[callouts.name] = {"sha256": _sha256(callouts), "bytes": callouts.stat().st_size,
                                   "maps": callout_maps}
    elif release:
        raise ValueError("missing callouts.json")
    maps = sorted({name for asset in artifacts.values() for name in asset["maps"]})
    manifest = {
        "release_key": key,              # what the release is tagged with (= client_version)
        "client_version": versions["client_version"],
        "server_version": versions["server_version"],
        "patch_version": versions["patch_version"],
        "source_revision": versions["source_revision"],
        "version_date": versions["version_date"],  # Valve's build date (steam.inf)
        "version_time": versions["version_time"],
        "buildid": versions["buildid"],  # Steam depot build (null on local runs)
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "maps": maps,
        "artifacts": artifacts,
    }
    (lib.DIST / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))

    lib.log(
        f"packaged {len(radars)} radars, {len(navs)} navs, {len(meshes)} meshes "
        f"for ClientVersion {key} (buildid {versions['buildid']}, "
        f"SourceRevision {versions['source_revision']})"
    )
    print(key)  # so CI can capture the release tag
    return key


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", help="override the release key (default: steam.inf ClientVersion)")
    ap.add_argument("--release", action="store_true", help="require all supported visibility maps")
    args = ap.parse_args()
    package(args.version, release=args.release)


if __name__ == "__main__":
    main()
