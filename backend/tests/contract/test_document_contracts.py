"""Contract tests: schemas, generated DTOs, and the generated TypeScript file agree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from rag.contracts import dtos
from rag.contracts.codegen import (
    DTO_DIR,
    REPO_ROOT,
    SCHEMA_DIR,
    _allows_null,
    generate,
    load_schemas,
)

SCHEMAS = load_schemas()
SCHEMA_REGISTRY = Registry().with_resources(
    (
        str(schema["$id"]),
        Resource.from_contents(schema, default_specification=DRAFT202012),
    )
    for schema in SCHEMAS.values()
)
SCHEMA_KEYS = sorted(SCHEMAS)
OBJECT_SCHEMA_KEYS = [key for key in SCHEMA_KEYS if SCHEMAS[key].get("type") == "object"]
TS_PATH = REPO_ROOT / "ui" / "src" / "api" / "types.ts"

#: The complete set of C1 file CRUD/search/status contracts.
C1_SCHEMA_KEYS = frozenset(
    {
        "document-archive-request",
        "document-create-request",
        "document-create-response",
        "document-get",
        "document-list",
        "document-search-query",
        "document-status",
        "document-update-request",
    }
)


def _dto_class(schema: dict[str, Any]) -> Any:
    return getattr(dtos, str(schema["title"]))


def test_c1_contract_set_is_complete() -> None:
    assert set(SCHEMA_KEYS) == C1_SCHEMA_KEYS


def test_generated_typescript_declares_every_contract() -> None:
    typescript = TS_PATH.read_text(encoding="utf-8")

    for schema in SCHEMAS.values():
        title = str(schema["title"])
        assert f"interface {title} " in typescript or f"type {title} =" in typescript


@pytest.mark.parametrize("key", SCHEMA_KEYS)
def test_schema_examples_validate(key: str) -> None:
    schema = SCHEMAS[key]
    examples = schema.get("examples", [])
    assert examples, f"{key} has no examples"
    validator = Draft202012Validator(schema, registry=SCHEMA_REGISTRY)
    for example in examples:
        errors = sorted(validator.iter_errors(example), key=str)
        assert not errors, [error.message for error in errors]


@pytest.mark.parametrize("key", SCHEMA_KEYS)
def test_dto_parses_schema_examples(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    for example in schema.get("examples", []):
        if issubclass(dto_class, BaseModel):
            parsed = dto_class.model_validate(example)
            assert parsed.model_dump(mode="json") == example
        else:
            assert dto_class(example).value == example


@pytest.mark.parametrize("key", OBJECT_SCHEMA_KEYS)
def test_dto_fields_match_schema(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    assert set(dto_class.model_fields) == set(schema["properties"])
    required = {name for name, field in dto_class.model_fields.items() if field.is_required()}
    assert required == set(schema.get("required", []))


def _optional_non_null(key: str) -> list[str]:
    schema = SCHEMAS[key]
    required = set(schema.get("required", []))
    return [
        name
        for name, prop in schema["properties"].items()
        if name not in required and not _allows_null(prop)
    ]


OPTIONAL_NON_NULL = [(key, name) for key in OBJECT_SCHEMA_KEYS for name in _optional_non_null(key)]


@pytest.mark.parametrize(("key", "name"), OPTIONAL_NON_NULL)
def test_optional_non_null_field_rejects_an_explicit_null(key: str, name: str) -> None:
    schema = SCHEMAS[key]
    example = dict(schema["examples"][0])
    example[name] = None

    with pytest.raises(ValidationError):
        _dto_class(schema).model_validate(example)


@pytest.mark.parametrize(("key", "name"), OPTIONAL_NON_NULL)
def test_optional_non_null_field_allows_absence(key: str, name: str) -> None:
    schema = SCHEMAS[key]
    example = dict(schema["examples"][0])
    del example[name]

    parsed = _dto_class(schema).model_validate(example)

    assert getattr(parsed, name) is None


def test_nullable_optional_field_still_accepts_an_explicit_null() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    example["reasonCode"] = None

    parsed = dtos.DocumentGet.model_validate(example)

    assert parsed.reasonCode is None


@pytest.mark.parametrize("key", OBJECT_SCHEMA_KEYS)
def test_dto_rejects_unknown_fields(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    example = dict(schema["examples"][0])
    example["unexpectedField"] = True
    with pytest.raises(ValidationError):
        dto_class.model_validate(example)


def test_update_request_requires_at_least_one_field() -> None:
    with pytest.raises(ValidationError):
        dtos.DocumentUpdateRequest.model_validate({})


def test_document_get_carries_the_archive_flag() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    example["archived"] = True

    parsed = dtos.DocumentGet.model_validate(example)

    assert parsed.archived is True
    assert "archived" in dtos.DocumentGet.model_fields
    assert "archived" in SCHEMAS["document-get"]["properties"]
    assert "archived" in SCHEMAS["document-get"]["required"]


def test_document_get_rejects_a_missing_archive_flag() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    del example["archived"]

    with pytest.raises(ValidationError):
        dtos.DocumentGet.model_validate(example)


def test_generated_artifacts_are_current(tmp_path: Path) -> None:
    generated_dto_dir = tmp_path / "dtos"
    generated_ts_path = tmp_path / "types.ts"
    generate(SCHEMA_DIR, generated_dto_dir, generated_ts_path)

    committed_dtos = {path.name: path.read_text(encoding="utf-8") for path in DTO_DIR.glob("*.py")}
    rendered_dtos = {
        path.name: path.read_text(encoding="utf-8") for path in generated_dto_dir.glob("*.py")
    }
    assert rendered_dtos == committed_dtos
    assert generated_ts_path.read_text(encoding="utf-8") == TS_PATH.read_text(encoding="utf-8")
