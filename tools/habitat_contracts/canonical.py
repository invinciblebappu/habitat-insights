"""Canonical JSON and record hashing shared by every HABITAT Insights component.

The hash of a record is SHA-256 over its canonical JSON with the top-level
"hash" member removed. Canonical JSON follows RFC 8785 (JCS) for the value
types the contracts use: object keys sorted by UTF-16 code units, no
insignificant whitespace, UTF-8 output, and ECMAScript number formatting.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _format_number(value: float | int) -> str:
    if isinstance(value, bool):
        raise TypeError("bool is not a number")
    if isinstance(value, int):
        return str(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("NaN and Infinity are not allowed in canonical JSON")
    if value == 0:
        return "0"
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    # repr gives the shortest round-trip form, which matches ECMAScript for
    # the magnitudes field data uses (1e-6 <= |x| < 1e21).
    text = repr(value)
    if "e" in text or "E" in text:
        mantissa, exponent = text.lower().split("e")
        sign = "-" if exponent.startswith("-") else "+"
        return f"{mantissa}e{sign}{int(exponent.lstrip('+-'))}"
    return text


def canonicalize(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _format_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(canonicalize(v) for v in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: kv[0].encode("utf-16-be"))
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + canonicalize(v) for k, v in items) + "}"
    raise TypeError(f"unsupported type {type(value).__name__}")


def record_hash(record: dict[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    digest = hashlib.sha256(canonicalize(body).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def file_hash(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"
