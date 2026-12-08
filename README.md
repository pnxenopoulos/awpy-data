# awpy-data

Build pipeline for the Counter-Strike 2 **map assets** that
[Awpy](https://github.com/pnxenopoulos/awpy) consumes — map **images**,
collision **meshes** (for line-of-sight), **nav** meshes, and the `map_data`
coordinate table — published as **GitHub Releases pinned to the CS2 `ClientVersion`**.

Awpy parses demos; it does not ship game files. This repo takes a Counter-Strike 2
install, discovers every playable map, extracts what Awpy needs straight from the
game's VPK archives, and packages it so Awpy can download and cache it on demand
(`awpy get ...`). Hosting is free and zero-ops: the bundle is small and rides on
GitHub Releases.

Only the **build scripts** live here. The assets themselves are produced from a
CS2 install (in CI, or on your own machine) — see [Licensing](#licensing).

## Contents

- [What it produces](#what-it-produces) — the release artifacts
- [How it works](#how-it-works) — the five-stage pipeline
- [The scripts](#the-scripts) — what each one does, in detail
- [The work tree](#the-work-tree) — where intermediate files land
- [Collision meshes](#collision-meshes) — how geometry becomes line-of-sight
- [Tools](#tools) — steamcmd and Source2Viewer-CLI
- [Run it locally](#run-it-locally)
- [Continuous integration](#continuous-integration)
- [Coordinates & conventions](#coordinates--conventions)
- [Open questions](#open-questions--to-verify-on-a-real-run)
- [Licensing](#licensing)

## What it produces

Each release is tagged with the game's **`ClientVersion`** (e.g. `2000873`, read
from `steam.inf`) and contains one file per asset type, so a consumer downloads
only what it needs:

| Artifact | Contents |
| --- | --- |
| `images.zip` | `radars/<map>.png` per map, plus `radars/<map>_lower.png` for multi-level maps (Nuke, Vertigo, Train) |
| `navs.zip` | `<map>.nav` — raw nav-mesh bytes, flat |
| `geometry.zip` | `<map>.mesh` — decimated collision geometry for line-of-sight (Awpy `AWMH` format), flat |
| `movement.zip` | `<map>.movement` contains full-resolution static world collision for player movement (Awpy `AWMV` format). |
| `map_data.json` | Per-map world→radar transform (`pos_x`, `pos_y`, `scale`, `rotate`, `zoom`, …) — the one canonical copy, at the release root |
| `callouts.json` | In-game place names and convex hulls from each map's `env_cs_place` entities. An empty list means the map has no place volumes. |
| `manifest.json` | Version identifiers + map list + per-zip `sha256`/size (see below) |

The `manifest.json` records every version identifier for the build, so consumers
can match on whichever they have:

| Field | Source | Example |
| --- | --- | --- |
| `release_key` | the tag this release is pinned to (= `client_version`) | `2000873` |
| `client_version` / `server_version` | `steam.inf` (normally identical) | `2000873` |
| `patch_version` | `steam.inf` (dotted) | `1.41.6.9` |
| `source_revision` | `steam.inf` — engine Perforce changelist | `10812696` |
| `version_date` / `version_time` | `steam.inf` — when Valve shipped the build | `Jul 09 2026` / `13:32:20` |
| `buildid` | Steam depot build (steamcmd); `null` on local runs | `24134959` |
| `generated_at` | when *this* bundle was built (UTC) | `2026-07-10T…` |

`maps` is the union of map names across the archives, not a promise that each
map has every asset. Read `artifacts["geometry.zip"]["maps"]` to find maps with
visibility geometry. The entries for `navs.zip` and `images.zip` list their maps
in the same way; lower-level radars count under the base map.

Releases are pinned to `ClientVersion` because it's always readable from an
install (no steamcmd needed) and is the human-facing game version. The
`SourceRevision` and `buildid` are recorded alongside it for finer-grained or
demo-side matching.

## How it works

Run `python3 scripts/build_callouts.py --cs2-dir "/path/to/CS2"` to build the
callout file on its own. Each map lists its hulls in entity order. Each hull has a
`name` and a list of world-space `planes`. A point is inside when
`nx*x + ny*y + nz*z <= distance` for every plane `[nx, ny, nz, distance]`.

Five stages turn a game install into that bundle:

```
fetch  ──▶  extract  ──▶  map_data  ──▶  geometry  ──▶  package  ──▶  release
```

| Stage | Script | What it does |
| --- | --- | --- |
| **fetch** | `fetch_game_files.py` | Install CS2 anonymously via steamcmd, or point at a local install |
| **extract** | `extract_assets.py` | Discover every map; pull radar, nav, overview, and `world_physics` glTF out of the VPKs |
| **map_data** | `build_map_data.py`, `build_callouts.py` | Read overview transforms and named places. Assemble the radar and nav files. |
| **geometry** | `process_geometry.py` | glTF → occluder-filtered, welded, decimated `.mesh` |
| **package** | `package_release.py` | Zip per asset type + write `manifest.json` |

`pipeline.py` runs all five in order. `game_version.py` supplies the Steam
`buildid` used as the CI change-gate, while the release itself is pinned to the
`ClientVersion` read from `steam.inf`. The CI workflow runs the whole thing on a
schedule and only cuts a release when the build changed.

## The scripts

Everything is **standard-library Python 3.11+** — no third-party packages, no
`pip install`. The heavy lifting is delegated to two external binaries (steamcmd
and Source2Viewer-CLI). The scripts import each other but nothing else, and
awpy-data does **not** depend on Awpy.

### `lib.py` — shared config and helpers

The single source of truth for *everything that depends on how Valve lays out
the game files*: which VPK holds what, the internal file paths inside those VPKs,
the external tool names, and the work-tree layout. Centralizing it means one real
run against a live install is enough to correct any wrong assumption in one place
(items not yet confirmed are marked `TODO(verify)`).

It defines:

- **Work-tree paths** — `WORK` (`.work/`, override with `AWPY_DATA_WORK`),
  `GAME_DIR`, `EXTRACTED`, `BUILD`, `DIST`, `TOOLS` (override with
  `AWPY_DATA_TOOLS`).
- **Valve layout** — `CSGO` (`game/csgo`), `STEAM_INF`, `PAK_VPK`
  (`pak01_dir.vpk`, the main content archive), `MAP_VPK(m)` (`maps/<m>.vpk`, the
  per-map archive), and the internal paths formatted per map: `RADAR_VTEX`,
  `OVERVIEW_TXT`, `NAV_FILE`, `WORLD_PHYS`. `MAP_EXCLUDE` skips menu/preview
  scenes.
- **Helpers** — `log()`, `run()` (echoes the command, raises on failure),
  `find_tool()` (resolves a binary from an env override, then `./tools`, then
  `PATH`), and `cs2_root()` (where the pipeline reads the game from).

### `game_version.py` — the release key

The Steam `buildid` of the `public` branch is the authoritative version: it
bumps on every CS2 update and can be read **without downloading the game**.
`buildid_from_steamcmd()` runs `steamcmd +login anonymous +app_info_update 1
+app_info_print 730` and regexes the `buildid`/`timeupdated` out of the public
branch. That lets CI gate on the version before paying for the multi-GB install.

```sh
python3 scripts/game_version.py --key      # -> 14028539   (CI uses this)
python3 scripts/game_version.py            # -> JSON {buildid, timeupdated}
```

`--from-install <dir>` falls back to `steam.inf`'s `ClientVersion` for a machine
that has the game but no steamcmd (note: `ClientVersion` != `buildid`).

### `fetch_game_files.py` — get the game files

Two modes:

- **`--cs2-dir <path>`** — use an existing local install. No download; it
  validates the directory looks like CS2 (`steam.inf` present) and records the
  path in `.work/cs2_root.txt`. Everything downstream reads through that pointer.
  A pointer file (rather than a symlink) is used so this works on **Windows**
  too, where creating a symlink needs a privilege stock accounts lack.
- **default** — install CS2 anonymously with steamcmd (`+force_install_dir
  +login anonymous +app_update 730`). No Steam account, ownership, or secrets
  required; CS2's content (app 730) is free via `login anonymous`. It first
  clears any stale `--cs2-dir` pointer so `cs2_root()` resolves to the fresh
  install.

### `extract_assets.py` — pull raw assets from the VPKs

`discover_maps()` lists `game/csgo/maps/*.vpk` (minus `MAP_EXCLUDE`), so the map
set is whatever the install actually ships — no hand-maintained list. For each
map it runs Source2Viewer-CLI once per asset kind into a temp directory, then
picks the produced file out by extension (VRF mirrors the VPK's internal folder
structure and the decompiled name isn't fully predictable). It extracts four
things:

| Kind | Source VPK | Internal path | Output |
| --- | --- | --- | --- |
| geometry | `maps/<map>.vpk` | `world_physics.vmdl_c` | `<map>.glb` (glTF, decompiled, materials kept) |
| radar | `pak01_dir.vpk` | `<map>_radar_psd.vtex_c` | `<map>.png` (decompiled) |
| overview | `pak01_dir.vpk` | `overviews/<map>.txt` | `<map>.txt` (KV, extracted as-is) |
| nav | `maps/<map>.vpk` | `<map>.nav` | `<map>.nav` (raw bytes) |

Materials are kept on the geometry export (`--gltf_export_materials`) because the
occluder filter downstream keys off the physics material names. A per-map failure
is logged so extraction can continue. A missing required mesh blocks publication.

### `build_map_data.py` — the coordinate table and artifact tree

Contains a tiny **KeyValues (KV1) parser** (`_tokenize` + `parse_kv`) for the
overview files. `map_data_from_overview()` pulls out `pos_x`, `pos_y`, `scale`,
`rotate`, and `zoom` — the numbers that let Awpy convert world coordinates to
radar pixels — and passes through a `verticalsections` block when present
(multi-level maps like Nuke and Vertigo). `build()` discovers the maps that were
extracted, **recreates** the `build/` tree (radars + nav copied in), and writes
`build/map_data.json`. Run this script before you build callouts or collision meshes.

### `process_geometry.py` — glTF → compact line-of-sight mesh

Turns each `world_physics` glTF into a small `.mesh` in Awpy's `AWMH` format. The
raw physics export is a ~300 MB unwelded triangle soup with positions, normals,
and texcoords; visibility needs only positions, and only the real occluders. So:

1. **drop non-occluders** — primitives whose material name matches
   `DROP_SUBSTRINGS` (player/grenade clips, sky, glass, windows, bullet-pass
   railings);
2. **keep POSITION only**;
3. **weld** duplicate vertices into an indexed mesh;
4. **decimate** by vertex clustering (unless `--no-decimate`); and
5. **write** a compact little-endian binary.

`batch()` converts each physics export into two files. The visibility file is
`build/geometry/<map>.mesh`. The movement file is
`build/movement/<map>.movement`. The movement file keeps the
original triangle positions, including player clips and glass. It excludes
the grenade-only clip group. It uses the mesh layout below with the magic bytes
`AWMV`. To build one movement file, supply `--input`, `--output`, and `--movement`.

The visibility file uses the following `AWMH` layout.

```
magic    4 bytes  b"AWMH"
version  u32      = 1
n_verts  u32
n_tris   u32
verts    n_verts * 3 * f32   (x, y, z; Hammer units, Z-up)
tris     n_tris  * 3 * u32   (vertex indices)
```

Awpy's Rust `geometry` module reads this exact format independently and guards on
the magic + version, so a layout change fails loudly rather than silently.

### `package_release.py` — bundle and manifest

Resolves the release key — the `steam.inf` `ClientVersion` (override with
`--version`) — then produces the release files under `dist/`: `images.zip`
(`radars/<map>.png`), `navs.zip`, `geometry.zip`, `movement.zip`, `map_data.json`, `callouts.json`,
and `manifest.json`. The manifest records every version identifier
(`client_version`, `server_version`, `patch_version`, `source_revision`,
`version_date`/`version_time`, and `buildid`), a UTC `generated_at` timestamp, the
map list, and each zip's `sha256` and size. It prints the key on stdout so CI can
capture it as the release tag. Use `--release` to check the finished
`geometry.zip` and `movement.zip` for all required collision maps before publishing. Partial
local builds can omit that flag. Both modes check mesh headers, counts and sizes.

### `pipeline.py` — run it all

Orchestrates fetch → extract → map_data → geometry → package for every map.
`--cs2-dir`, `--version`, `--maps`, `--grid`, and `--no-decimate` tune the run;
`--skip-fetch` / `--skip-extract` / `--skip-mapdata` / `--skip-geometry` /
`--skip-package` let you re-run just the stages you're iterating on.

### `install_tools.sh`

Downloads a pinned Linux x64 build of Source2Viewer-CLI into `./tools/`
(override the version with `S2V_VERSION`). It's a self-contained binary — no .NET
runtime needed. steamcmd is handled separately (a setup action in CI, or your
system package manager locally).

## The work tree

Everything intermediate lands under `.work/` (git-ignored; move it with
`AWPY_DATA_WORK`):

```
.work/
├── cs2_root.txt         # written by --cs2-dir: the install path the pipeline reads
├── game/                # steamcmd install target (Steam layout: game/csgo/...)
├── extracted/           # raw per-map files pulled straight from the VPKs
│   ├── geometry/<map>.glb
│   ├── radars/<map>.png
│   ├── overviews/<map>.txt
│   └── nav/<map>.nav
├── build/               # assembled artifact tree
│   ├── radars/<map>.png
│   ├── nav/<map>.nav
│   ├── geometry/<map>.mesh
│   ├── movement/<map>.movement
│   ├── map_data.json
│   └── callouts.json
└── dist/                # the release bundle (images.zip, navs.zip, geometry.zip,
                         #   movement.zip, map_data.json, callouts.json, manifest.json)
```

## Collision meshes

`extract_assets.py` exports each map's `world_physics.vmdl_c` to glTF with
`--gltf_export_materials` (VRF names materials by collision group, e.g.
`physics_group_metal` or `physics_npcclip_playerclip`). `process_geometry.py`
then drops the non-occluders, keeps positions only, welds duplicate vertices, and
**decimates** by vertex clustering — snapping vertices to a grid and merging each
cell to one point. A wall occludes a sightline the same whether it has 5,000
triangles or 20.

The default 8-unit grid takes Inferno from **2.5M → 0.55M** triangles (**~4 MB**)
while changing **<0.1%** of line-of-sight answers over 200k random rays.
Decimation is approximate (it can shift a surface by up to a cell and open
pinhole gaps), so the grid is kept small relative to wall thickness; when tuning,
compare LOS against a `--no-decimate` mesh. Awpy's Rust `geometry` module loads
the `.mesh`, builds a BVH, and answers `is_visible(a, b)` in well under a
microsecond.

## Tools

- **[steamcmd](https://developer.valvesoftware.com/wiki/SteamCMD)** — installs
  CS2 (app 730) via `login anonymous`. No account, no ownership, no secrets.
- **[Source2Viewer-CLI](https://github.com/ValveResourceFormat/ValveResourceFormat)**
  (ValveResourceFormat) — decompiles Source 2 resources (`.vtex_c` → PNG),
  exports models to glTF, and extracts files from VPKs. Self-contained binary.

Install Source2Viewer-CLI into `./tools/`:

```sh
bash scripts/install_tools.sh
```

## Run it locally

The easy path — point the pipeline at an install you already have (no download,
works on Windows/macOS/Linux):

```sh
bash scripts/install_tools.sh
python3 scripts/pipeline.py \
  --cs2-dir "~/.steam/steam/steamapps/common/Counter-Strike Global Offensive"
# outputs land in .work/dist/
```

Or let steamcmd install CS2 anonymously (large download), then iterate on the
later stages without redoing the expensive ones:

```sh
python3 scripts/pipeline.py                                  # fetch + everything
python3 scripts/pipeline.py --skip-fetch --skip-extract      # rebuild from extracted files
python3 scripts/pipeline.py --skip-fetch --skip-extract --skip-mapdata --grid 4   # retune meshes only
```

Only stdlib Python (3.11+) is required; the two tools do the rest.

## Continuous integration

`.github/workflows/build-assets.yml` runs on `ubuntu-latest`, on a daily
schedule (and on demand):

1. **Read the Steam `buildid`** from `steamcmd app_info_print` — no download yet.
2. **Gate**: compare it to the `buildid` recorded in the latest release's
   `manifest.json`; if they match, this build is already released — stop.
   (`buildid` is the only value readable before the multi-GB install; the release
   is tagged by `ClientVersion`, known only post-install, and carries the
   `buildid` in its manifest — so no separate marker tag is needed.) Scheduled
   runs are therefore a cheap no-op until Valve ships an update.
3. **On a new build**: install CS2 anonymously, extract, build `map_data`,
   process geometry, package, and `gh release create` the artifacts under the
   `ClientVersion` tag (title `awpy-data-<ClientVersion>`). (A `free-disk-space`
   step is included but commented out — enable it if a runner runs short; a full
   CS2 install is large and hosted Linux runners
   start tight.)

No secrets are needed — anonymous steamcmd and the built-in `GITHUB_TOKEN` cover
everything. If disk space ever proves insufficient, switch the job to a
self-hosted runner with CS2 installed and pass `--cs2-dir` (skipping fetch).

To repair the current release without waiting for a new Steam build, run:

```sh
gh workflow run build-assets.yml --ref main -f force_rebuild=true
```

This bypasses only the unchanged-build check. It builds from the current Steam
install, checks the archive, and replaces the assets if the ClientVersion tag
already exists. It does not rebuild historical versions. After replacement,
refresh a cached copy with `awpy.data.update(version=CLIENT_VERSION, force=True)`.

## Coordinates & conventions

- Geometry coordinates **pass through unchanged**: the physics mesh stores positions in
  **Hammer units, Z-up** — the same frame as demo world positions — so no
  transform is applied.
- `map_data.json` carries each map's overview transform; Awpy uses it to project
  world coordinates onto the radar image.
- `process_geometry.py` requires a little-endian host (the `.mesh` is written
  little-endian).

## Open questions / to verify on a real run

Confirmed against real data: the `world_physics` glTF export path and its
material tags (so `geometry.zip` is validated end to end), the Source2Viewer-CLI
flags, and that maps come from `game/csgo/maps/*.vpk`. Still `TODO(verify)` in
`scripts/lib.py`:

- **Radar & overview VPK paths** — The exact internal locations of the radar
  `.vtex_c` (`RADAR_VTEX`), the overview KV (`OVERVIEW_TXT`), and the nav
  (`NAV_FILE`) need a real run to confirm.
- **Multi-level maps** — Some maps ship a second `<map>_lower.png`
  radar. `map_data.json` passes through
  `verticalsections` (the altitude bands that select which image to show); the
  world→pixel transform is shared between the two images.
- **Overview format** — The parser assumes legacy KV1; add a branch if CS2 emits KV3.
- **Axis signs** — Meshes are in Hammer units, Z-up, with X/Y aligned
  to demo world coords directly (no flip). Verified against known de_inferno
  sightlines — a clear and an occluded pair to the same target both resolved
  correctly.

## Licensing

The **build scripts in this repository** are released under the
[MIT License](LICENSE).

The **game assets** these scripts extract and package — radar images, nav
meshes, collision geometry, and overview data — are the property of **Valve
Corporation**. They are not owned by this project and remain subject to Valve's
copyright and terms. Nothing here is affiliated with or endorsed by Valve.
Redistributing such assets for community tooling is long-established practice (as
the original Awpy did), but they remain Valve's. This repo ships only the
*scripts*; the assets are produced from a CI (or your own) CS2 install.

This project exists to prepare the map assets used by
**[Awpy](https://github.com/pnxenopoulos/awpy)**, the Counter-Strike 2 demo
parsing library.
