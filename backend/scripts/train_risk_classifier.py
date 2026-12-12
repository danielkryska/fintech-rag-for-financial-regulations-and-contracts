"""Train and export the low-tier risk classifier.

Deterministic TF-IDF + logistic regression over the labelled questions in
``backend/tests/fixtures/risk_training.jsonl``. The split is fixed by the
SHA-256 of each question, so every run trains and scores the same rows.

The ML toolchain is a script-time dependency, not a worker dependency:

    pip install scikit-learn skl2onnx onnx

Run from ``backend``:

    poetry run python scripts/train_risk_classifier.py \
        --output-dir tests/fixtures/classifier_models

Writes ``risk/model.onnx`` and ``risk/metrics.json``; the printed precision is
the low-tier precision on the held-out split. The fixture is synthetic; the
reported number validates the method, not production quality (ADR-0023).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from rag.commons.model_manifest import build_active_manifest

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "risk_training.jsonl"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "dist" / "classifier-models"
HOLDOUT_MODULUS = 3
RANDOM_STATE = 13
POSITIVE = "low"


def load_cases(path: Path) -> list[dict[str, str]]:
    cases: list[dict[str, str]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        payload: Any = json.loads(line)
        question = payload.get("question") if isinstance(payload, dict) else None
        tier = payload.get("tier") if isinstance(payload, dict) else None
        if not isinstance(question, str) or not question.strip():
            raise SystemExit(f"line {line_number}: the question is missing")
        if tier not in {"low", "standard"}:
            raise SystemExit(f"line {line_number}: the tier must be low or standard")
        cases.append({"question": question, "tier": tier})
    if not cases:
        raise SystemExit("the fixture has no cases")
    return cases


def held_out(question: str) -> bool:
    digest = hashlib.sha256(question.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % HOLDOUT_MODULUS == 0


def split(cases: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    train = [case for case in cases if not held_out(case["question"])]
    test = [case for case in cases if held_out(case["question"])]
    for name, rows in (("train", train), ("test", test)):
        labels = {row["tier"] for row in rows}
        if labels != {"low", "standard"}:
            raise SystemExit(f"the {name} split does not contain both tiers; adjust the fixture")
    return train, test


def _toolchain() -> tuple[Any, Any, Any, Any]:
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: PLC0415
        from sklearn.linear_model import LogisticRegression  # noqa: PLC0415
        from sklearn.metrics import precision_recall_fscore_support  # noqa: PLC0415
        from sklearn.pipeline import Pipeline  # noqa: PLC0415
    except ImportError as exc:  # the worker image does not ship scikit-learn
        raise SystemExit(
            "the training toolchain is missing; install scikit-learn, skl2onnx and onnx "
            "(see the module docstring)"
        ) from exc
    return TfidfVectorizer, LogisticRegression, precision_recall_fscore_support, Pipeline


def train(cases: list[dict[str, str]]) -> tuple[Any, dict[str, Any]]:
    TfidfVectorizer, LogisticRegression, precision_recall_fscore_support, Pipeline = _toolchain()
    train_rows, test_rows = split(cases)
    train_texts = [row["question"] for row in train_rows]
    train_labels = [1 if row["tier"] == POSITIVE else 0 for row in train_rows]
    test_texts = [row["question"] for row in test_rows]
    test_labels = [1 if row["tier"] == POSITIVE else 0 for row in test_rows]

    pipeline = Pipeline(
        [
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), lowercase=True, sublinear_tf=True)),
            (
                "clf",
                LogisticRegression(
                    max_iter=1_000,
                    random_state=RANDOM_STATE,
                    C=10,
                    class_weight="balanced",
                ),
            ),
        ]
    )
    pipeline.fit(train_texts, train_labels)
    predicted = pipeline.predict(test_texts)
    precision, recall, f1, _ = precision_recall_fscore_support(
        test_labels,
        predicted,
        labels=[1],
        average="binary",
        zero_division=0,
    )
    metrics = {
        "fixture": "risk_training.jsonl",
        "positiveLabel": POSITIVE,
        "train": len(train_rows),
        "test": len(test_rows),
        "lowPrecision": float(precision),
        "lowRecall": float(recall),
        "lowF1": float(f1),
        "lowSupport": sum(test_labels),
        "randomState": RANDOM_STATE,
        "scikitLearnVersion": _package_version("scikit-learn"),
        "skl2onnxVersion": _package_version("skl2onnx"),
    }
    return pipeline, metrics


def _package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "unknown"


def export(pipeline: Any, output_dir: Path) -> dict[str, Any]:
    try:
        import numpy as np  # noqa: PLC0415
        from skl2onnx import to_onnx  # noqa: PLC0415
    except ImportError as exc:  # the worker image does not ship skl2onnx
        raise SystemExit(
            "the export toolchain is missing; install scikit-learn, skl2onnx and onnx "
            "(see the module docstring)"
        ) from exc
    sample = np.array([["what is the deadline for kyc documents"]], dtype=object)
    onnx_model = to_onnx(pipeline, sample, options={id(pipeline): {"zipmap": False}})
    # skl2onnx emits the opset imports in a process-random order; sorting them makes the
    # exported bytes reproducible across runs.
    opsets = sorted(onnx_model.opset_import, key=lambda item: item.domain)
    del onnx_model.opset_import[:]
    onnx_model.opset_import.extend(opsets)
    model_dir = output_dir / "risk"
    model_dir.mkdir(parents=True, exist_ok=True)
    model_bytes = onnx_model.SerializeToString()
    (model_dir / "model.onnx").write_bytes(model_bytes)
    return {"model.onnx": model_bytes}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    cases = load_cases(args.fixture)
    pipeline, metrics = train(cases)
    files = export(pipeline, args.output_dir)
    manifest = build_active_manifest({"risk": files}, version=1)
    (args.output_dir / "risk" / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / "risk" / "metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"trained risk classifier train={metrics['train']} test={metrics['test']} "
        f"low_precision={metrics['lowPrecision']:.4f} low_recall={metrics['lowRecall']:.4f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
