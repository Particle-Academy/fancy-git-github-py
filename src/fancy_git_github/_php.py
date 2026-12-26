"""The PHP conversions that reach the output. Python's own versions differ."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, quote, urlsplit

_NUMERIC = re.compile(r"[ \t\n\r\x0b\f]*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?[ \t\n\r\x0b\f]*")
_LEADING = re.compile(r"[ \t\n\r\x0b\f]*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)")
_TRIM = " \t\n\r\0\x0b"


def falsy(value: object) -> bool:
    """PHP's `empty()` and `?:`: null, false, 0, 0.0, "", "0" and an empty array."""
    if value is None or value is False:
        return True
    if isinstance(value, int | float):
        return value == 0
    if isinstance(value, str):
        return value in ("", "0")
    if isinstance(value, list | dict):
        return len(value) == 0
    return False


def trim(value: str) -> str:
    return value.strip(_TRIM)


def is_numeric(value: str) -> bool:
    return _NUMERIC.fullmatch(value) is not None


def _whole(number: str) -> int:
    """A numeral as PHP reads it into 64 bits: held at the ends, and 0 for one past every float."""
    value = float(number)
    if value in (float("inf"), float("-inf")):
        return 0
    if abs(value) >= 2**63:
        return 2**63 - 1 if value > 0 else -(2**63)
    if not number.lstrip("+-").isdigit():
        return int(value)
    digits = int(number.lstrip("+-").lstrip("0") or "0")
    return -digits if number.startswith("-") else digits


def to_int(value: Any) -> int:
    """`(int)`: a string's leading number, truncated; 0 when there is none."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value == value and abs(value) != float("inf") else 0
    if value is None:
        return 0
    match = _LEADING.match(str(value))
    if match is None:
        return 0
    return _whole(match[1])


def string(value: object) -> str:
    """`(string)` for the values an id can be."""
    if isinstance(value, bool):
        return "1" if value else ""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def first_line(message: str) -> str:
    """`strtok($message, "\\n")`: leading line breaks skipped. Empty where PHP gives false."""
    return message.lstrip("\n").split("\n", 1)[0]


def query_page(url: str) -> str | None:
    """`parse_str(parse_url($url, PHP_URL_QUERY))['page']`, when it is a non-empty string."""
    page: str | list[str] | None = None
    for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        name, bracket, _ = key.partition("[")
        if name == "page":
            page = [value] if bracket else value
    return page if isinstance(page, str) and page != "" else None


def build_query(query: dict[str, Any]) -> str:
    """`http_build_query($query, '', '&', PHP_QUERY_RFC3986)`."""
    pairs = []
    for key, value in query.items():
        if value is None:
            continue
        text = str(int(value)) if isinstance(value, bool) else str(value)
        pairs.append(f"{quote(key, safe='')}={quote(text, safe='')}")
    return "&".join(pairs)
