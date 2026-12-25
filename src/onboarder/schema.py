"""Target schema: the shape your product needs the customer's data to have."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

TYPES = ("text", "integer", "decimal", "date", "boolean", "email", "phone", "enum")


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    name: str
    type: str = "text"
    required: bool = False
    unique: bool = False
    aliases: tuple[str, ...] = ()
    values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.type not in TYPES:
            raise SchemaError(f"field {self.name}: unknown type {self.type!r}")
        if (self.type == "enum") != bool(self.values):
            raise SchemaError(f"field {self.name}: 'values' is for enum fields, which need it")


def load_schema(path: str | Path) -> list[Field]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw.get("fields"):
        raise SchemaError("schema needs a 'fields' mapping")
    fields = []
    for name, spec in raw["fields"].items():
        spec = dict(spec or {})
        for key in ("aliases", "values"):
            spec[key] = tuple(str(v) for v in spec.get(key) or ())
        try:
            fields.append(Field(name=name, **spec))
        except TypeError as exc:
            raise SchemaError(f"field {name}: {exc}") from None
    return fields
