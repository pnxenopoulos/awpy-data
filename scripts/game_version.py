"""Determine the CS2 build id — the pipeline's release key.

The Steam ``buildid`` of the ``public`` branch is the authoritative version: it
increments on every CS2 update and can be read *without downloading the game*,
so CI can gate on it before the expensive install.

    python3 scripts/game_version.py            # -> JSON {buildid, timeupdated}
    python3 scripts/game_version.py --key      # -> 14028539   (used by CI)

``--from-install <dir>`` falls back to steam.inf's ClientVersion for a machine
that has CS2 but no steamcmd (note: ClientVersion != buildid).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import lib

# Mirrors the reference workflow's regex over `app_info_print 730` output.
_BUILDID_RE = re.compile(
    r'"branches"\s*\{\s*"public"\s*\{\s*"buildid"\s*"(\d+)"\s*"timeupdated"\s*"(\d+)"'
)


def buildid_from_steamcmd() -> tuple[str, str]:
    """Return (buildid, timeupdated) for the public branch via anonymous steamcmd."""
    steamcmd = lib.find_tool(lib.STEAMCMD, "STEAMCMD")
    # +app_info_update 1 forces a metadata refresh so buildid isn't stale/empty.
    proc = lib.run(
        [steamcmd, "+login", "anonymous", "+app_info_update", "1",
         "+app_info_print", lib.CS2_APP_ID, "+logoff", "+quit"],
        capture_output=True, text=True,
    )
    match = _BUILDID_RE.search(proc.stdout)
    if not match:
        raise SystemExit("could not find public buildid in app_info_print output")
    return match.group(1), match.group(2)


def read_steam_inf(cs2_dir: Path) -> dict[str, str]:
    path = Path(cs2_dir) / lib.STEAM_INF
    if not path.exists():
        raise SystemExit(f"steam.inf not found at {path}; is CS2 installed?")
    info: dict[str, str] = {}
    for line in path.read_text(errors="replace").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            info[key.strip()] = value.strip()
    return info


def versions_from_install(cs2_dir: Path) -> dict[str, str | None]:
    """The version identifiers we pin releases on, read from steam.inf.

    ``ClientVersion``/``ServerVersion`` are the game's client/server version
    (normally identical) and ``SourceRevision`` is the engine changelist. These
    are always present in an install, unlike the demo header's build_num.
    """
    info = read_steam_inf(cs2_dir)
    return {
        "client_version": info.get("ClientVersion"),
        "server_version": info.get("ServerVersion"),
        "patch_version": info.get("PatchVersion"),
        "source_revision": info.get("SourceRevision"),
        # Valve's build date/time for this version (when the game shipped),
        # distinct from when we build the assets. Useful for date-timeline matching.
        "version_date": info.get("VersionDate"),
        "version_time": info.get("VersionTime"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--key", action="store_true", help="print only the build id")
    ap.add_argument(
        "--from-install", type=Path,
        help="read steam.inf ClientVersion from an install instead of steamcmd",
    )
    args = ap.parse_args()

    if args.from_install:
        info = read_steam_inf(args.from_install)
        key = info.get("ClientVersion", "")
        print(key if args.key else json.dumps({"client_version": key, **info}, indent=2))
        return

    buildid, timeupdated = buildid_from_steamcmd()
    if args.key:
        print(buildid)
    else:
        print(json.dumps({"buildid": buildid, "timeupdated": timeupdated}, indent=2))


if __name__ == "__main__":
    main()
