"""Hardened JSON parsing and serialization helpers (no duplicate keys, no NaN/Inf, bounded depth/ints)."""

from __future__ import annotations

import json
import math
from typing import Any

MAX_JSON_DEPTH = 64
MAX_JSON_INT_DIGITS = 30


class StrictJSONError(ValueError):
    """Raised when JSON input contains syntax errors, duplicate keys, non-finite numbers, or exceeds limits."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise StrictJSONError(f"duplicate JSON key '{key}' is not allowed")
        obj[key] = value
    return obj


def _reject_json_constant(token: str) -> Any:
    raise StrictJSONError(f"non-standard JSON constant '{token}' is not allowed")


def _parse_strict_float(token: str) -> float:
    try:
        val = float(token)
    except (ValueError, OverflowError) as exc:
        raise StrictJSONError(f"JSON float '{token}' cannot be parsed as a finite float") from exc
    if not math.isfinite(val):
        raise StrictJSONError(f"JSON float '{token}' overflows finite IEEE-754 bounds")
    return val


def _parse_strict_int(token: str) -> int:
    digits = token[1:] if token.startswith("-") else token
    if len(digits) > MAX_JSON_INT_DIGITS:
        raise StrictJSONError(
            f"JSON integer length ({len(digits)} digits) exceeds maximum allowed ({MAX_JSON_INT_DIGITS})"
        )
    return int(token)


def _check_json_depth(raw: str, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Enforce nesting limit deterministically regardless of interpreter recursion limit."""
    depth = 0
    in_string = False
    escaped = False
    for ch in raw:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise StrictJSONError(f"JSON nesting depth exceeds maximum allowed ({max_depth})")
        elif ch in "}]":
            depth = max(0, depth - 1)


def strict_json_loads(raw: str) -> Any:
    """Parse JSON while rejecting duplicate keys, non-finite floats, oversized ints, and deep nesting."""
    if not isinstance(raw, str):
        raise StrictJSONError("JSON input must be a string")
    _check_json_depth(raw)
    try:
        return json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
            parse_float=_parse_strict_float,
            parse_int=_parse_strict_int,
        )
    except StrictJSONError:
        raise
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise StrictJSONError(str(exc)) from exc


def strict_json_dumps(payload: Any) -> str:
    """Serialize JSON strictly with allow_nan=False so NaN/Infinity can never be emitted."""
    return json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
