from __future__ import annotations

import json
from pathlib import Path

from rag.commons.model_manifest import parse_active_manifest, sha256_hex

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _jsonl(name: str) -> list[dict[str, str]]:
    return [
        json.loads(line)
        for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_the_risk_fixture_has_both_tiers() -> None:
    cases = _jsonl("risk_training.jsonl")

    assert {case["tier"] for case in cases} == {"low", "standard"}
    assert all(case["question"] for case in cases)


def test_the_guard_fixture_has_both_labels() -> None:
    cases = _jsonl("guard_cases.jsonl")

    assert {case["label"] for case in cases} == {"benign", "injection"}
    assert all(case["text"] for case in cases)


def test_the_trained_risk_fixture_records_a_real_holdout_metric() -> None:
    model_dir = FIXTURES / "classifier_models" / "risk"
    metrics = json.loads((model_dir / "metrics.json").read_text(encoding="utf-8"))
    manifest = parse_active_manifest((model_dir / "manifest.json").read_bytes())
    model = (model_dir / "model.onnx").read_bytes()

    assert 0.0 <= metrics["lowPrecision"] <= 1.0
    assert 0.0 <= metrics["lowRecall"] <= 1.0
    assert metrics["lowSupport"] > 0
    assert metrics["test"] > 0
    assert model
    assert manifest["models"]["risk"]["files"]["model.onnx"]["sha256"] == sha256_hex(model)
