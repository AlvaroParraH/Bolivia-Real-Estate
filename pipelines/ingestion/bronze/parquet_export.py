"""Write scraper listings to Parquet with a fixed, typed schema.

The schema comes from each source's ``Listing`` dataclass, so every file of a
source has the same column names, order and types, even when a column is
empty for one city (pandas would otherwise infer a null or float column).

Type mapping:
- ``insert_datetime`` (ISO-8601 string) -> ``timestamp[us, tz=UTC]``
- ``int`` / ``int | None``              -> ``int64`` (nullable)
- ``float`` / ``float | None``          -> ``float64`` (nullable)
- ``str`` / ``str | None``              -> ``string`` (nullable)
"""

from __future__ import annotations

import types
import typing
from dataclasses import asdict, fields, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

TIMESTAMP_FIELDS = frozenset({"insert_datetime"})
TIMESTAMP_TYPE = pa.timestamp("us", tz="UTC")
COMPRESSION = "snappy"

_SCALAR_TYPES: dict[type, pa.DataType] = {
    int: pa.int64(),
    float: pa.float64(),
    str: pa.string(),
}


def _arrow_type(name: str, hint: Any) -> pa.DataType:
    if name in TIMESTAMP_FIELDS:
        return TIMESTAMP_TYPE
    args = typing.get_args(hint)
    if typing.get_origin(hint) in (typing.Union, types.UnionType):
        non_null = [arg for arg in args if arg is not type(None)]
        if len(non_null) != 1:
            raise TypeError(f"Unsupported type for column {name!r}: {hint}")
        hint = non_null[0]
    try:
        return _SCALAR_TYPES[hint]
    except KeyError:
        raise TypeError(f"Unsupported type for column {name!r}: {hint}") from None


def schema_for(listing_cls: type) -> pa.Schema:
    """Arrow schema for a ``Listing`` dataclass, in field order."""
    if not is_dataclass(listing_cls):
        raise TypeError(f"{listing_cls!r} is not a dataclass")
    hints = typing.get_type_hints(listing_cls)
    return pa.schema(
        [pa.field(field.name, _arrow_type(field.name, hints[field.name])) for field in fields(listing_cls)]
    )


def _to_timestamp(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def write_parquet(listings: Sequence[Any], output_path: str | Path) -> Path:
    """Write ``listings`` (instances of one ``Listing`` dataclass) to ``output_path``.

    Raises ``ValueError`` when ``listings`` is empty and ``pyarrow`` errors when a
    value does not match its column type, rather than writing a mistyped file.
    """
    if not listings:
        raise ValueError("No listings to write")
    schema = schema_for(type(listings[0]))
    rows = [asdict(listing) for listing in listings]
    columns = {}
    for field in schema:
        values = [row[field.name] for row in rows]
        if field.name in TIMESTAMP_FIELDS:
            values = [_to_timestamp(value) for value in values]
        columns[field.name] = pa.array(values, type=field.type)
    table = pa.Table.from_pydict(columns, schema=schema)

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path, compression=COMPRESSION)
    return path
