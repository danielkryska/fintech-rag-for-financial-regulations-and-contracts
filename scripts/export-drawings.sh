#!/usr/bin/env bash
# Re-export every architecture/**/*.drawio to PNG at --scale 3 (long edge >= 4000 px).
#
# The draw.io desktop CLI is the only supported exporter. Install it with
#   winget install --id JGraph.Draw -e
# and either put it on PATH or set DRAWIO_BIN.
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

bin="$(find_bin)" || {
  echo "draw.io CLI not found. Install it (winget install --id JGraph.Draw -e) or set DRAWIO_BIN." >&2
  exit 1
}

count=0
while IFS= read -r -d '' file; do
  out="${file%.drawio}.png"
  "$bin" --export --format png --scale 3 --border 10 --output "$out" "$file" >/dev/null
  count=$((count + 1))
  printf '%s -> %s\n' "${file#"$root"/}" "${out#"$root"/}"
done < <(find "$root/architecture" -name '*.drawio' -print0 | sort -z)

printf 'exported %d drawings\n' "$count"
