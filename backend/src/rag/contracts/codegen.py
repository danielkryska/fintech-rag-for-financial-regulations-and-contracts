"""Generate contract DTOs and TypeScript types from the JSON Schemas.

The JSON Schema files under ``rag/contracts/schemas`` are the single source of
message and API shapes. Run ``poetry run python -m rag.contracts.codegen`` from
``backend/`` to regenerate the Pydantic v2 DTOs and ``ui/src/api/types.ts``.
Never edit a generated file by hand.

Array-item constraints are not carried into the generated TypeScript type: a
JSON Schema ``pattern`` on a string item cannot be expressed as a TypeScript
type, so an item stays ``string``. The contract test over the emitted reason
codes keeps that gap checked instead of silent.
"""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path
from typing import Any

CONTRACTS_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = CONTRACTS_DIR / "schemas"
DTO_DIR = CONTRACTS_DIR / "dtos"
REPO_ROOT = Path(__file__).resolve().parents[4]

_PY_HEADER = '"""Generated from JSON Schema. Do not edit by hand."""'
_TS_HEADER = "// Generated from backend/src/rag/contracts/schemas. Do not edit by hand."

_CONSTRAINT_ORDER = (
    "min_length",
    "max_length",
    "pattern",
    "ge",
    "le",
    "gt",
    "lt",
)

_MAX_LINE_LENGTH = 100

_PY_PRIMITIVES = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
}

_TS_PRIMITIVES = {
    "string": "string",
    "integer": "number",
    "number": "number",
    "boolean": "boolean",
}


def snake_case(name: str) -> str:
    first = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", first).lower()


def load_schemas(schema_dir: Path = SCHEMA_DIR) -> dict[str, dict[str, Any]]:
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted(schema_dir.glob("*.schema.json")):
        schemas[path.name.removesuffix(".schema.json")] = json.loads(
            path.read_text(encoding="utf-8")
        )
    return schemas


def _ref_key(ref: str) -> str:
    return ref.rsplit("/", 1)[-1].removesuffix(".schema.json")


def _is_null_branch(branch: dict[str, Any]) -> bool:
    return branch.get("type") == "null"


def _allows_null(prop: dict[str, Any]) -> bool:
    if prop.get("type") == "null":
        return True
    if isinstance(prop.get("type"), list):
        return "null" in prop["type"]
    branches = prop.get("anyOf")
    if branches:
        return any(_is_null_branch(branch) for branch in branches)
    return False


def _non_null_branch(prop: dict[str, Any]) -> dict[str, Any]:
    branches: list[dict[str, Any]] | None = prop.get("anyOf")
    if branches:
        non_null = [branch for branch in branches if not _is_null_branch(branch)]
        if len(non_null) == 1:
            return non_null[0]
        raise ValueError(f"cannot render a union with {len(non_null)} non-null branches")
    return prop


def _py_type(prop: dict[str, Any], schemas: dict[str, dict[str, Any]], refs: set[str]) -> str:
    branches: list[dict[str, Any]] | None = prop.get("anyOf")
    if branches:
        non_null = [branch for branch in branches if not _is_null_branch(branch)]
        if len(non_null) != 1:
            raise ValueError(f"cannot render a union with {len(non_null)} non-null branches")
        base = _py_type(non_null[0], schemas, refs)
        return f"{base} | None" if _allows_null(prop) else base
    if "$ref" in prop:
        key = _ref_key(prop["$ref"])
        refs.add(key)
        return str(schemas[key]["title"])
    if "const" in prop:
        return f"Literal[{json.dumps(prop['const'])}]"
    if "enum" in prop:
        values = ", ".join(json.dumps(value) for value in prop["enum"])
        return f"Literal[{values}]"
    prop_type = prop.get("type")
    if prop_type in _PY_PRIMITIVES:
        return _PY_PRIMITIVES[prop_type]
    if prop_type in {"array", "object"}:
        inner = prop["items"] if prop_type == "array" else _additional_properties(prop)
        rendered = _py_type(inner, schemas, refs)
        return f"list[{rendered}]" if prop_type == "array" else f"dict[str, {rendered}]"
    raise ValueError(f"unsupported property schema: {prop!r}")


def _additional_properties(prop: dict[str, Any]) -> dict[str, Any]:
    additional = prop.get("additionalProperties")
    if not isinstance(additional, dict):
        raise ValueError(f"object property needs an additionalProperties schema: {prop!r}")
    return additional


def _constraints(prop: dict[str, Any]) -> dict[str, str]:
    source = _non_null_branch(prop)
    constraints: dict[str, str] = {}
    if "minLength" in source:
        constraints["min_length"] = str(source["minLength"])
    if "maxLength" in source:
        constraints["max_length"] = str(source["maxLength"])
    if "pattern" in source:
        constraints["pattern"] = json.dumps(source["pattern"])
    if "minimum" in source:
        constraints["ge"] = str(source["minimum"])
    if "maximum" in source:
        constraints["le"] = str(source["maximum"])
    if "exclusiveMinimum" in source:
        constraints["gt"] = str(source["exclusiveMinimum"])
    if "exclusiveMaximum" in source:
        constraints["lt"] = str(source["exclusiveMaximum"])
    if "minItems" in source:
        constraints["min_length"] = str(source["minItems"])
    if "maxItems" in source:
        constraints["max_length"] = str(source["maxItems"])
    return constraints


def _field_args(
    required: bool,
    constraints: dict[str, str],
    default: Any = None,
) -> list[str]:
    args: list[str] = []
    if not required:
        rendered_default = (
            f"default={_python_literal(default)}" if default is not None else "default=None"
        )
        args.append(rendered_default)
    args.extend(f"{key}={constraints[key]}" for key in _CONSTRAINT_ORDER if key in constraints)
    return args


def _python_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return repr(value)
    raise ValueError(f"unsupported default value: {value!r}")


def _render_field(name: str, annotation: str, args: list[str]) -> list[str]:
    if not args:
        return [f"    {name}: {annotation}"]
    if len(args) == 1 and args[0].startswith("default="):
        return [f"    {name}: {annotation} = {args[0].removeprefix('default=')}"]
    inline = f"    {name}: {annotation} = Field({', '.join(args)})"
    if len(inline) <= _MAX_LINE_LENGTH:
        return [inline]
    lines = [f"    {name}: {annotation} = Field("]
    lines.extend(f"        {arg}," for arg in args)
    lines.append("    )")
    return lines


def _docstring(text: str, indent: str = "    ") -> list[str]:
    cleaned = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    width = max(20, _MAX_LINE_LENGTH - len(indent) - 6)
    wrapped = textwrap.wrap(cleaned, width=width) or [""]
    if len(wrapped) == 1:
        return [f'{indent}"""{wrapped[0]}"""']
    lines = [f'{indent}"""{wrapped[0]}']
    lines.extend(f"{indent}{line}" for line in wrapped[1:])
    lines.append(f'{indent}"""')
    return lines


def _render_enum(schema: dict[str, Any]) -> tuple[list[str], list[str], list[str], list[str]]:
    std_imports: list[str] = []
    third_imports: list[str] = []
    first_imports: list[str] = []
    title = str(schema["title"])
    body = [f"class {title}(StrEnum):"]
    description = schema.get("description")
    if description:
        body.extend(_docstring(description))
        body.append("")
    body.extend(f"    {value} = {json.dumps(value)}" for value in schema["enum"])
    std_imports.append("from enum import StrEnum")
    return body, std_imports, third_imports, first_imports


def _render_object(
    schema: dict[str, Any], schemas: dict[str, dict[str, Any]]
) -> tuple[list[str], list[str], list[str], list[str]]:
    title = str(schema["title"])
    required = set(schema.get("required", []))
    refs: set[str] = set()
    pydantic_names: set[str] = {"BaseModel", "ConfigDict"}
    typing_names: set[str] = set()
    body = [f"class {title}(BaseModel):"]
    description = schema.get("description")
    if description:
        body.extend(_docstring(description))
        body.append("")
    body.extend(['    model_config = ConfigDict(extra="forbid", frozen=True)', ""])

    optional_non_null: list[str] = []
    for name, prop in schema["properties"].items():
        is_required = name in required
        default = prop.get("default")
        annotation = _py_type(prop, schemas, refs)
        if not is_required and not _allows_null(prop) and default is None:
            optional_non_null.append(name)
            annotation = f"{annotation} | None"
        if "Literal[" in annotation:
            typing_names.add("Literal")
        args = _field_args(is_required, _constraints(prop), default)
        if (
            args
            and args != ["default=None"]
            and not (len(args) == 1 and args[0].startswith("default="))
        ):
            pydantic_names.add("Field")
        body.extend(_render_field(name, annotation, args))

    if optional_non_null:
        pydantic_names.add("field_validator")
        typing_names.add("Any")
        names = ", ".join(json.dumps(name) for name in optional_non_null)
        body.extend(
            [
                "",
                f'    @field_validator({names}, mode="before")',
                "    @classmethod",
                "    def _reject_explicit_null(cls, value: Any) -> Any:",
                '        """Optional non-null fields accept absence but reject explicit null."""',
                "        if value is None:",
                '            raise ValueError("must not be null")',
                "        return value",
            ]
        )

    if schema.get("minProperties", 0) > 0:
        pydantic_names.add("model_validator")
        typing_names.add("Self")
        body.extend(
            [
                "",
                '    @model_validator(mode="after")',
                "    def _require_one_field(self) -> Self:",
                "        if not self.model_fields_set:",
                '            raise ValueError("at least one field must be provided")',
                "        return self",
            ]
        )

    std_imports: list[str] = []
    third_imports = [
        "from pydantic import " + ", ".join(sorted(pydantic_names)),
    ]
    first_imports: list[str] = []
    if typing_names:
        std_imports.append("from typing import " + ", ".join(sorted(typing_names)))
    for ref in sorted(refs):
        class_name = str(schemas[ref]["title"])
        first_imports.append(
            f"from rag.contracts.dtos.{snake_case(class_name)} import {class_name}"
        )
    return body, std_imports, third_imports, first_imports


def render_python(schema: dict[str, Any], schemas: dict[str, dict[str, Any]]) -> str:
    if schema.get("type") == "string" and "enum" in schema:
        body, std_imports, third_imports, first_imports = _render_enum(schema)
    else:
        body, std_imports, third_imports, first_imports = _render_object(schema, schemas)

    lines = [_PY_HEADER, "", "from __future__ import annotations", ""]
    for group in (std_imports, third_imports, first_imports):
        if group:
            lines.extend(sorted(group))
            lines.append("")
    lines.append("")
    lines.extend(body)
    return "\n".join(lines).rstrip() + "\n"


def render_init(schemas: dict[str, dict[str, Any]]) -> str:
    names = sorted(str(schema["title"]) for schema in schemas.values())
    lines = [_PY_HEADER, ""]
    lines.extend(f"from rag.contracts.dtos.{snake_case(name)} import {name}" for name in names)
    lines.extend(["", "__all__ = ["])
    lines.extend(f'    "{name}",' for name in names)
    lines.append("]")
    return "\n".join(lines).rstrip() + "\n"


def _ts_base_type(prop: dict[str, Any], schemas: dict[str, dict[str, Any]]) -> str:
    if "$ref" in prop:
        return str(schemas[_ref_key(prop["$ref"])]["title"])
    if "const" in prop:
        return json.dumps(prop["const"])
    if "enum" in prop:
        return " | ".join(json.dumps(value) for value in prop["enum"])
    prop_type = prop.get("type")
    if prop_type in _TS_PRIMITIVES:
        return _TS_PRIMITIVES[prop_type]
    if prop_type == "array":
        item = _ts_type(prop["items"], schemas)
        return f"({item})[]" if " | " in item else f"{item}[]"
    if prop_type == "object":
        return f"Record<string, {_ts_type(_additional_properties(prop), schemas)}>"
    raise ValueError(f"unsupported TypeScript property schema: {prop!r}")


def _ts_type(prop: dict[str, Any], schemas: dict[str, dict[str, Any]]) -> str:
    branches: list[dict[str, Any]] | None = prop.get("anyOf")
    if branches:
        non_null = [branch for branch in branches if not _is_null_branch(branch)]
        base = " | ".join(_ts_type(branch, schemas) for branch in non_null)
        return f"{base} | null" if _allows_null(prop) else base
    return _ts_base_type(prop, schemas)


def render_typescript(schemas: dict[str, dict[str, Any]]) -> str:
    lines = [_TS_HEADER, ""]
    for key in sorted(schemas, key=lambda item: str(schemas[item]["title"])):
        schema = schemas[key]
        title = str(schema["title"])
        if schema.get("type") == "string" and "enum" in schema:
            values = [json.dumps(value) for value in schema["enum"]]
            lines.append(f"export type {title} =")
            for index, value in enumerate(values):
                suffix = ";" if index == len(values) - 1 else ""
                lines.append(f"  | {value}{suffix}")
            lines.append("")
            continue
        required = set(schema.get("required", []))
        properties = schema.get("properties", {})
        if not properties:
            lines.append(f"export type {title} = Record<string, never>;")
            lines.append("")
            continue
        lines.append(f"export interface {title} {{")
        for name, prop in properties.items():
            optional = "?" if name not in required else ""
            lines.append(f"  {name}{optional}: {_ts_type(prop, schemas)};")
        lines.extend(["}", ""])
    return "\n".join(lines).rstrip() + "\n"


def generate(schema_dir: Path, dto_dir: Path, ts_path: Path) -> None:
    schemas = load_schemas(schema_dir)
    if not schemas:
        raise SystemExit(f"no JSON Schemas found in {schema_dir}")
    dto_dir.mkdir(parents=True, exist_ok=True)
    for schema in schemas.values():
        title = str(schema["title"])
        (dto_dir / f"{snake_case(title)}.py").write_text(
            render_python(schema, schemas), encoding="utf-8", newline="\n"
        )
    (dto_dir / "__init__.py").write_text(render_init(schemas), encoding="utf-8", newline="\n")
    ts_path.parent.mkdir(parents=True, exist_ok=True)
    ts_path.write_text(render_typescript(schemas), encoding="utf-8", newline="\n")


def main() -> int:
    generate(SCHEMA_DIR, DTO_DIR, REPO_ROOT / "ui" / "src" / "api" / "types.ts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
