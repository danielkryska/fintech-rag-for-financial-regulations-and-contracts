#!/usr/bin/env bash
# Re-export every architecture/**/*.drawio to PNG.
#
# The draw.io desktop CLI is the only supported exporter. Install it with
#   winget install --id JGraph.Draw -e
# and either put it on PATH or set DRAWIO_BIN.
#
# draw.io renders a PNG into one canvas, and a canvas above roughly 2^25 pixels
# comes back with its lower part blank. Each drawing is therefore exported at the
# highest scale whose canvas stays under that cap; the long edge stays at least
# 4000 px so text is legible when zoomed.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"

find_bin() {
  local candidate
  for candidate in \
    "${DRAWIO_BIN:-}" \
    "drawio" \
    "draw.io" \
    "/c/Program Files/draw.io/draw.io.exe" \
    "${LOCALAPPDATA:-}/Programs/draw.io/draw.io.exe" \
    "/Applications/draw.io.app/Contents/MacOS/draw.io"; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

png_size() {
  python -c 'import struct,sys; d=open(sys.argv[1],"rb").read(24); print(*struct.unpack(">II", d[16:24]))' "$1" | tr -d '\r'
}

pick_scale() {
  python -c 'import math,sys; w,h=int(sys.argv[1]),int(sys.argv[2]); print(max(0.2, min(3.0, math.floor(10 * math.sqrt(32_000_000 / (w * h))) / 10)))' "$1" "$2" | tr -d '\r'
}

step_down() {
  python -c 'import sys; print(round(float(sys.argv[1]) - 0.1, 1))' "$1" | tr -d '\r'
}

bin="$(find_bin)" || {
  echo "draw.io CLI not found. Install it (winget install --id JGraph.Draw -e) or set DRAWIO_BIN." >&2
  exit 1
}

probe_dir="$root/local/build"
mkdir -p "$probe_dir"
probe="$probe_dir/.drawio-probe.png"
trap 'rm -f "$probe"' EXIT

count=0
while IFS= read -r -d '' file; do
  out="${file%.drawio}.png"
  "$bin" --export --format png --scale 1 --border 10 --output "$probe" "$file" >/dev/null
  read -r base_w base_h < <(png_size "$probe")

  scale="$(pick_scale "$base_w" "$base_h")"

  while :; do
    "$bin" --export --format png --scale "$scale" --border 10 --output "$out" "$file" >/dev/null
    read -r width height < <(png_size "$out")
    if [ $((width * height)) -le 33554432 ] || [ "$scale" = "0.2" ]; then
      break
    fi
    scale="$(step_down "$scale")"
  done

  count=$((count + 1))
  printf '%s -> %s (%sx%s at scale %s)\n' "${file#"$root"/}" "${out#"$root"/}" "$width" "$height" "$scale"
done < <(find "$root/architecture" -name '*.drawio' -print0 | sort -z)

printf 'exported %d drawings\n' "$count"
