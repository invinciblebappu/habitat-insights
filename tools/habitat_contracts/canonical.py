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
from decimal import Decimal
from typing import Any


def _format_number(value: float | int) -> str:
    """ECMAScript Number::toString, as RFC 8785 requires (every number is an IEEE 754 double)."""
    if isinstance(value, bool):
        raise TypeError("bool is not a number")
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("NaN and Infinity are not allowed in canonical JSON")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    # repr() gives the shortest digits that round-trip; Decimal splits them into digits and exponent.
    _, digits_t, exp = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(map(str, digits_t))
    k = len(digits)
    n = k + exp  # value = 0.digits x 10^n
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        mantissa = digits if k == 1 else digits[0] + "." + digits[1:]
        out = f"{mantissa}e{'+' if e > 0 else '-'}{abs(e)}"
    return sign + out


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
