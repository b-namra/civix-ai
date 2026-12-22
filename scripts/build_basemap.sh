#!/usr/bin/env bash
# Build kathmandu.pmtiles: the Kathmandu Valley cut of a public Protomaps build.
#
#   scripts/build_basemap.sh                 # dry run: prints what would be downloaded
#   scripts/build_basemap.sh --download      # really download, verify, write the file
#
# Nothing large is fetched unless you pass --download. The dry run still reads the
# archive's header and directory (a few MB at most) to count tiles and bytes.
#
# Options:
#   --download        do the extraction (default is a dry run)
#   --date YYYYMMDD   Protomaps daily build to cut from (default: yesterday, UTC)
#   --source URL|PATH override the whole source (default https://build.protomaps.com/<date>.pmtiles)
#   --bbox W,S,E,N    default 85.18,27.57,85.56,27.83 (Kathmandu Valley)
#   --maxzoom N       default 15
#   --out PATH        default frontend/public/map/kathmandu.pmtiles
# Environment: PMTILES_BIN (path to the pmtiles CLI, default: pmtiles on PATH).
# The output is gitignored. Needs go-pmtiles >= 1.20: https://github.com/protomaps/go-pmtiles/releases
set -euo pipefail

bbox="85.18,27.57,85.56,27.83"
maxzoom=15
download=0
date_arg=""
source_arg=""
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="$repo_root/frontend/public/map/kathmandu.pmtiles"
pmtiles_bin="${PMTILES_BIN:-pmtiles}"

while [ $# -gt 0 ]; do
  case "$1" in
    --download) download=1 ;;
    --date) date_arg="${2:?--date needs a value}"; shift ;;
    --source) source_arg="${2:?--source needs a value}"; shift ;;
    --bbox) bbox="${2:?--bbox needs a value}"; shift ;;
    --maxzoom) maxzoom="${2:?--maxzoom needs a value}"; shift ;;
    --out) out="${2:?--out needs a value}"; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if ! command -v "$pmtiles_bin" >/dev/null 2>&1 && [ ! -x "$pmtiles_bin" ]; then
  echo "pmtiles CLI not found. Install it from https://github.com/protomaps/go-pmtiles/releases" >&2
  echo "or set PMTILES_BIN=/path/to/pmtiles." >&2
  exit 1
fi

if [ -z "$date_arg" ]; then
  date_arg="$(date -u -d yesterday +%Y%m%d 2>/dev/null || date -u -v-1d +%Y%m%d)"
fi
source="${source_arg:-https://build.protomaps.com/${date_arg}.pmtiles}"

echo "source : $source"
echo "bbox   : $bbox   maxzoom: $maxzoom"
echo "output : $out"

if [ "$download" -eq 0 ]; then
  echo "--- dry run (no tile data is downloaded) ---"
  "$pmtiles_bin" extract "$source" "$out" --bbox="$bbox" --maxzoom="$maxzoom" --dry-run
  echo "Re-run with --download to fetch it."
  exit 0
fi

mkdir -p "$(dirname "$out")"
tmp="${out}.part"
rm -f "$tmp"
trap 'rm -f "$tmp"' EXIT
"$pmtiles_bin" extract "$source" "$tmp" --bbox="$bbox" --maxzoom="$maxzoom"
"$pmtiles_bin" verify "$tmp"
mv "$tmp" "$out"
trap - EXIT
"$pmtiles_bin" show "$out" | sed -n 1,8p
echo "wrote $out ($(wc -c < "$out") bytes). It is gitignored; do not commit it."
