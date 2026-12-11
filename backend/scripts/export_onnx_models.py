"""Export the guard and NLI classifiers to ONNX with pinned sources.

Sources (ADR-0013, A12):

- guard: ``protectai/deberta-v3-base-prompt-injection-v2`` (text classification)
- NLI:   ``cross-encoder/nli-deberta-v3-xsmall`` (text classification)

The export needs the pinned toolchain below and network access to the model
hub; neither is part of the worker image or the test suite:

    pip install torch transformers optimum[exporters] onnx

Both revisions are required, so a run can never float on ``main``:

    poetry run python scripts/export_onnx_models.py \
        --guard-revision <commit-or-tag> --nli-revision <commit-or-tag> \
        --output-dir dist/classifier-models

Writes ``guard/`` and ``nli/`` under the output directory, plus a manifest with
the SHA-256 of every file. ``publish_models.py`` uploads the staged bundle and
writes the bucket-level ``active.json``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rag.commons.model_manifest import build_active_manifest

GUARD_MODEL = "protectai/deberta-v3-base-prompt-injection-v2"
NLI_MODEL = "cross-encoder/nli-deberta-v3-xsmall"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "dist" / "classifier-models"


def export_model(model_id: str, revision: str, target: Path) -> dict[str, bytes]:
    try:
        from optimum.exporters.onnx import main_export  # noqa: PLC0415 - optional toolchain
    except ImportError as exc:  # the worker image does not ship the exporter
        raise SystemExit(
            "the export toolchain is missing; install torch, transformers, "
            "optimum[exporters] and onnx (see the module docstring)"
        ) from exc
    target.mkdir(parents=True, exist_ok=True)
    main_export(
        model_id,
        output=target,
        task="text-classification",
        revision=revision,
    )
    return {path.name: path.read_bytes() for path in sorted(target.iterdir()) if path.is_file()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--guard-revision", required=True)
    parser.add_argument("--nli-revision", required=True)
    parser.add_argument("--version", type=int, default=1)
    args = parser.parse_args()
    models = {
        "guard": export_model(GUARD_MODEL, args.guard_revision, args.output_dir / "guard"),
        "nli": export_model(NLI_MODEL, args.nli_revision, args.output_dir / "nli"),
    }
    for name, files in models.items():
        manifest = build_active_manifest({name: files}, version=args.version)
        (args.output_dir / name / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"exported {name} under {args.output_dir / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
