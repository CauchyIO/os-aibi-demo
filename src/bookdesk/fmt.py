"""
Number formatting in the bank's locale, equal to what `Intl.NumberFormat` produced in the
TypeScript agents: ICU rounds half away from zero on the shortest decimal representation of the
double, `nl-NL` groups with a dot and separates decimals with a comma, `en-US` the other way
round, the euro sits before a no-break space and the minus sign, the dollar after the minus.
`tests/bookdesk/fixtures/intl-format.json` holds Node's output for the cases this must match.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def locale_for(currency: str) -> str:
    return "nl-NL" if currency == "EUR" else "en-US"


def _separators(locale: str) -> tuple[str, str]:
    return (".", ",") if locale == "nl-NL" else (",", ".")


def _digits(value: Decimal, min_frac: int, max_frac: int) -> tuple[bool, str, str]:
    """Sign, grouped-ready integer digits and the fraction digits after half-expand rounding."""
    q = value.quantize(Decimal(1).scaleb(-max_frac), rounding=ROUND_HALF_UP)
    text = format(abs(q), "f")
    integer, _, fraction = text.partition(".")
    fraction = fraction.rstrip("0") if len(fraction) > min_frac else fraction
    if len(fraction) < min_frac:
        fraction = fraction.ljust(min_frac, "0")
    return q.is_signed(), integer, fraction


def _group(integer: str, sep: str) -> str:
    out: list[str] = []
    while len(integer) > 3:
        out.insert(0, integer[-3:])
        integer = integer[:-3]
    out.insert(0, integer)
    return sep.join(out)


def format_decimal(value: float, locale: str, min_frac: int = 0, max_frac: int = 3, *, exact: bool = False) -> str:
    """`new Intl.NumberFormat(locale, {minimumFractionDigits, maximumFractionDigits}).format(value)`;
    `exact=True` rounds the binary value instead of its shortest decimal form, which is `toFixed`."""
    d = Decimal(value) if exact else Decimal(repr(float(value)))
    negative, integer, fraction = _digits(d, min_frac, max_frac)
    group, point = _separators(locale)
    body = _group(integer, group) + (point + fraction if fraction else "")
    return ("-" if negative else "") + body


def to_fixed(value: float, digits: int) -> str:
    """JavaScript's `Number.prototype.toFixed`: rounds the exact binary value, no grouping."""
    d = Decimal(value)
    negative, integer, fraction = _digits(d, digits, digits)
    body = integer + ("." + fraction if fraction else "")
    return ("-" if negative else "") + body


def format_percent(share: float, locale: str, digits: int = 1) -> str:
    scaled = Decimal(repr(float(share))) * 100
    negative, integer, fraction = _digits(scaled, digits, digits)
    group, point = _separators(locale)
    body = _group(integer, group) + (point + fraction if fraction else "")
    return ("-" if negative else "") + body + "%"


def format_money(value: float, currency: str, locale: str | None = None) -> str:
    loc = locale or locale_for(currency)
    negative, integer, _fraction = _digits(Decimal(repr(float(value))), 0, 0)
    group, _ = _separators(loc)
    body = _group(integer, group)
    if currency == "EUR":
        return "€\u00a0" + ("-" if negative else "") + body
    return ("-" if negative else "") + "$" + body


NBSP = "\u00a0"
# Intl's short compact units for the two locales, largest first: nl-NL writes "mln." and "mld." after a no-break space
# en-US also writes thousands compact ("$47.1K"); nl-NL writes them in full, the Cauchy desk never writes "K"
_COMPACT = {"nl-NL": ((1e9, f"{NBSP}mld."), (1e6, f"{NBSP}mln.")), "en-US": ((1e9, "B"), (1e6, "M"), (1e3, "K"))}


def format_money_compact(value: float, currency: str, locale: str | None = None) -> str:
    """The desk's `money(v, bank)` in compact mode: `Intl.NumberFormat(locale, {style: currency, notation:
    compact, maximumFractionDigits: 1})` ("€ 9,8 mln.", "$41.4M", "$47.1K"), except that the Cauchy desk writes an
    amount under a million in full ("€ 666.466"), never with "K"."""
    loc = locale or locale_for(currency)
    magnitude = abs(value)
    units = _COMPACT[loc]
    idx = next((i for i, (s, _) in enumerate(units) if magnitude >= s), None)
    if idx is None:
        if loc == "en-US":
            # Intl's compact form below a thousand keeps one decimal ("$0.1", "$999.5")
            negative, integer, fraction = _digits(Decimal(repr(float(value))), 0, 1)
            return ("-" if negative else "") + "$" + integer + ("." + fraction if fraction else "")
        return format_money(value, currency, loc)
    scale, suffix = units[idx]
    _, integer, fraction = _digits(Decimal(repr(magnitude / scale)), 0, 1)
    if len(integer) > 3 and idx > 0:
        # 999,960 rounds to "1000K"; Intl moves it up a unit ("$1M")
        scale, suffix = units[idx - 1]
        _, integer, fraction = _digits(Decimal(repr(magnitude / scale)), 0, 1)
    group, point = _separators(loc)
    body = _group(integer, group) + (point + fraction if fraction else "")
    sign = "-" if value < 0 else ""
    if currency == "EUR":
        # the minus after the euro sign, as the full form writes it ("€ -668.390", "€ -2 mln."): one form per desk
        return f"€{NBSP}{sign}{body}{suffix}"
    return f"{sign}${body}{suffix}"


def format_month(month: str) -> str:
    """'2026-09' as 'Sep 2026': English month names, since the desk is in English."""
    if len(month) < 7 or not month[:4].isdigit() or month[4] != "-" or not month[5:7].isdigit():
        return month
    return f"{MONTHS[int(month[5:7]) - 1]} {month[:4]}"
