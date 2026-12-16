"""
The bank's official files (CAU-2216): each file a folder's `public/brand/SOURCE.md` lists is in the repo
byte for byte, its sha256 the one recorded there; each app's thumbnail is what the Databricks Apps page
takes ("PNG or JPEG, max 250KB, recommended 640 x 360 px").
"""

import hashlib
import re
import struct
from pathlib import Path

import pytest

from bookdesk.banks import banks
from bookdesk.config import REPO_ROOT

pytestmark = pytest.mark.unit

ROW = re.compile(r"^\| `([^`]+)` \|.*\| `([0-9a-f]{64})` \|$", re.MULTILINE)
THUMBNAILS = REPO_ROOT / "resources" / "thumbnails"


def _brand(key: str) -> Path:
    return banks()[key].app_dir / "ui" / "public" / "brand"


def _recorded(key: str) -> dict[str, str]:
    return dict(ROW.findall((_brand(key) / "SOURCE.md").read_text(encoding="utf-8")))


@pytest.mark.parametrize("key", sorted(banks()))
def test_each_official_file_is_the_one_recorded_in_source_md(key: str) -> None:
    recorded = _recorded(key)
    assert f"{key}-logo.svg" in recorded, "every bank ships its official logo"
    for name, sha256 in recorded.items():
        assert hashlib.sha256((_brand(key) / name).read_bytes()).hexdigest() == sha256, name


def test_the_files_are_the_ones_the_issue_names() -> None:
    assert sorted(_recorded("cauchy")) == ["cauchy-favicon.svg", "cauchy-logo.svg"]


@pytest.mark.parametrize("key", sorted(banks()))
def test_each_thumbnail_is_a_png_of_640_by_360_under_250_kb(key: str) -> None:
    data = (THUMBNAILS / f"{key}.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (640, 360)
    assert len(data) < 250 * 1024
