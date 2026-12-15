"""Python 3.10+ compatible TOML loader with zero third-party dependencies.

Uses the standard-library ``tomllib`` on Python 3.11+ and falls back to a
pure-Python TOML parser on Python 3.10 covering tables, arrays of tables,
inline tables, multiline arrays, strings, numbers, and booleans.
"""

from __future__ import annotations

import json
import re
from typing import Any

try:
    import tomllib as _stdlib_tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback path
    _stdlib_tomllib = None  # type: ignore[assignment]


class TOMLDecodeError(ValueError):
    """Raised when TOML input cannot be parsed."""


def loads(text: str) -> dict[str, Any]:
    """Parse a TOML string into a Python dictionary."""
    if _stdlib_tomllib is not None:
        try:
            return _stdlib_tomllib.loads(text)
        except _stdlib_tomllib.TOMLDecodeError as exc:
            raise TOMLDecodeError(str(exc)) from exc
    return _fallback_loads(text)


def _strip_comment(line: str) -> str:
    in_double = False
    in_single = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                return line[:idx]
    return line


def _split_top_level(text: str, delimiter: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth_bracket = 0
    depth_brace = 0
    in_double = False
    in_single = False
    escaped = False

    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if in_double:
            current.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            current.append(ch)
            if ch == "'":
                in_single = False
            continue

        if ch == '"':
            in_double = True
            current.append(ch)
        elif ch == "'":
            in_single = True
            current.append(ch)
        elif ch == "[":
            depth_bracket += 1
            current.append(ch)
        elif ch == "]":
            depth_bracket -= 1
            current.append(ch)
        elif ch == "{":
            depth_brace += 1
            current.append(ch)
        elif ch == "}":
            depth_brace -= 1
            current.append(ch)
        elif ch == delimiter and depth_bracket == 0 and depth_brace == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)

    if in_double or in_single or depth_bracket != 0 or depth_brace != 0:
        raise TOMLDecodeError(f"Unbalanced delimiters in expression: {text!r}")

    parts.append("".join(current))
    return parts


def _parse_key_path(raw: str) -> list[str]:
    parts = _split_top_level(raw.strip(), ".")
    keys: list[str] = []
    for part in parts:
        token = part.strip()
        if not token:
            raise TOMLDecodeError(f"Empty key segment in {raw!r}")
        if (token.startswith('"') and token.endswith('"')) or (
            token.startswith("'") and token.endswith("'")
        ):
            keys.append(_parse_string(token))
        elif re.fullmatch(r"[A-Za-z0-9_-]+", token):
            keys.append(token)
        else:
            raise TOMLDecodeError(f"Invalid TOML bare key: {token!r}")
    return keys


def _parse_string(token: str) -> str:
    if token.startswith("'") and token.endswith("'"):
        return token[1:-1]
    if token.startswith('"') and token.endswith('"'):
        try:
            return str(json.loads(token))
        except json.JSONDecodeError as exc:
            raise TOMLDecodeError(f"Invalid string literal {token!r}: {exc}") from exc
    raise TOMLDecodeError(f"Not a valid string literal: {token!r}")


def _parse_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        raise TOMLDecodeError("Missing value in TOML assignment")
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return _parse_string(val)
    if val == "true":
        return True
    if val == "false":
        return False
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        items = _split_top_level(inner, ",")
        result: list[Any] = []
        for item in items:
            stripped = item.strip()
            if not stripped:
                continue
            result.append(_parse_value(stripped))
        return result
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        table: dict[str, Any] = {}
        for pair in _split_top_level(inner, ","):
            stripped = pair.strip()
            if not stripped:
                continue
            key_raw, sep, val_raw = stripped.partition("=")
            if not sep:
                raise TOMLDecodeError(f"Invalid inline table entry: {stripped!r}")
            keys = _parse_key_path(key_raw)
            _assign_nested(table, keys, _parse_value(val_raw))
        return table

    cleaned_num = val.replace("_", "")
    if re.fullmatch(r"[+-]?\d+", cleaned_num):
        return int(cleaned_num)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+[eE][+-]?\d+|\d+\.\d*[eE][+-]?\d+)", cleaned_num):
        return float(cleaned_num)
    raise TOMLDecodeError(f"Unsupported or invalid TOML value: {val!r}")


def _assign_nested(target: dict[str, Any], keys: list[str], value: Any) -> None:
    cursor = target
    for key in keys[:-1]:
        existing = cursor.get(key)
        if existing is None:
            new_table: dict[str, Any] = {}
            cursor[key] = new_table
            cursor = new_table
        elif isinstance(existing, dict):
            cursor = existing
        else:
            raise TOMLDecodeError(f"Key conflict on {key!r}")
    leaf = keys[-1]
    if leaf in cursor:
        raise TOMLDecodeError(f"Duplicate TOML key: {leaf!r}")
    cursor[leaf] = value


def _bracket_balance(text: str) -> int:
    balance = 0
    in_double = False
    in_single = False
    escaped = False
    for ch in text:
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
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
        elif ch in "[{":
            balance += 1
        elif ch in "]}":
            balance -= 1
    return balance


def _fallback_loads(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    current_table: dict[str, Any] = root
    raw_lines = text.splitlines()
    idx = 0

    while idx < len(raw_lines):
        line = _strip_comment(raw_lines[idx]).strip()
        idx += 1
        if not line:
            continue

        if line.startswith("[[") and line.endswith("]]"):
            path = _parse_key_path(line[2:-2])
            cursor = root
            for key in path[:-1]:
                nxt = cursor.get(key)
                if nxt is None:
                    nxt = {}
                    cursor[key] = nxt
                elif isinstance(nxt, list) and nxt and isinstance(nxt[-1], dict):
                    nxt = nxt[-1]
                elif not isinstance(nxt, dict):
                    raise TOMLDecodeError(f"Cannot index non-table {key!r}")
                cursor = nxt
            leaf = path[-1]
            arr = cursor.get(leaf)
            if arr is None:
                arr = []
                cursor[leaf] = arr
            elif not isinstance(arr, list):
                raise TOMLDecodeError(f"Cannot define array of tables on non-list {leaf!r}")
            new_entry: dict[str, Any] = {}
            arr.append(new_entry)
            current_table = new_entry
            continue

        if line.startswith("[") and line.endswith("]"):
            path = _parse_key_path(line[1:-1])
            cursor = root
            for key in path:
                nxt = cursor.get(key)
                if nxt is None:
                    nxt = {}
                    cursor[key] = nxt
                elif isinstance(nxt, list) and nxt and isinstance(nxt[-1], dict):
                    nxt = nxt[-1]
                elif not isinstance(nxt, dict):
                    raise TOMLDecodeError(f"Cannot redefine non-table {key!r}")
                cursor = nxt
            current_table = cursor
            continue

        key_raw, sep, val_raw = line.partition("=")
        if not sep:
            raise TOMLDecodeError(f"Expected key = value on line {idx}: {line!r}")

        combined_val = val_raw.strip()
        while _bracket_balance(combined_val) > 0:
            if idx >= len(raw_lines):
                raise TOMLDecodeError(f"Unterminated multiline value for {key_raw.strip()!r}")
            nxt_line = _strip_comment(raw_lines[idx]).strip()
            idx += 1
            if nxt_line:
                combined_val = f"{combined_val} {nxt_line}"

        keys = _parse_key_path(key_raw)
        _assign_nested(current_table, keys, _parse_value(combined_val))

    return root
