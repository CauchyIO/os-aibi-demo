"""
The OKR page's wording in Python, for everything that shows key results outside the browser (the
daily mail, CAU-2155): a figure in its unit as `formatUnit` in `src/ui/pages/okr.tsx` writes
it, through the bank's formatters of `src/ui/lib/format.ts`, the status words of the page's
badge, its counts sentence and its month and date labels. A reader who opens the page from the mail
sees the same strings; `tests/bookdesk/okr/fixtures/page-figures-2026-09.json` holds the client's
own output for every key result of every bank and for probe values in every unit.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from bookdesk.fmt import (
    MONTHS,
    format_decimal,
    format_money_compact,
    format_month,
    format_percent,
)
from bookdesk.profiles import BankProfile

STATUS_TEXT = {
    "on_track": "On track",
    "behind": "Behind",
    "breached": "Breached",
    "at_baseline": "At baseline",
    "unknown": "Not measured",
}
NBSP = "\u00a0"


def money_compact(value: float, bank: BankProfile) -> str:
    """`Intl.NumberFormat(locale, {style: currency, notation: compact, maximumFractionDigits: 1})` from a million up."""
    return format_money_compact(value, bank.currency, bank.locale)


def _num(value: float, digits: int, locale: str) -> str:
    """`num()`: up to `digits` decimals, at least one unless the value is whole."""
    return format_decimal(value, locale, 0 if float(value).is_integer() else min(digits, 1), digits)


def format_unit(bank: BankProfile, unit: str, value: float | None, digits: int | None = None) -> str:
    """`formatUnit(f, unit, value, digits)` of the OKR page, for the bank's locale and currency."""
    if value is None:
        return "n/a"
    loc = bank.locale
    if unit == "money":
        # compact from a million up, in full below, as the page's `formatUnit` (CAU-2180: one money convention)
        return money_compact(value, bank)
    if unit == "count":
        return format_decimal(value, loc, 0, 0)
    if unit == "share":
        return format_percent(value, loc, 1 if digits is None else digits)
    if unit == "points":
        d = 2 if digits is None else digits
        return format_decimal(value, loc, d, d) + "%"
    if unit == "per_1000":
        return f"{_num(value, 2 if digits is None else digits, loc)} per {format_decimal(1000, loc, 0, 0)}"
    if unit == "bps":
        return f"{_num(value, 1 if digits is None else digits, loc)} bps"
    return _num(value, 2 if digits is None else digits, loc)


def month_label(month: str) -> str:
    """'2026-09' as 'Sep 2026', the page's short month label (English names on every desk)."""
    return format_month(month)


def date_label(iso_date: str, bank: BankProfile) -> str:
    """'2026-10-19' as '19 Oct 2026' in nl-NL and 'Oct 19, 2026' in en-US, as `dateLabel` writes it."""
    year, month, day = iso_date[:4], int(iso_date[5:7]), int(iso_date[8:10])
    name = MONTHS[month - 1]
    return f"{day} {name} {year}" if bank.locale.startswith("nl") else f"{name} {day}, {year}"


def counts_sentence(bank: BankProfile, key_results: Iterable[Mapping[str, Any]]) -> str:
    """'5 key results: 2 on track, 1 behind, 2 breached', the page's line above a domain's objective."""
    krs = list(key_results)
    counts = dict.fromkeys(STATUS_TEXT, 0)
    for kr in krs:
        counts[str(kr["status"])] += 1
    words = {
        "on_track": "on track",
        "behind": "behind",
        "breached": "breached",
        "at_baseline": "at the baseline",
        "unknown": "not measured",
    }

    def count(n: int) -> str:
        return format_decimal(n, bank.locale, 0, 0)

    parts = [f"{count(n)} {words[status]}" for status, n in counts.items() if n]
    return f"{count(len(krs))} key results: {', '.join(parts)}"


def rule_sentence(bank: BankProfile, kr: Mapping[str, Any]) -> str:
    """`ruleSentence` of the OKR page: how the configured rule judges this key result, in its unit."""
    rule = kr["status_rule"]

    def v(x: float | None) -> str:
        return format_unit(bank, str(kr["unit"]), x, kr.get("digits"))

    months = int(rule["months"])
    if months == 1:
        span = f"at {month_label(str(kr['as_of']))}"
    else:
        span = f"over the last {months} months{', on their mean' if rule.get('judge') == 'mean' else ', each'}"
    higher = kr["direction"] == "higher"
    if rule["kind"] == "glide":
        judged = kr.get("judged") or []
        expected = judged[-1].get("expected") if judged else None
        return (
            f"Judged {span} against the straight line from the baseline to the targets, {v(expected)} now: "
            f"on track at or {'above' if higher else 'below'} the line, breached more than {v(rule.get('tolerance'))} "
            f"{'below' if higher else 'above'} it, otherwise behind."
        )
    better = "at or above" if higher else "at or below"
    worse = "at or below" if higher else "at or above"
    return (
        f"Judged {span}: on track {better} {v(rule.get('on_track_at'))}, "
        f"breached {worse} {v(rule.get('breached_at'))}, otherwise behind."
    )


# --------------------------------------------------------------------------------------------
# The OKR page's heading (`src/ui/lib/okr.ts` `headline`, CAU-2197): where the value sits against what the status
# is judged on, so a figure never reads against its status. The mail's summary rows write it (CAU-2214).


def _better(kr: Mapping[str, Any], a: float, b: float) -> bool:
    return a >= b if kr["direction"] == "higher" else a <= b


def _month_status(kr: Mapping[str, Any], value: float | None, expected: float | None) -> str:
    """`monthStatus`: a judged month's own status under the rule, as the evaluator judges each month."""
    if value is None:
        return "unknown"
    rule = kr["status_rule"]
    if rule["kind"] == "glide":
        line = expected if expected is not None else kr["baseline"]["value"]
        if _better(kr, value, line):
            return "on_track"
        return "breached" if abs(value - line) > (rule.get("tolerance") or 0) else "behind"
    if rule.get("breached_at") is not None and _better(kr, rule["breached_at"], value):
        return "breached"
    if rule.get("on_track_at") is not None and _better(kr, value, rule["on_track_at"]):
        return "on_track"
    return "behind"


def decided_in(kr: Mapping[str, Any]) -> str | None:
    """`decidedIn`: the earlier judged month that decided a breached or behind status under a rule on each month."""
    judged = kr.get("judged") or []
    if kr["status_rule"].get("judge") != "each" or len(judged) < 2 or kr["status"] not in ("breached", "behind"):
        return None
    deciding = [m["month"] for m in judged if _month_status(kr, m.get("value"), m.get("expected")) == kr["status"]]
    return deciding[-1] if deciding and kr["as_of"] not in deciding else None


def _present(kr: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [j for j in kr.get("judged") or [] if j.get("value") is not None]


def _mean(xs: list[float]) -> float:
    return sum(xs) / max(len(xs), 1)


def _on_mean(kr: Mapping[str, Any]) -> bool:
    return kr["status_rule"].get("judge") == "mean" and len(_present(kr)) > 1


def judged_value(kr: Mapping[str, Any]) -> float | None:
    """`judgedValue`: the mean of the judged months for a rule on their mean, else the as-of value."""
    if _on_mean(kr):
        return _mean([float(j["value"]) for j in _present(kr)])
    value = kr.get("value")
    return None if value is None else float(value)


def judged_against(kr: Mapping[str, Any]) -> float | None:
    """`judgedAgainst`: the glide line now (its mean on a rule on the mean), or the breach or on-track level."""
    rule = kr["status_rule"]
    if rule["kind"] != "glide":
        level = rule.get("breached_at") if kr["status"] == "breached" else rule.get("on_track_at")
        return None if level is None else float(level)
    baseline = kr["baseline"]["value"]
    if _on_mean(kr):
        return _mean([float(j["expected"] if j.get("expected") is not None else baseline) for j in _present(kr)])
    judged = kr.get("judged") or []
    last = judged[-1].get("expected") if judged else None
    return float(last if last is not None else baseline)


def level_word(kr: Mapping[str, Any]) -> str:
    """`levelWord`: the line, the on-track level or the breach level."""
    if kr["status_rule"]["kind"] == "glide":
        return "line"
    return "breach level" if kr["status"] == "breached" else "on-track level"


def _js_round(x: float, digits: int) -> float:
    """`Math.round(x * 10 ** d) / 10 ** d`: halves round up, as JavaScript rounds."""
    scale = float(10**digits)
    return math.floor(x * scale + 0.5) / scale


def _as_shown(kr: Mapping[str, Any], v: float) -> float:
    """`asShown`: a level as the heading writes it, so a gap is the gap a reader computes from the figures shown."""
    unit, digits = kr["unit"], kr.get("digits")
    if unit == "count":
        return float(math.floor(v + 0.5))
    if unit == "share":
        return _js_round(v, (1 if digits is None else digits) + 2)
    if unit in ("points", "per_1000"):
        return _js_round(v, 2 if digits is None else digits)
    if unit == "bps":
        return _js_round(v, 1 if digits is None else digits)
    return v


def _gap_words(bank: BankProfile, kr: Mapping[str, Any], gap: float) -> str:
    """`gapWords`: a gap between two shares or two rates in points with fixed decimals, else in the unit."""
    digits = kr.get("digits")
    if kr["unit"] == "share":
        d = 1 if digits is None else digits
        return f"{format_decimal(gap * 100, bank.locale, d, d)} points"
    if kr["unit"] == "points":
        d = 2 if digits is None else digits
        return f"{format_decimal(gap, bank.locale, d, d)} points"
    return format_unit(bank, str(kr["unit"]), gap, digits)


def headline_text(bank: BankProfile, kr: Mapping[str, Any]) -> str:
    """`headline` after the title and its colon: the figure that decided the status, against the level it was judged
    on, then the nearest target; or the earlier month that decided it. 'not measured at Sep 2026' without a value."""
    month = month_label(str(kr["as_of"]))
    if kr.get("error") or kr.get("value") is None:
        return f"not measured at {month}"

    def u(v: float | None) -> str:
        return format_unit(bank, str(kr["unit"]), v, kr.get("digits"))

    value_now = float(kr["value"])
    decided = decided_in(kr)
    if decided:
        m: Mapping[str, Any] = next((j for j in kr["judged"] if j["month"] == decided), {})
        rule = kr["status_rule"]
        if rule["kind"] == "glide":
            line = m.get("expected")
        else:
            line = rule.get("breached_at") if kr["status"] == "breached" else rule.get("on_track_at")
        return (
            f"{STATUS_TEXT[str(kr['status'])].lower()} in {month_label(decided)} at {u(m.get('value'))} "
            f"against the {u(line)} {level_word(kr)}; {u(value_now)} at {month}"
        )
    targets = sorted(kr["targets"], key=lambda t: t["horizon"])
    nearest = targets[0] if targets else None
    level = None if kr["status"] == "at_baseline" else judged_against(kr)
    target = (
        f"; target {u(nearest['value'])} for {month_label(nearest['horizon'])}"
        if nearest and (level is None or abs(float(nearest["value"]) - level) > 1e-9)
        else ""
    )
    if kr["status"] == "at_baseline":
        return f"{u(value_now)} at {month}, the baseline{target}"
    if level is None:
        return f"{u(value_now)} at {month}{target}"
    jv = judged_value(kr)
    value = _as_shown(kr, jv if jv is not None else value_now)
    against = _as_shown(kr, level)
    what = level_word(kr)
    subject = f"the {len(_present(kr))}-month mean, {u(value)}, is " if _on_mean(kr) else ""
    when = f"; {u(value_now)} at {month}" if _on_mean(kr) else f" at {month}"
    gap = value - against
    if abs(gap) < 1e-9:
        return f"{subject}at the {u(against)} {what}{when}{target}"
    side = "above" if gap > 0 else "below"
    return f"{subject}{_gap_words(bank, kr, abs(gap))} {side} the {u(against)} {what}{when}{target}"


def headline(bank: BankProfile, kr: Mapping[str, Any]) -> str:
    """`headline` of the OKR page: '<title>: <headline_text>'."""
    return f"{kr['title']}: {headline_text(bank, kr)}"
