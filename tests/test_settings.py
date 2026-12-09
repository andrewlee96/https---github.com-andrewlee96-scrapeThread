from pathlib import Path

import pytest

from scraper.errors import ConfigError
from scraper.settings import (
    DEFAULT_SETTINGS_PATH,
    DEFAULT_TAG_LIMITS,
    Delays,
    HoursRange,
    Safety,
    SecondsRange,
    Settings,
    load_settings,
    parse_settings,
)


def test_parse_brave() -> None:
    assert parse_settings({"browser": "brave"}).browser == "brave"


def test_parse_is_case_and_space_insensitive() -> None:
    assert parse_settings({"browser": "  Chrome "}).browser == "chrome"


def test_empty_file_defaults_to_brave() -> None:
    assert parse_settings(None) == Settings(browser="brave")  # semua bawaan


@pytest.mark.parametrize("value", ["firefox", "", 3, None])
def test_unknown_browser_is_rejected(value: object) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"browser": value})


def test_non_mapping_is_rejected() -> None:
    with pytest.raises(ConfigError):
        parse_settings(["brave"])


def test_project_settings_file_is_valid() -> None:
    assert load_settings(DEFAULT_SETTINGS_PATH).browser in ("brave", "chrome")


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "tidak-ada.yaml")


def test_invalid_yaml_raises_config_error(tmp_path: Path) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text("browser: [brave\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)


def test_project_settings_file_matches_plan_defaults() -> None:
    # max_posts & max_minutes diisi pengguna sendiri, jadi tidak dipatok di sini.
    settings = load_settings(DEFAULT_SETTINGS_PATH)
    assert settings.delays == Delays(SecondsRange(3, 8), SecondsRange(2, 6))
    assert settings.tag_limits.max_posts > 0 and settings.tag_limits.max_minutes > 0
    assert settings.tag_limits.max_scrolls == 40
    assert settings.tag_limits.stop_after_empty_scrolls == 3


def test_custom_delays_and_limits() -> None:
    settings = parse_settings(
        {
            "delays": {"action_seconds": [4, 9], "scroll_seconds": [2.5, 5]},
            "limits": {"tag": {"max_posts": 10, "max_minutes": 2.5}},
        }
    )
    assert settings.delays.action == SecondsRange(4, 9)
    assert settings.delays.scroll == SecondsRange(2.5, 5)
    assert settings.tag_limits.max_posts == 10
    assert settings.tag_limits.max_minutes == 2.5
    assert settings.tag_limits.max_scrolls == 40  # tetap bawaan


@pytest.mark.parametrize(
    "delays",
    [
        {"action_seconds": [0, 3]},  # terlalu cepat
        {"action_seconds": [8, 3]},  # terbalik
        {"action_seconds": [3]},  # kurang satu angka
        {"scroll_seconds": "3-8"},  # bukan daftar
        {"scroll_seconds": [True, 5]},  # bukan angka
    ],
)
def test_invalid_delays(delays: dict) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"delays": delays})


@pytest.mark.parametrize(
    "tag_limits",
    [
        {"max_posts": 0},
        {"max_minutes": 0},
        {"max_minutes": "lama"},
        {"max_scrolls": -1},
        {"max_scrolls": 101},  # melewati batas atas pengaman
        {"stop_after_empty_scrolls": "tiga"},
    ],
)
def test_invalid_limits(tag_limits: dict) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"limits": {"tag": tag_limits}})


def test_max_posts_and_max_minutes_have_no_ceiling() -> None:
    limits = parse_settings({"limits": {"tag": {"max_posts": 5000, "max_minutes": 240}}})
    assert (limits.tag_limits.max_posts, limits.tag_limits.max_minutes) == (5000, 240)


@pytest.mark.parametrize("section", ["delays", "limits"])
def test_sections_must_be_mappings(section: str) -> None:
    with pytest.raises(ConfigError):
        parse_settings({section: [1, 2]})


def test_project_settings_file_is_in_manual_mode() -> None:
    # Pengguna menjalankan `run` manual (2026-12-02): jam operasi & kuota mati, cooldown tetap.
    settings = load_settings(DEFAULT_SETTINGS_PATH)
    assert settings.safety == Safety(active_hours=None, max_runs_per_day=None)
    assert settings.safety.cooldown_hours == HoursRange(24, 48)
    assert settings.delays.between_targets == SecondsRange(60, 180)


def test_active_hours_and_daily_quota_can_be_switched_off() -> None:
    safety = parse_settings({"safety": {"active_hours": False, "max_runs_per_day": False}}).safety
    assert safety.active_hours is None and safety.max_runs_per_day is None
    assert safety.cooldown_hours == HoursRange(24, 48)  # cooldown tidak ikut mati


def test_empty_safety_values_keep_the_defaults() -> None:
    safety = parse_settings({"safety": {"active_hours": None, "max_runs_per_day": None}}).safety
    assert safety == Safety()


@pytest.mark.parametrize(
    "safety",
    [
        {"active_hours": True},
        {"max_runs_per_day": True},
        {"cooldown_hours": False},  # cooldown tidak bisa dimatikan
        {"max_consecutive_errors": False},
    ],
)
def test_only_hours_and_quota_accept_false(safety: dict) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"safety": safety})


def test_safety_defaults_match_plan() -> None:
    safety = parse_settings({}).safety
    assert safety.active_hours == HoursRange(8, 22)
    assert safety.max_runs_per_day == 3
    assert safety.cooldown_hours == HoursRange(24, 48)
    assert safety.max_consecutive_errors == 3
    assert safety.max_targets_per_run == 5


def test_custom_safety() -> None:
    settings = parse_settings(
        {
            "delays": {"between_targets_seconds": [90, 200]},
            "safety": {
                "active_hours": [9, 21],
                "max_runs_per_day": 2,
                "cooldown_hours": [30, 72.5],
                "max_consecutive_errors": 5,
                "max_targets_per_run": 4,
            },
        }
    )
    assert settings.delays.between_targets == SecondsRange(90, 200)
    assert settings.safety == Safety(HoursRange(9, 21), 2, HoursRange(30, 72.5), 5, 4)


@pytest.mark.parametrize(
    "safety",
    [
        {"active_hours": [22, 8]},  # terbalik
        {"active_hours": [8, 8]},  # kosong
        {"active_hours": [8, 25]},  # jam tidak ada
        {"active_hours": [-1, 10]},
        {"active_hours": [8.5, 22]},  # harus jam bulat
        {"active_hours": [True, 22]},
        {"active_hours": [8]},
        {"active_hours": "8-22"},
        {"cooldown_hours": [12, 24]},  # di bawah 24 jam
        {"cooldown_hours": [48, 24]},  # terbalik
        {"cooldown_hours": [24, 200]},  # lebih dari seminggu
        {"cooldown_hours": [24]},
        {"cooldown_hours": ["24", 48]},
        {"max_runs_per_day": 0},
        {"max_runs_per_day": 7},  # melewati batas atas pengaman
        {"max_consecutive_errors": 11},
        {"max_targets_per_run": 11},
    ],
)
def test_invalid_safety(safety: dict) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"safety": safety})


def test_safety_must_be_mapping() -> None:
    with pytest.raises(ConfigError):
        parse_settings({"safety": [1, 2]})


# --- Export otomatis setelah run -------------------------------------------------------


@pytest.mark.parametrize(("value", "expected"), [("csv", "csv"), (" JSON ", "json")])
def test_auto_export_format(value: object, expected: str) -> None:
    assert parse_settings({"auto_export": value}).auto_export == expected


@pytest.mark.parametrize("value", [False, None])
def test_auto_export_off(value: object) -> None:
    assert parse_settings({"auto_export": value}).auto_export is None


def test_auto_export_is_off_by_default() -> None:
    assert parse_settings({}).auto_export is None


@pytest.mark.parametrize("value", ["xlsx", "", True, 1, ["csv"]])
def test_invalid_auto_export(value: object) -> None:
    with pytest.raises(ConfigError):
        parse_settings({"auto_export": value})


def test_project_settings_file_exports_csv_after_run() -> None:
    assert load_settings(DEFAULT_SETTINGS_PATH).auto_export == "csv"


def test_search_limits_default_to_tag_defaults() -> None:
    settings = parse_settings({"limits": {"tag": {"max_posts": 99}}})
    assert settings.search_limits == DEFAULT_TAG_LIMITS


def test_search_limits_are_read_and_validated() -> None:
    settings = parse_settings({"limits": {"search": {"max_posts": 15, "max_scrolls": 80}}})
    assert (settings.search_limits.max_posts, settings.search_limits.max_scrolls) == (15, 80)
    assert settings.search_limits.max_minutes == DEFAULT_TAG_LIMITS.max_minutes
    assert settings.tag_limits == DEFAULT_TAG_LIMITS
    with pytest.raises(ConfigError, match="max_scrolls"):
        parse_settings({"limits": {"search": {"max_scrolls": 101}}})


def test_project_settings_file_has_search_limits() -> None:
    settings = load_settings(DEFAULT_SETTINGS_PATH)
    assert settings.search_limits.max_posts > 0
    assert settings.search_limits.max_scrolls <= 100
