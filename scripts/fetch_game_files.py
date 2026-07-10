"""Get the CS2 files the pipeline needs into the work tree.

Two modes:

  --cs2-dir <path>   Point at an existing local CS2 install. No download; we
                     record its path so the rest of the pipeline reads from it.
                     Use this when you already have the game (e.g. running the
                     pipeline on your own machine). Works on Windows too.

  (default)          Install CS2 anonymously with steamcmd. No Steam account,
                     no credentials, no game ownership required -- CS2's content
                     (app 730) is available via `login anonymous`.

The anonymous install is large, so the caller (CI) should gate on the build id
first (see game_version.py) and only fetch when it changed.

    python3 scripts/fetch_game_files.py --cs2-dir "~/.steam/steam/steamapps/common/Counter-Strike Global Offensive"
    python3 scripts/fetch_game_files.py                # steamcmd anonymous install
"""

from __future__ import annotations

import argparse
from pathlib import Path

import lib


def use_local_install(install_dir: Path) -> None:
    install_dir = install_dir.expanduser().resolve()
    if not (install_dir / lib.STEAM_INF).exists():
        raise SystemExit(
            f"{install_dir} does not look like a CS2 install (missing {lib.STEAM_INF})"
        )
    # Record the path rather than symlinking GAME_DIR at it: a pointer file needs
    # no special privileges, so this works on Windows without Developer Mode.
    lib.WORK.mkdir(parents=True, exist_ok=True)
    lib.CS2_ROOT_POINTER.write_text(str(install_dir), encoding="utf-8")
    lib.log(f"using local install: {install_dir}")


def install_with_steamcmd() -> None:
    steamcmd = lib.find_tool(lib.STEAMCMD, "STEAMCMD")
    # Drop any stale --cs2-dir pointer so cs2_root() resolves to the fresh install.
    lib.CS2_ROOT_POINTER.unlink(missing_ok=True)
    lib.GAME_DIR.mkdir(parents=True, exist_ok=True)
    # force_install_dir must precede login; use an absolute path.
    lib.run([
        steamcmd,
        "+force_install_dir", lib.GAME_DIR,
        "+login", "anonymous",
        "+app_update", lib.CS2_APP_ID,
        "+quit",
    ])
    lib.log(f"installed CS2 into {lib.GAME_DIR}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--cs2-dir", type=Path,
        help="use an existing CS2 install instead of downloading",
    )
    args = ap.parse_args()

    if args.cs2_dir:
        use_local_install(args.cs2_dir)
    else:
        install_with_steamcmd()


if __name__ == "__main__":
    main()
