"""Shared helpers and configuration for the awpy-data asset pipeline.

The pipeline turns a Counter-Strike 2 install (its VPK archives) into the map
assets Awpy consumes: radar images, nav meshes, and the ``map_data`` coordinate
table. It releases them keyed by CS2 **build id** (the Steam ``buildid`` of the
``public`` branch).

Everything that depends on *how Valve lays out the game files* — which VPK holds
what, the internal file paths, the external tool flags — is centralized here so
a single real run against a live install is enough to correct any of it in one
place. Items marked ``TODO(verify)`` have not yet been confirmed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# --- Work tree (git-ignored) -------------------------------------------------
# Override the root with AWPY_DATA_WORK.
WORK = Path(os.environ.get("AWPY_DATA_WORK", PROJECT_ROOT / ".work")).resolve()
GAME_DIR = WORK / "game"        # CS2 install target: <GAME_DIR>/game/csgo/... (Steam layout)
EXTRACTED = WORK / "extracted"  # flat, raw files pulled out of the VPKs
BUILD = WORK / "build"          # final artifact tree (radars/, nav/, map_data.json)
DIST = WORK / "dist"            # release bundle (images.zip, navs.zip, ...) + manifest
TOOLS = Path(os.environ.get("AWPY_DATA_TOOLS", PROJECT_ROOT / "tools")).resolve()

# --- Steam ------------------------------------------------------------------
CS2_APP_ID = 730  # Counter-Strike 2. Content is downloadable via `login anonymous`.

# --- Valve file-layout assumptions -------------------------------------------
# Paths relative to a CS2 install root (the dir that contains ``game/csgo``).
# Confirmed against the reference workflow: maps come from pak01_dir.vpk, nav
# from the maps/ directory, and the install root is <GAME_DIR>/game/csgo.
CSGO = Path("game") / "csgo"
STEAM_INF = CSGO / "steam.inf"          # KEY=VALUE build info (ClientVersion, ...)
PAK_VPK = CSGO / "pak01_dir.vpk"        # main content archive (radars, overviews)
def MAP_VPK(m: str) -> Path:            # per-map archive (holds the nav mesh)
    return CSGO / "maps" / f"{m}.vpk"

# Internal paths *inside* the VPKs, formatted per map with ``.format(map=...)``.
# TODO(verify): confirm these against a real install (see README "Open questions").
RADAR_VTEX = "panorama/images/overheadmaps/{map}_radar_psd.vtex_c"  # -> decompile to .png
RADAR_LOWER_VTEX = "panorama/images/overheadmaps/{map}_lower_radar_psd.vtex_c"  # lower level (Nuke/Vertigo/Train)
OVERVIEW_TXT = "resource/overviews/{map}.txt"                        # KV1 -> map_data
NAV_FILE = "maps/{map}.nav"                                          # raw nav bytes
WORLD_PHYS = "maps/{map}/world_physics.vmdl_c"                       # -> glTF -> .mesh

# A map .vpk whose name contains any of these is skipped (menu / preview scenes).
MAP_EXCLUDE = ("_preview", "_vanity", "lobby_", "graphics_")

# --- External tools ----------------------------------------------------------
# steamcmd (anonymous) installs CS2. Source2Viewer-CLI (ValveResourceFormat)
# decompiles .vtex_c -> .png and extracts files from VPKs. In CI, steamcmd comes
# from a setup action and Source2Viewer-CLI from install_tools.sh.
STEAMCMD = "steamcmd"
S2V = "Source2Viewer-CLI"


def log(msg: str) -> None:
    print(f"[awpy-data] {msg}", file=sys.stderr)


def run(cmd, **kwargs) -> subprocess.CompletedProcess:
    """Run a subprocess, echoing the command. Raises on non-zero exit."""
    printable = " ".join(str(c) for c in cmd)
    log(f"run: {printable}")
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def find_tool(name: str, env_var: str) -> Path:
    """Locate an external tool: env override, then ./tools, then PATH."""
    override = os.environ.get(env_var)
    if override and Path(override).exists():
        return Path(override)
    local = TOOLS / name
    if local.exists():
        return local
    on_path = shutil.which(name)
    if on_path:
        return Path(on_path)
    raise SystemExit(
        f"could not find {name!r}; set {env_var}, or install it (see README)"
    )


CS2_ROOT_POINTER = WORK / "cs2_root.txt"  # written by --cs2-dir mode; see cs2_root()


def cs2_root() -> Path:
    """The CS2 install root the pipeline reads from.

    ``fetch_game_files.py`` either installs into GAME_DIR (steamcmd) or, for
    ``--cs2-dir``, records the existing install's path in CS2_ROOT_POINTER. We
    use a pointer file rather than a symlink so local runs work on Windows too,
    where creating a symlink needs a privilege stock accounts lack. Everything
    downstream just calls this.
    """
    if CS2_ROOT_POINTER.exists():
        return Path(CS2_ROOT_POINTER.read_text(encoding="utf-8").strip())
    return GAME_DIR
