#!/usr/bin/env bash
# Stage the third-party Lambda dependencies that Terraform packs into a layer.
#
# Terraform owns both zips (`data "archive_file"` in the environment root): the
# handler zip is built from `backend/src/rag` directly, and the layer zip from the
# directory this script populates. Nothing here writes a zip.
#
# The layer carries dependencies only, so a handler change reships code, not the
# dependency tree, and one layer version serves every function that pins it. The
# wheel is built with `poetry build --format wheel`, then the wheel and its
# dependencies are installed into the staging directory with pip.
#
# The local MiniStack runtime is Python 3.13 on musl, so the default target is
# x86_64-unknown-linux-musl / 3.13. For a real AWS Lambda (python3.12, glibc) run:
#   LAMBDA_PLATFORM=x86_64-manylinux_2_28 LAMBDA_PYTHON_VERSION=3.12 make lambda-build
#
# The staging directory is gitignored; no artifact or dependency is committed.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
poetry="${1:-}"

if [[ -z "$poetry" ]]; then
  poetry="$(command -v poetry 2>/dev/null || true)"
fi
if [[ -z "$poetry" ]]; then
  poetry="$(ls "$HOME"/.local/bin/poetry.exe "$HOME"/AppData/Roaming/Python/Python*/Scripts/poetry.exe 2>/dev/null | head -n 1 || true)"
fi
if [[ -z "$poetry" || ! -x "$poetry" ]]; then
  echo "lambda-deps: Poetry not found; pass it as the first argument or install Poetry" >&2
  exit 1
fi

backend="$root/backend"
platform="${LAMBDA_PLATFORM:-x86_64-unknown-linux-musl}"
python_version="${LAMBDA_PYTHON_VERSION:-3.13}"
# Lambda layers add /opt/python to sys.path, so the archive must carry that prefix.
layer_root="$root/local/build/lambda/layer"
layer_stage="$layer_root/python"
stamp="$root/local/build/lambda/.stamp"

# pip takes wheel platform tags, not the uv-style target triples used for configuration.
case "$platform" in
  *musl*)
    arch="${platform%%-*}"
    pip_platforms=("musllinux_1_2_${arch}" "musllinux_1_1_${arch}")
    ;;
  x86_64-manylinux_2_28)
    pip_platforms=("manylinux_2_28_x86_64" "manylinux2014_x86_64")
    ;;
  aarch64-manylinux_2_28)
    pip_platforms=("manylinux_2_28_aarch64" "manylinux2014_aarch64")
    ;;
  x86_64-manylinux2014)
    pip_platforms=("manylinux2014_x86_64")
    ;;
  aarch64-manylinux2014)
    pip_platforms=("manylinux2014_aarch64")
    ;;
  *)
    pip_platforms=("$platform")
    ;;
esac
platform_args=()
for pip_platform in "${pip_platforms[@]}"; do
  platform_args+=(--platform "$pip_platform")
done

# The project pins Python 3.12; the emulator runs 3.13. Ignore the project's own
# Requires-Python for that local target only, while still checking each dependency.
python_args=()
if [[ "$python_version" != "3.12" ]]; then
  python_args+=(--ignore-requires-python)
fi

mkdir -p "$(dirname "$stamp")"

if [[ -f "$stamp" && -d "$layer_stage" ]] \
  && [[ -z "$(find "$backend/pyproject.toml" "$backend/poetry.lock" "$root/local/scripts/stage_lambda_deps.sh" -newer "$stamp" -print -quit)" ]]; then
  echo "lambda-deps: up to date: $layer_stage"
  exit 0
fi

rm -rf "$layer_root"
mkdir -p "$layer_stage"

echo "lambda-deps: building the backend wheel"
rm -f "$backend"/dist/rag-*.whl
(cd "$backend" && "$poetry" build --format wheel)
wheel="$(ls -t "$backend"/dist/rag-*.whl | head -n 1)"

if ! (cd "$backend" && "$poetry" run python -m pip --version >/dev/null 2>&1); then
  echo "lambda-deps: bootstrapping pip in the Poetry environment"
  (cd "$backend" && "$poetry" run python -m ensurepip --upgrade >/dev/null)
fi

pip_args=(
  --quiet
  --target "$layer_stage"
  "${platform_args[@]}"
  --python-version "$python_version"
  --implementation cp
  --only-binary=:all:
  "${python_args[@]}"
)

echo "lambda-deps: installing dependencies for python $python_version / $platform"
if [[ "$platform" == *musl* ]]; then
  # onnxruntime publishes no musllinux wheel, so the 3.13 emulator layer omits it
  # and the risk classifier degrades to the rules tier. The glibc AWS layer keeps it.
  requirements="$root/local/build/lambda/requirements.txt"
  (cd "$backend" && "$poetry" run python - "$wheel" "$requirements" <<'PY'
import email.parser
import sys
import zipfile

wheel, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(wheel) as archive:
    name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
    metadata = email.parser.Parser().parsestr(archive.read(name).decode())
requires = [
    line
    for line in metadata.get_all("Requires-Dist") or []
    if not line.lower().startswith("onnxruntime")
]
with open(out, "w", encoding="utf-8") as handle:
    handle.write("\n".join(requires) + "\n")
PY
  )
  (cd "$backend" && "$poetry" run python -m pip install "${pip_args[@]}" --no-deps "$wheel")
  (cd "$backend" && "$poetry" run python -m pip install "${pip_args[@]}" -r "$requirements")
else
  (cd "$backend" && "$poetry" run python -m pip install "${pip_args[@]}" "$wheel")
fi

if [[ ! -d "$layer_stage/rag" ]]; then
  echo "lambda-deps: the wheel did not install the rag package into $layer_stage" >&2
  exit 1
fi

rm -rf "$layer_stage/rag"
find "$layer_stage" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$layer_stage" -type f -name '*.pyc' -delete

if [[ -d "$layer_stage/rag" ]]; then
  echo "lambda-deps: the layer still contains the rag package" >&2
  exit 1
fi

# The PDF worker calls tiktoken at cold start; without a pre-seeded BPE cache it
# downloads cl100k_base at runtime, which the no-egress Lambda cannot do.
tiktoken_cache="$layer_root/tiktoken-cache"
mkdir -p "$tiktoken_cache"
if ! (cd "$backend" && TIKTOKEN_CACHE_DIR="$tiktoken_cache" "$poetry" run python -c \
  'import tiktoken; tiktoken.get_encoding("cl100k_base")'); then
  echo "lambda-deps: could not pre-seed the tiktoken cache into $tiktoken_cache" >&2
  exit 1
fi
if [[ -z "$(find "$tiktoken_cache" -type f -print -quit)" ]]; then
  echo "lambda-deps: the tiktoken cache is empty: $tiktoken_cache" >&2
  exit 1
fi

touch "$stamp"
echo "lambda-deps: staged $layer_stage"
echo "lambda-deps: staged the tiktoken cache $tiktoken_cache"
