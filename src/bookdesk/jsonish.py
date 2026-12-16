"""
The few JavaScript conversions the agents' sentences depend on, so a finding reads exactly as the
TypeScript runner wrote it: `String(x)` and template interpolation print an integral double
without a decimal point, `null` and booleans in lower case; `JSON.stringify` does the same inside
rows and never escapes non-ASCII text.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal
from typing import Any


def js(value: object) -> str:
    """`String(value)` for the values a row can hold."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return _number(value)
    return str(value)


def _number(value: float) -> str:
    """
    `Number.prototype.toString`: the shortest digits that read back as the double (what `repr`
    finds), in plain notation from 1e-6 up to 1e21 and exponential outside it, where Python's
    `repr` switches below 1e-4 and above 1e16 instead.
    """
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    digits_tuple, exponent = Decimal(repr(abs(value))).normalize().as_tuple()[1:]
    digits = "".join(str(d) for d in digits_tuple)
    k = len(digits)
    n = k + int(exponent)  # the value is 0.digits x 10^n
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return f"{sign}{digits[:n]}.{digits[n:]}"
    if -6 < n <= 0:
        return f"{sign}0.{'0' * -n}{digits}"
    mantissa = digits[0] + (f".{digits[1:]}" if k > 1 else "")
    return f"{sign}{mantissa}e{'+' if n - 1 >= 0 else '-'}{abs(n - 1)}"


def _plain(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21 and not math.isnan(value):
        return int(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def plain(value: Any) -> Any:
    """A JSON value as `JSON.stringify` would write it: integral doubles as integers."""
    return _plain(value)


def stringify(value: Any) -> str:
    """`JSON.stringify(value)`: compact, integral doubles as integers, non-ASCII kept."""
    return json.dumps(_plain(value), ensure_ascii=False, separators=(",", ":"))
