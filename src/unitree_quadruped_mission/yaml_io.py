"""Pure-stdlib hardened YAML subset loader for mission definitions (no duplicate keys, no NaN/Inf, bounded depth)."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from .json_io import MAX_JSON_DEPTH, MAX_JSON_INT_DIGITS, StrictJSONError, strict_json_loads

MAX_YAML_DEPTH = MAX_JSON_DEPTH
MAX_YAML_INT_DIGITS = MAX_JSON_INT_DIGITS

_INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"^[+-]?(?:(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+)$")
_NONFINITE_TOKENS = frozenset({
    "nan", ".nan", "+.nan", "-.nan",
    "inf", "+inf", "-inf", ".inf", "+.inf", "-.inf",
    "infinity", "+infinity", "-infinity",
})


class StrictYAMLError(ValueError):
    """Raised when YAML input violates syntax, contains duplicate keys, tabs, non-finite numbers, or exceeds limits."""


def _strip_inline_comment(text: str) -> str:
    """Remove unquoted '#' comments while preserving '#' inside single or double quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(text):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == "#" and (idx == 0 or text[idx - 1].isspace()):
            return text[:idx].rstrip()
    if in_single or in_double:
        raise StrictYAMLError("unterminated quoted string in YAML line")
    return text.rstrip()


def _parse_double_quoted(scalar: str) -> str:
    if len(scalar) < 2 or scalar[0] != '"' or scalar[-1] != '"':
        raise StrictYAMLError(f"malformed double-quoted scalar: {scalar!r}")
    out: list[str] = []
    i = 1
    end = len(scalar) - 1
    while i < end:
        ch = scalar[i]
        if ch == "\\":
            i += 1
            if i >= end:
                raise StrictYAMLError("dangling escape in double-quoted string")
            esc = scalar[i]
            if esc == "n":
                out.append("\n")
            elif esc == "r":
                out.append("\r")
            elif esc == "t":
                out.append("\t")
            elif esc in ('"', "\\", "/"):
                out.append(esc)
            else:
                raise StrictYAMLError(f"unsupported escape '\\{esc}' in double-quoted string")
        elif ch == '"':
            raise StrictYAMLError("unescaped double quote inside double-quoted scalar")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _parse_single_quoted(scalar: str) -> str:
    if len(scalar) < 2 or scalar[0] != "'" or scalar[-1] != "'":
        raise StrictYAMLError(f"malformed single-quoted scalar: {scalar!r}")
    inner = scalar[1:-1]
    return inner.replace("''", "'")


def _split_flow_items(inner: str) -> list[str]:
    """Split top-level comma-separated items inside a flow sequence."""
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in inner:
        if in_double:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
        elif ch == "'":
            in_single = True
            buf.append(ch)
        elif ch in "[{":
            depth += 1
            buf.append(ch)
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                raise StrictYAMLError("unmatched closing bracket in flow sequence")
            buf.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if depth != 0 or in_single or in_double:
        raise StrictYAMLError("unterminated flow sequence or quoted string")
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_scalar(raw_scalar: str, depth: int) -> Any:
    if depth > MAX_YAML_DEPTH:
        raise StrictYAMLError(f"YAML nesting depth exceeds maximum allowed ({MAX_YAML_DEPTH})")
    scalar = raw_scalar.strip()
    if not scalar:
        return None
    if scalar.startswith("["):
        if not scalar.endswith("]"):
            raise StrictYAMLError(f"unterminated flow list: {scalar!r}")
        inner = scalar[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part, depth + 1) for part in _split_flow_items(inner)]
    if scalar == "{}":
        return {}
    if scalar.startswith("{"):
        raise StrictYAMLError("inline flow mappings are not supported; use block mapping syntax")
    if scalar.startswith('"'):
        return _parse_double_quoted(scalar)
    if scalar.startswith("'"):
        return _parse_single_quoted(scalar)
    low = scalar.lower()
    if low in _NONFINITE_TOKENS:
        raise StrictYAMLError(f"non-finite YAML numeric value '{scalar}' is not allowed")
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if _INT_RE.match(scalar):
        digits = scalar.lstrip("+-")
        if len(digits) > MAX_YAML_INT_DIGITS:
            raise StrictYAMLError(
                f"YAML integer length ({len(digits)} digits) exceeds maximum allowed ({MAX_YAML_INT_DIGITS})"
            )
        return int(scalar)
    if _FLOAT_RE.match(scalar):
        try:
            val = float(scalar)
        except (ValueError, OverflowError) as exc:
            raise StrictYAMLError(f"YAML float '{scalar}' cannot be parsed as a finite float") from exc
        if not math.isfinite(val):
            raise StrictYAMLError(f"YAML float '{scalar}' overflows finite IEEE-754 bounds")
        return val
    return scalar


def _split_key_value(content: str, lineno: int) -> tuple[str, str | None]:
    """Split a block mapping line 'key: value' respecting quoted keys."""
    in_single = False
    in_double = False
    escaped = False
    colon_idx = -1
    for idx, ch in enumerate(content):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == ":" and (idx + 1 == len(content) or content[idx + 1].isspace()):
            colon_idx = idx
            break
    if colon_idx <= 0:
        raise StrictYAMLError(f"line {lineno}: expected 'key: value' mapping entry, got {content!r}")
    raw_key = content[:colon_idx].strip()
    if raw_key.startswith('"'):
        key = _parse_double_quoted(raw_key)
    elif raw_key.startswith("'"):
        key = _parse_single_quoted(raw_key)
    else:
        key = raw_key
    if not key:
        raise StrictYAMLError(f"line {lineno}: empty mapping key is not allowed")
    rest = content[colon_idx + 1 :].strip()
    return key, (rest if rest else None)


def _preprocess_lines(raw: str) -> list[tuple[int, int, str]]:
    """Return list of (lineno, indent, stripped_content) skipping blank/comment lines and rejecting tabs."""
    result: list[tuple[int, int, str]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        # Reject leading tabs explicitly.
        leading = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in leading:
            raise StrictYAMLError(f"line {lineno}: tab indentation is not allowed in YAML")
        cleaned = _strip_inline_comment(line)
        stripped = cleaned.lstrip(" ")
        if not stripped or stripped in ("---", "..."):
            continue
        indent = len(cleaned) - len(stripped)
        result.append((lineno, indent, stripped))
    return result


class _Parser:
    def __init__(self, lines: list[tuple[int, int, str]]) -> None:
        self.lines = lines
        self.pos = 0

    def parse_block(self, min_indent: int, depth: int) -> Any:
        if depth > MAX_YAML_DEPTH:
            raise StrictYAMLError(f"YAML nesting depth exceeds maximum allowed ({MAX_YAML_DEPTH})")
        if self.pos >= len(self.lines):
            return None
        lineno, indent, content = self.lines[self.pos]
        if indent < min_indent:
            return None
        if content == "-" or content.startswith("- "):
            return self._parse_sequence(indent, depth)
        return self._parse_mapping(indent, depth)

    def _parse_sequence(self, seq_indent: int, depth: int) -> list[Any]:
        items: list[Any] = []
        while self.pos < len(self.lines):
            lineno, indent, content = self.lines[self.pos]
            if indent < seq_indent:
                break
            if indent > seq_indent:
                raise StrictYAMLError(f"line {lineno}: unexpected indentation inside sequence")
            if not (content == "-" or content.startswith("- ")):
                break
            self.pos += 1
            after = content[1:].lstrip(" ")
            item_indent = indent + (len(content) - len(after)) if after else indent + 2
            if not after:
                items.append(self.parse_block(indent + 1, depth + 1))
                continue
            # Check if the inline item begins a block mapping (e.g., '- waypoint_id: dock_0').
            if _looks_like_mapping_entry(after):
                obj: dict[str, Any] = {}
                key, val_str = _split_key_value(after, lineno)
                obj[key] = self._resolve_mapping_value(val_str, item_indent, depth + 1)
                self._read_mapping_entries(obj, item_indent, depth + 1)
                items.append(obj)
            else:
                items.append(_parse_scalar(after, depth + 1))
        return items

    def _parse_mapping(self, map_indent: int, depth: int) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        self._read_mapping_entries(obj, map_indent, depth)
        return obj

    def _read_mapping_entries(self, obj: dict[str, Any], map_indent: int, depth: int) -> None:
        while self.pos < len(self.lines):
            lineno, indent, content = self.lines[self.pos]
            if indent < map_indent:
                break
            if indent > map_indent:
                raise StrictYAMLError(f"line {lineno}: unexpected indentation in mapping")
            if content == "-" or content.startswith("- "):
                break
            self.pos += 1
            key, val_str = _split_key_value(content, lineno)
            if key in obj:
                raise StrictYAMLError(f"line {lineno}: duplicate YAML key '{key}' is not allowed")
            obj[key] = self._resolve_mapping_value(val_str, map_indent, depth + 1)

    def _resolve_mapping_value(self, val_str: str | None, parent_indent: int, depth: int) -> Any:
        if val_str is not None:
            return _parse_scalar(val_str, depth)
        if self.pos >= len(self.lines):
            return None
        _, next_indent, next_content = self.lines[self.pos]
        # Allow standard YAML sequence indented at same level as parent mapping key (e.g. 'geofences:\n- ...').
        if next_indent == parent_indent and (next_content == "-" or next_content.startswith("- ")):
            return self._parse_sequence(next_indent, depth)
        if next_indent > parent_indent:
            return self.parse_block(next_indent, depth)
        return None


def _looks_like_mapping_entry(text: str) -> bool:
    if text.startswith("[") or text.startswith("{"):
        return False
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(text):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == ":" and (idx + 1 == len(text) or text[idx + 1].isspace()):
            return idx > 0
    return False


def strict_yaml_loads(raw: str) -> Any:
    """Parse a strict YAML 1.2 subset while rejecting tabs, duplicate keys, non-finite numbers, and deep nesting."""
    if not isinstance(raw, str):
        raise StrictYAMLError("YAML input must be a string")
    lines = _preprocess_lines(raw)
    if not lines:
        raise StrictYAMLError("YAML document is empty")
    parser = _Parser(lines)
    parsed = parser.parse_block(lines[0][1], depth=1)
    if parser.pos != len(lines):
        lineno = lines[parser.pos][0]
        raise StrictYAMLError(f"line {lineno}: unexpected trailing content in YAML document")
    return parsed


def load_mission_file(path_str: str | Path) -> dict[str, Any]:
    """Load a mission or report file from either strict JSON (.json) or strict YAML (.yaml/.yml)."""
    path = Path(path_str)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"cannot read file '{path_str}': {exc}") from exc

    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        try:
            parsed = strict_yaml_loads(raw)
        except StrictYAMLError as exc:
            raise RuntimeError(f"malformed YAML in '{path_str}': {exc}") from exc
        if not isinstance(parsed, dict):
            raise RuntimeError(f"top-level YAML in '{path_str}' must be a mapping")
        return parsed

    try:
        parsed = strict_json_loads(raw)
    except StrictJSONError as exc:
        raise RuntimeError(f"malformed JSON in '{path_str}': {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"top-level JSON in '{path_str}' must be an object")
    return parsed
