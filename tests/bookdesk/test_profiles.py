import json

import pytest

from bookdesk.config import APPS_DIR, REPO_ROOT, app_dirs
from bookdesk.profiles import PROFILE_KEYS, BankProfile, is_profile_key, load_profile

pytestmark = pytest.mark.unit


def test_each_app_folder_declares_its_profile_and_it_round_trips() -> None:
    assert PROFILE_KEYS == ["cauchy"]
    for key in PROFILE_KEYS:
        folder = APPS_DIR / key
        raw = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        assert raw["key"] == key == load_profile(folder).key
        assert BankProfile.from_wire(raw).to_wire() == raw


def test_profile_keys() -> None:
    assert is_profile_key("cauchy")
    assert not is_profile_key("abn") and not is_profile_key(None)


def test_app_dirs_follow_where_the_process_starts(tmp_path: object) -> None:
    from pathlib import Path

    folder = Path(str(tmp_path)) / "deployed"
    folder.mkdir()
    (folder / "profile.json").write_text("{}")
    # a deployed app starts inside its own folder and serves that bank only
    assert app_dirs({}, cwd=folder) == [folder.resolve()]
    # BOOKDESK_APP_DIR names one folder wherever the process starts
    assert app_dirs({"BOOKDESK_APP_DIR": str(APPS_DIR / "cauchy")}, cwd=folder) == [(APPS_DIR / "cauchy").resolve()]
    # from a checkout, every folder under src/apps/
    assert [d.name for d in app_dirs({}, cwd=REPO_ROOT)] == ["cauchy"]
