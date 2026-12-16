"""
The schema of a bank's okr.yaml (src/apps/<bank>/) as pydantic models: the field names of `src/ui/types/okr-types.ts`
and the constraints and messages of the zod schema it replaces (`server/okr/schema.ts` at 2167673,
zod 4). Every field check raises zod's own message, an unknown key is reported next to the
object's own rule as zod reports it, and `format_errors` joins the issues as the TypeScript loader
did (`path: message; …`), so a bad file reads the same in both. `tests/bookdesk/okr/test_okr_parity.py`
holds the messages to zod's output for 28 bad inputs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, get_args, get_origin

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainValidator,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError

from bookdesk.profiles import PROFILE_KEYS

Direction = Literal["higher", "lower"]
Unit = Literal["money", "count", "share", "points", "per_1000", "bps", "number"]
OkrStatus = Literal["on_track", "behind", "breached", "at_baseline", "unknown"]
Scalar = str | int | float | bool


# --------------------------------------------------------------------------------------------
# zod's messages


def _received(v: object) -> str:
    """The `received` word of zod 4's messages."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int | float):
        return "NaN" if isinstance(v, float) and math.isnan(v) else "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list | tuple):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _zod(message: str, *more: str) -> PydanticCustomError:
    return PydanticCustomError("zod", "{message}", {"message": message, "issues": [message, *more]})


@dataclass(frozen=True)
class Kind:
    """What a field expects, for the message when it is missing, null or of another type."""

    expected: str
    options: tuple[str, ...] = ()

    def message(self, received: str) -> str:
        if self.options:
            return f"Invalid option: expected one of {'|'.join(f'{chr(34)}{o}{chr(34)}' for o in self.options)}"
        if self.expected == "scalar":
            return "Invalid input"
        return f"Invalid input: expected {self.expected}, received {received}"


def _string(v: object) -> str:
    if not isinstance(v, str):
        raise _zod(Kind("string").message(_received(v)))
    return v


def _number(v: object) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        raise _zod(Kind("number").message(_received(v)))
    return v


def _min_length(n: int) -> Callable[[object], str]:
    def check(v: object) -> str:
        s = _string(v)
        if len(s) < n:
            raise _zod(f"Too small: expected string to have >={n} characters")
        return s

    return check


def _pattern(regex: str, message: str) -> Callable[[object], str]:
    compiled = re.compile(regex)

    def check(v: object) -> str:
        s = _string(v)
        if not compiled.fullmatch(s):
            raise _zod(message)
        return s

    return check


def _starts_with(prefix: str) -> Callable[[object], str]:
    def check(v: object) -> str:
        s = _string(v)
        if not s.startswith(prefix):
            raise _zod(f'Invalid string: must start with "{prefix}"')
        return s

    return check


def _bounded(
    *, integer: bool = False, gt: float | None = None, ge: float | None = None, le: float | None = None
) -> Callable[[object], float]:
    def check(v: object) -> float:
        x = _number(v)
        if integer and not float(x).is_integer():
            raise _zod(f"Invalid input: expected int, received {_received(v)}")
        if integer:
            x = int(x)  # `months: 3.0` is a whole number to zod and must count months here
        if gt is not None and not x > gt:
            raise _zod(f"Too small: expected number to be >{gt:g}")
        if ge is not None and not x >= ge:
            raise _zod(f"Too small: expected number to be >={ge:g}")
        if le is not None and not x <= le:
            raise _zod(f"Too big: expected number to be <={le:g}")
        return x

    return check


def _enum(*options: str) -> Callable[[object], str]:
    def check(v: object) -> str:
        if not isinstance(v, str) or v not in options:
            raise _zod(Kind("enum", options).message(_received(v)))
        return v

    return check


def _scalar(v: object) -> Scalar:
    if isinstance(v, bool | str) or (isinstance(v, int | float) and math.isfinite(v)):
        return v
    raise _zod("Invalid input")


def _optional_name(v: object) -> str | None:
    return None if v is None else _min_length(1)(v)


def _items(n_min: int | None = None, n_max: int | None = None) -> Callable[[list[Any]], list[Any]]:
    def check(v: list[Any]) -> list[Any]:
        if n_min is not None and len(v) < n_min:
            raise _zod(f"Too small: expected array to have >={n_min} items")
        if n_max is not None and len(v) > n_max:
            raise _zod(f"Too big: expected array to have <={n_max} items")
        return v

    return check


Str = Annotated[str, PlainValidator(_string), Kind("string")]
Str1 = Annotated[str, PlainValidator(_min_length(1)), Kind("string")]
Num = Annotated[float, PlainValidator(_number), Kind("number")]
Month = Annotated[str, PlainValidator(_pattern(r"[0-9]{4}-[0-9]{2}", "a month looks like 2026-09")), Kind("string")]
ScalarField = Annotated[Scalar, PlainValidator(_scalar), Kind("scalar")]
PositiveInt = Annotated[int, PlainValidator(_bounded(integer=True, gt=0)), Kind("number")]

AggregateKind = Literal["sum", "mean", "last"]
WindowKind = Literal["point", "last_months", "year_to_date"]
FormulaKind = Literal["measure", "ratio"]
RuleKind = Literal["threshold", "glide"]
Judge = Literal["each", "mean"]


AggregateField = Annotated[
    AggregateKind, PlainValidator(_enum(*get_args(AggregateKind))), Kind("enum", get_args(AggregateKind))
]
WindowKindField = Annotated[
    WindowKind, PlainValidator(_enum(*get_args(WindowKind))), Kind("enum", get_args(WindowKind))
]
FormulaKindField = Annotated[
    FormulaKind, PlainValidator(_enum(*get_args(FormulaKind))), Kind("enum", get_args(FormulaKind))
]
RuleKindField = Annotated[RuleKind, PlainValidator(_enum(*get_args(RuleKind))), Kind("enum", get_args(RuleKind))]
JudgeField = Annotated[Judge, PlainValidator(_enum(*get_args(Judge))), Kind("enum", get_args(Judge))]
UnitField = Annotated[Unit, PlainValidator(_enum(*get_args(Unit))), Kind("enum", get_args(Unit))]
DirectionField = Annotated[Direction, PlainValidator(_enum(*get_args(Direction))), Kind("enum", get_args(Direction))]
# The banks the app folders declare (bookdesk/profiles.py); the configuration names its own, and the
# loader checks it is the folder's.
BankField = Annotated[str, PlainValidator(_enum(*PROFILE_KEYS)), Kind("enum", tuple(PROFILE_KEYS))]


class _Zod(BaseModel):
    """
    zod's object rules: unknown keys are kept long enough to be reported next to the object's own
    rule (zod reports both), explicit nulls are refused where zod's `.optional()` refuses them.
    The one difference: the object's rule, and so its unknown keys, runs only when every field
    passed, where zod also lists an unknown key next to a broken field.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    @field_validator("*", mode="before")
    @classmethod
    def _no_null(cls, v: object, info: Any) -> object:
        name = info.field_name
        field = cls.model_fields[name]
        if v is None and name not in cls._nullable():
            raise _zod(_kind_of(field).message("null"))
        return v

    @classmethod
    def _nullable(cls) -> frozenset[str]:
        return frozenset()

    def _unknown_keys(self) -> list[str]:
        keys = list(self.__pydantic_extra__ or {})
        if not keys:
            return []
        quoted = ", ".join(f'"{k}"' for k in keys)
        return [f"Unrecognized key{'s' if len(keys) > 1 else ''}: {quoted}"]

    def _check(self, rule_holds: bool, message: str) -> None:
        issues = self._unknown_keys() + ([] if rule_holds else [message])
        if issues:
            raise _zod(*issues)

    @model_validator(mode="after")
    def _rules(self) -> _Zod:
        self._check(*self._rule())
        return self

    def _rule(self) -> tuple[bool, str]:
        return True, ""


def _kind_of(field: FieldInfo) -> Kind:
    for m in field.metadata:
        if isinstance(m, Kind):
            return m
    annotation = field.annotation
    args = [a for a in get_args(annotation) if a is not type(None)] if get_origin(annotation) is not None else []
    inner = (
        args[0]
        if len(args) == 1 and get_origin(annotation) is not list and get_origin(annotation) is not dict
        else annotation
    )
    origin = get_origin(inner)
    if origin is list:
        return Kind("array")
    if origin is dict:
        return Kind("record")
    if isinstance(inner, type) and issubclass(inner, BaseModel):
        return Kind("object")
    return Kind("scalar")


# --------------------------------------------------------------------------------------------
# The configuration


class OkrFilter(_Zod):
    """A row filter; every condition given must hold."""

    column: Str1
    equals: ScalarField | None = None
    in_: list[ScalarField] | None = Field(default=None, alias="in")
    not_in: list[ScalarField] | None = None
    gte: Num | None = None
    lte: Num | None = None
    like: Str | None = None

    def _rule(self) -> tuple[bool, str]:
        conditions = (self.equals, self.in_, self.not_in, self.gte, self.lte, self.like)
        return any(c is not None for c in conditions), "a filter needs a condition"


class OkrSide(_Zod):
    column: Str1
    filters: list[OkrFilter] | None = None
    aggregate: AggregateField | None = None


class OkrWindow(_Zod):
    kind: WindowKindField
    months: PositiveInt | None = None

    def _rule(self) -> tuple[bool, str]:
        return self.kind != "last_months" or self.months is not None, "last_months needs months"


class OkrFormula(_Zod):
    kind: FormulaKindField
    query: Str1
    parameters: dict[str, ScalarField] | None = None
    month_column: Annotated[str | None, PlainValidator(_optional_name), Kind("string")]
    filters: list[OkrFilter] | None = None
    measure: OkrSide | None = None
    numerator: OkrSide | None = None
    denominator: OkrSide | None = None
    window: OkrWindow
    scale: Annotated[float, PlainValidator(_bounded(gt=0)), Kind("number")] | None = None

    @classmethod
    def _nullable(cls) -> frozenset[str]:
        return frozenset({"month_column"})

    def _rule(self) -> tuple[bool, str]:
        holds = (
            self.measure is not None
            if self.kind == "measure"
            else self.numerator is not None and self.denominator is not None
        )
        return holds, "a measure needs `measure`; a ratio needs `numerator` and `denominator`"


class OkrStatusRule(_Zod):
    kind: RuleKindField
    months: PositiveInt
    judge: JudgeField
    on_track_at: Num | None = None
    breached_at: Num | None = None
    tolerance: Annotated[float, PlainValidator(_bounded(ge=0)), Kind("number")] | None = None

    def _rule(self) -> tuple[bool, str]:
        if self.kind == "threshold":
            holds = self.on_track_at is not None and self.breached_at is not None
        else:
            holds = self.tolerance is not None
        return holds, "a threshold rule needs on_track_at and breached_at; a glide rule needs tolerance"


class OkrBaseline(_Zod):
    value: Num
    as_of: Month


class OkrTarget(_Zod):
    horizon: Month
    value: Num


class OkrKeyResult(_Zod):
    key: Annotated[
        str, PlainValidator(_pattern(r"kr[0-9]+", r"Invalid string: must match pattern /^kr\d+$/")), Kind("string")
    ]
    title: Str1
    unit: UnitField
    digits: Annotated[int, PlainValidator(_bounded(integer=True, ge=0, le=4)), Kind("number")] | None = None
    direction: DirectionField
    baseline: OkrBaseline
    targets: Annotated[list[OkrTarget], AfterValidator(_items(1)), Kind("array")]
    status_rule: OkrStatusRule
    formula: OkrFormula
    caveats: list[Str1]
    how_to_read: Str1
    agent: Str | None = None
    stale_inputs: Str1 | None = None


class OkrDomain(_Zod):
    domain: Annotated[
        str, PlainValidator(_pattern(r"[a-z-]+", "Invalid string: must match pattern /^[a-z-]+$/")), Kind("string")
    ]
    title: Str1
    page: Annotated[str, PlainValidator(_starts_with("/")), Kind("string")]
    objective: Str1
    impediments: list[Str1]
    key_results: Annotated[list[OkrKeyResult], AfterValidator(_items(3, 5)), Kind("array")]

    def _rule(self) -> tuple[bool, str]:
        keys = [k.key for k in self.key_results]
        return len(set(keys)) == len(keys), "key result keys must be unique"


Address = Annotated[
    str, PlainValidator(_pattern(r"[^@\s]+@[^@\s]+\.[^@\s]+", "an address looks like name@domain")), Kind("string")
]


Hex = Annotated[str, PlainValidator(_pattern(r"#[0-9a-fA-F]{6}", "a colour looks like #1a1a1a")), Kind("string")]


class OkrReportStyle(_Zod):
    """The mail's colours and fonts: the bank's tokens of its ui/skin.css, as mail clients take them."""

    paper: Hex
    ink: Hex
    muted: Hex
    rule: Hex
    band: Hex
    heading_font: Str1
    body_font: Str1


class OkrReport(_Zod):
    """Who receives the bank's daily OKR mail and where its links point (CAU-2155); not part of the wire."""

    recipients: Annotated[
        list[Address],
        AfterValidator(_items(1)),
        Kind("array"),
    ]
    app_url: Annotated[str, PlainValidator(_starts_with("https://")), Kind("string")]
    timezone: Str1
    style: OkrReportStyle


class OkrConfig(_Zod):
    bank: BankField
    written: Annotated[
        str,
        PlainValidator(
            _pattern(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", r"Invalid string: must match pattern /^\d{4}-\d{2}-\d{2}$/")
        ),
        Kind("string"),
    ]
    domains: Annotated[list[OkrDomain], AfterValidator(_items(1)), Kind("array")]
    report: OkrReport | None = None

    def _rule(self) -> tuple[bool, str]:
        names = [d.domain for d in self.domains]
        return len(set(names)) == len(names), "domains must be unique"


# --------------------------------------------------------------------------------------------
# Errors as the TypeScript loader printed them


_BUILT_IN_KINDS = {
    "list_type": "array",
    "dict_type": "record",
    "model_type": "object",
    "model_attributes_type": "object",
}


def _field_at(root: type[BaseModel], loc: Sequence[str | int]) -> FieldInfo | None:
    """The field a location ends in, walking models and the lists and dicts that hold them."""
    model: type[BaseModel] | None = root
    field: FieldInfo | None = None
    for part in loc:
        if isinstance(part, int):
            continue
        if model is None:
            return None
        field = next((f for n, f in model.model_fields.items() if part in (n, f.alias)), None)
        if field is None:
            return None
        model = _model_in(field.annotation)
    return field


def _model_in(annotation: Any) -> type[BaseModel] | None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    for arg in get_args(annotation):
        found = _model_in(arg)
        if found is not None:
            return found
    return None


def format_errors(err: ValidationError, root: type[BaseModel] = OkrConfig) -> str:
    """`path: message; …` with zod's path (dots, list indexes) and zod's words."""
    parts: list[str] = []
    for e in err.errors(include_url=False):
        loc = tuple(e["loc"])
        path = ".".join(str(p) for p in loc)
        ctx = e.get("ctx") or {}
        if e["type"] == "zod":
            parts.extend(f"{path}: {m}" for m in ctx.get("issues", [e["msg"]]))
            continue
        if e["type"] == "missing":
            field = _field_at(root, loc)
            message = _kind_of(field).message("undefined") if field else "Invalid input"
        elif e["type"] in _BUILT_IN_KINDS:
            message = Kind(_BUILT_IN_KINDS[e["type"]]).message(_received(e.get("input")))
        else:
            message = e["msg"]
        parts.append(f"{path}: {message}")
    return "; ".join(parts)
