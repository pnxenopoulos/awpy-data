#!/usr/bin/env bash
# Download a pinned Linux x64 build of Source2Viewer-CLI into ./tools.
#
#   Source2Viewer-CLI <- ValveResourceFormat  (decompile .vtex_c, extract VPKs)
#
# It's a self-contained binary (no .NET runtime needed). Override the version
# with S2V_VERSION. steamcmd (used to install CS2) is handled separately -- via
# a setup action in CI, or your system package manager locally.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS_DIR="${AWPY_DATA_TOOLS:-$ROOT/tools}"
S2V_VERSION="${S2V_VERSION:-19.2}"

mkdir -p "$TOOLS_DIR"
cd "$TOOLS_DIR"

url="https://github.com/ValveResourceFormat/ValveResourceFormat/releases/download/${S2V_VERSION}/cli-linux-x64.zip"
echo "Downloading Source2Viewer-CLI ${S2V_VERSION} from ${url}"
curl -fsSL "$url" -o cli.zip
unzip -oq cli.zip
rm cli.zip
chmod +x Source2Viewer-CLI 2>/dev/null || true

echo "Installed Source2Viewer-CLI into $TOOLS_DIR"
