"""Reads each bank's `okr.yaml` from its app folder, validates it, and checks every query it names is the bank's."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import ValidationError

from bookdesk.data.sql_files import QueryCatalog, SavedQuery, as_catalog
from bookdesk.okr.schema import OkrConfig, format_errors
from bookdesk.profiles import ProfileKey

OkrConfigs = dict[ProfileKey, OkrConfig]


class OkrConfigError(Exception):
    pass


def parse_okr_config(text: str, queries: dict[str, SavedQuery], name: str = "okr") -> OkrConfig:
    try:
        config = OkrConfig.model_validate(yaml.safe_load(text))
    except ValidationError as err:
        raise OkrConfigError(f"{name}: {format_errors(err)}") from None
    for domain in config.domains:
        for kr in domain.key_results:
            where = f"{domain.domain}.{kr.key}"
            saved = queries.get(kr.formula.query)
            if saved is None:
                raise OkrConfigError(
                    # the TypeScript module's wording, which the parity fixture holds; the bank's own queries count too
                    f"{name}: {where} names query '{kr.formula.query}', which is not under config/queries/"
                )
            given = kr.formula.parameters or {}
            declared = {p.name for p in saved.params}
            for p in given:
                if p not in declared:
                    raise OkrConfigError(
                        f"{name}: {where} passes parameter '{p}' that '{kr.formula.query}' does not declare"
                    )
            for q in saved.params:
                if q.default is None and q.name not in given:
                    raise OkrConfigError(f"{name}: {where} leaves parameter '{q.name}' of '{kr.formula.query}' unset")
    return config


def load_okr(files: Mapping[ProfileKey, Path], queries: QueryCatalog | Mapping[str, SavedQuery]) -> OkrConfigs:
    """
    One configuration per bank whose app folder has an `okr.yaml` (`files` maps the bank to that path);
    a bank without one simply has no OKRs. Each is checked against the queries that bank can run.
    """
    catalog = as_catalog(queries)
    out: OkrConfigs = {}
    for bank, path in files.items():
        if not path.is_file():
            continue
        config = parse_okr_config(path.read_text(encoding="utf-8"), catalog.for_bank(bank), f"{bank}/okr.yaml")
        if config.bank != bank:
            raise OkrConfigError(f"{bank}/okr.yaml says bank: {config.bank}")
        out[bank] = config
    return out
