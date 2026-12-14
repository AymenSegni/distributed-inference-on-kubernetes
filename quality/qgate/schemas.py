# Provenance: composed for DI-OPERATE-01 (M9). Validation status: static-validated.
"""Load the repository's JSON schemas into one registry so cross-file $refs resolve offline."""

from __future__ import annotations

import json
from functools import lru_cache

import jsonschema
from referencing import Registry, Resource

from qgate import SCHEMA_DIR


@lru_cache(maxsize=1)
def registry() -> Registry:
    resources = []
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue  # another package's schema that does not parse is not ours to load
        if isinstance(doc, dict) and isinstance(doc.get("$id"), str):
            resources.append((doc["$id"], Resource.from_contents(doc)))
    return Registry().with_resources(resources)


def errors(instance: object, schema_file: str) -> list[str]:
    schema = json.loads((SCHEMA_DIR / schema_file).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, registry=registry(),
                                                format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    return sorted(f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in validator.iter_errors(instance))


def def_errors(instance: object, schema_file: str, definition: str) -> list[str]:
    """Validate against one $defs entry of a schema file."""
    doc = json.loads((SCHEMA_DIR / schema_file).read_text(encoding="utf-8"))
    schema = {"$schema": doc["$schema"], "$ref": f"{doc['$id']}#/$defs/{definition}"}
    validator = jsonschema.Draft202012Validator(schema, registry=registry(),
                                                format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    return sorted(f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in validator.iter_errors(instance))
