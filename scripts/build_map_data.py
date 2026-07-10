"""Assemble the final artifact tree and build map_data.json.

Reads the raw files from EXTRACTED and produces BUILD:

    build/radars/<map>.png
    build/nav/<map>.nav
    build/map_data.json      # per-map coordinate transform (pos_x/pos_y/scale)

map_data.json is what lets Awpy convert world coordinates to radar pixels. The
values come from each map's KV1 overview file. Multi-level maps (Nuke, Vertigo)
carry a ``verticalsections`` block, which we pass through so the plotting layer
can split levels by altitude.

    python3 scripts/build_map_data.py
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import lib

# --- Minimal Valve KeyValues (KV1) parser ------------------------------------
# Overview files are simple KV1: quoted tokens, { } blocks, // comments.


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif c in "{}":
            tokens.append(c)
            i += 1
        elif c == '"':
            i += 1
            start = i
            while i < n and text[i] != '"':
                i += 1
            tokens.append(text[start:i])
            i += 1
        else:
            start = i
            while i < n and text[i] not in ' \t\r\n{}"':
                i += 1
            tokens.append(text[start:i])
    return tokens


def parse_kv(text: str) -> dict:
    tokens = _tokenize(text)
    pos = 0

    def block() -> dict:
        nonlocal pos
        obj: dict = {}
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return obj
            key = tok
            pos += 1
            if pos < len(tokens) and tokens[pos] == "{":
                pos += 1
                obj[key] = block()
            else:
                obj[key] = tokens[pos] if pos < len(tokens) else ""
                pos += 1
        return obj

    return block()


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def map_data_from_overview(overview: dict) -> dict:
    # The KV root is { "<mapname>": { ...fields... } }; take the inner block.
    inner = next((v for v in overview.values() if isinstance(v, dict)), overview)
    data = {
        "pos_x": _num(inner.get("pos_x")),
        "pos_y": _num(inner.get("pos_y")),
        "scale": _num(inner.get("scale")),
        "rotate": _num(inner.get("rotate")),
        "zoom": _num(inner.get("zoom")),
    }
    if "verticalsections" in inner:  # multi-level maps (Nuke, Vertigo, ...)
        data["verticalsections"] = inner["verticalsections"]
    return data


def extracted_maps() -> list[str]:
    """Map names present in EXTRACTED, across all asset types."""
    names: set[str] = set()
    for sub, ext in (("radars", ".png"), ("overviews", ".txt"),
                     ("nav", ".nav"), ("geometry", ".glb")):
        for p in (lib.EXTRACTED / sub).glob(f"*{ext}"):
            if p.stem.endswith("_lower"):
                continue  # a lower-level radar belongs to its base map
            names.add(p.stem)
    return sorted(names)


def build(maps: list[str] | None = None) -> dict:
    if maps is None:
        maps = extracted_maps()
    if lib.BUILD.exists():
        shutil.rmtree(lib.BUILD)
    (lib.BUILD / "radars").mkdir(parents=True, exist_ok=True)
    (lib.BUILD / "nav").mkdir(parents=True, exist_ok=True)

    map_data: dict[str, dict] = {}
    for m in maps:
        radar = lib.EXTRACTED / "radars" / f"{m}.png"
        nav = lib.EXTRACTED / "nav" / f"{m}.nav"
        overview = lib.EXTRACTED / "overviews" / f"{m}.txt"

        if radar.exists():
            shutil.copy(radar, lib.BUILD / "radars" / f"{m}.png")
        radar_lower = lib.EXTRACTED / "radars" / f"{m}_lower.png"
        if radar_lower.exists():  # multi-level maps (Nuke, Vertigo, Train)
            shutil.copy(radar_lower, lib.BUILD / "radars" / f"{m}_lower.png")
        if nav.exists():
            shutil.copy(nav, lib.BUILD / "nav" / f"{m}.nav")
        if overview.exists():
            try:
                map_data[m] = map_data_from_overview(parse_kv(overview.read_text(errors="replace")))
            except Exception as exc:  # noqa: BLE001 - a bad overview shouldn't kill the run
                lib.log(f"map_data: failed to parse overview for {m}: {exc}")
        else:
            lib.log(f"map_data: no overview for {m}")

    (lib.BUILD / "map_data.json").write_text(json.dumps(map_data, indent=2, sort_keys=True))
    lib.log(f"map_data.json: {len(map_data)} maps")
    return map_data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.parse_args()
    build()  # discover maps from what was extracted


if __name__ == "__main__":
    main()
