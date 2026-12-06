"""Apply revision records to originals to get the current (effective) record.

Originals are never modified; this builds a new dict. Revisions are applied
in the order given (upload order), and a revision of a revision applies to
the same original.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from typing import Any


def _unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def set_pointer(doc: dict, pointer: str, value: Any) -> None:
    """Set a JSON Pointer (RFC 6901) path in doc, creating objects on the way."""
    if not pointer.startswith("/"):
        raise ValueError(f"invalid JSON Pointer {pointer!r}")
    parts = [_unescape(p) for p in pointer[1:].split("/")]
    target: Any = doc
    for part in parts[:-1]:
        if isinstance(target, list):
            target = target[int(part)]
        else:
            target = target.setdefault(part, {})
    last = parts[-1]
    if isinstance(target, list):
        if last == "-":
            target.append(value)
        else:
            target[int(last)] = value
    else:
        target[last] = value


PROTECTED = {"/record_id", "/record_type", "/hash", "/project_id", "/recorded_by", "/device_id", "/recorded_at"}


def effective_records(records: Iterable[dict]) -> dict[str, dict]:
    """Return {record_id: effective record} for every non-revision record."""
    originals: dict[str, dict] = {}
    root_of: dict[str, str] = {}
    current: dict[str, dict] = {}
    for rec in records:
        if rec["record_type"] != "revision":
            originals[rec["record_id"]] = rec
            root_of[rec["record_id"]] = rec["record_id"]
            current[rec["record_id"]] = copy.deepcopy(rec)
            continue
        root = root_of.get(rec["revises"])
        if root is None:
            raise KeyError(f"revision {rec['record_id']} revises unknown record {rec['revises']}")
        root_of[rec["record_id"]] = root
        for change in rec["changes"]:
            if change["path"] in PROTECTED:
                raise ValueError(f"revision {rec['record_id']} may not change {change['path']}")
            set_pointer(current[root], change["path"], copy.deepcopy(change["new"]))
        current[root].setdefault("_revisions", []).append(rec["record_id"])
    return current
