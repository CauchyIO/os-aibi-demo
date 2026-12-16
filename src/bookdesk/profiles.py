"""
The bank profiles this process serves, read from each app folder's `profile.json` (`src/apps/<bank>/`
in a checkout, the folder the platform starts in once deployed). The same file is the bank's client
profile, so the vocabulary has one source. The engine names no bank: a bank is whatever folder declares one.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeGuard

from bookdesk.config import APP_DIRS

# A bank's key, the `key` of its profile; a string, since the engine declares no bank itself.
ProfileKey = str
Currency = str


@dataclass(frozen=True)
class BankBrand:
    app_name: str
    tagline: str
    display: str
    text: str
    primary: str
    secondary: str


@dataclass(frozen=True)
class BankProfile:
    key: ProfileKey
    bank_name: str
    short_name: str
    country: str
    currency: Currency
    locale: str
    headline: str
    window_from: str
    window_to: str
    search_example: str
    dev_port: int
    brand: BankBrand

    def to_wire(self) -> dict[str, object]:
        """The shape of `profile.json` and of GET /api/profiles (the client's `BankProfile`)."""
        return {
            "key": self.key,
            "bankName": self.bank_name,
            "shortName": self.short_name,
            "country": self.country,
            "currency": self.currency,
            "locale": self.locale,
            "headline": self.headline,
            "window": {"from": self.window_from, "to": self.window_to},
            "searchExample": self.search_example,
            "devPort": self.dev_port,
            "brand": {
                "appName": self.brand.app_name,
                "tagline": self.brand.tagline,
                "display": self.brand.display,
                "text": self.brand.text,
                "primary": self.brand.primary,
                "secondary": self.brand.secondary,
            },
        }

    @classmethod
    def from_wire(cls, data: dict[str, Any]) -> BankProfile:
        brand = data["brand"]
        return cls(
            key=str(data["key"]),
            bank_name=str(data["bankName"]),
            short_name=str(data["shortName"]),
            country=str(data["country"]),
            currency=str(data["currency"]),
            locale=str(data["locale"]),
            headline=str(data["headline"]),
            window_from=str(data["window"]["from"]),
            window_to=str(data["window"]["to"]),
            search_example=str(data["searchExample"]),
            dev_port=int(data["devPort"]),
            brand=BankBrand(
                app_name=str(brand["appName"]),
                tagline=str(brand["tagline"]),
                display=str(brand["display"]),
                text=str(brand["text"]),
                primary=str(brand["primary"]),
                secondary=str(brand["secondary"]),
            ),
        )


def load_profile(app_dir: Path) -> BankProfile:
    """The profile an app folder declares in its `profile.json`."""
    return BankProfile.from_wire(json.loads((app_dir / "profile.json").read_text(encoding="utf-8")))


def load_profiles(app_dirs: Iterable[Path]) -> dict[ProfileKey, BankProfile]:
    out: dict[ProfileKey, BankProfile] = {}
    for app_dir in app_dirs:
        profile = load_profile(app_dir)
        if profile.key in out:
            raise ValueError(f"two app folders declare the bank '{profile.key}'")
        out[profile.key] = profile
    return out


PROFILES: dict[ProfileKey, BankProfile] = load_profiles(APP_DIRS)
PROFILE_KEYS: list[ProfileKey] = list(PROFILES)


def is_profile_key(value: object) -> TypeGuard[ProfileKey]:
    return isinstance(value, str) and value in PROFILES
