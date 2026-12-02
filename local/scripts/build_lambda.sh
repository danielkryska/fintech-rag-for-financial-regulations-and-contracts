#!/usr/bin/env bash
# Build the file-service and authorizer Lambda artifact from backend/src/rag.
#
# The artifact contains the whole `rag` package plus its runtime dependencies, so
# one zip serves both handlers:
#   rag.file_service.main.lambda_handler
#   rag.authorizer.main.lambda_handler
#
# The local MiniStack runtime is Python 3.13 on musl, so the default target is
# x86_64-unknown-linux-musl / 3.13. For a real AWS Lambda (python3.12, glibc) run:
#   LAMBDA_PLATFORM=x86_64-manylinux_2_28 LAMBDA_PYTHON_VERSION=3.12 make lambda-build
#
# The build directory is gitignored; no artifact or dependency is committed.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
uv="${1:-}"

if [[ -z "$uv" ]]; then
  uv="$(command -v uv 2>/dev/null || true)"
fi
if [[ -z "$uv" ]]; then
  uv="$(ls "$HOME"/AppData/Local/Packages/PythonSoftwareFoundation.Python.*/LocalCache/local-packages/Python*/Scripts/uv.exe 2>/dev/null | head -n 1 || true)"
fi
if [[ -z "$uv" || ! -x "$uv" ]]; then
  echo "lambda-build: uv not found; pass it as the first argument or install uv" >&2
  exit 1
fi

platform="${LAMBDA_PLATFORM:-x86_64-unknown-linux-musl}"
python_version="${LAMBDA_PYTHON_VERSION:-3.13}"
requirements="$root/local/scripts/lambda-requirements.txt"
source_dir="$root/backend/src/rag"
out_dir="$root/local/build/lambda"
stage="$out_dir/stage"
zip_path="$out_dir/rag-backend.zip"
stamp="$out_dir/.stamp"

mkdir -p "$out_dir"

if [[ -f "$zip_path" && -f "$stamp" ]] \
  && [[ -z "$(find "$source_dir" "$requirements" "$root/local/scripts/build_lambda.sh" -newer "$stamp" -print -quit)" ]]; then
  echo "lambda-build: up to date: $zip_path"
  exit 0
fi

rm -rf "$stage"
mkdir -p "$stage"

echo "lambda-build: installing dependencies for python $python_version / $platform"
"$uv" pip install --target "$stage" --python-platform "$platform" --python-version "$python_version" -r "$requirements"

echo "lambda-build: adding backend source"
cp -r "$source_dir" "$stage/rag"
find "$stage" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$stage" -type f -name '*.pyc' -delete

python -I - "$stage" "$zip_path" <<'PY'
import os
import sys
import zipfile

stage, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for root, dirs, files in os.walk(stage):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            path = os.path.join(root, name)
            arcname = os.path.relpath(path, stage).replace(os.sep, "/")
            archive.write(path, arcname)
print(f"lambda-build: wrote {out} ({os.path.getsize(out) / 1048576:.1f} MB)")
PY

touch "$stamp"
