"""Membaca config/settings.yaml menjadi objek `Settings` yang tidak bisa diubah."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from scraper.errors import ConfigError
from scraper.paths import SETTINGS_PATH

BrowserName = Literal["brave", "chrome"]
SUPPORTED_BROWSERS: tuple[BrowserName, ...] = ("brave", "chrome")
ExportFormat = Literal["csv", "json"]
EXPORT_FORMATS: tuple[ExportFormat, ...] = ("csv", "json")
DEFAULT_SETTINGS_PATH = SETTINGS_PATH

MIN_DELAY_SECONDS = 1.0
# Batas atas pengaman. `max_posts` dan `max_minutes` sengaja TIDAK punya batas atas:
# angkanya keputusan pengguna (2026-12-02); cukup lebih dari 0.
CEILINGS = {
    "max_scrolls": 100,
    "stop_after_empty_scrolls": 20,
    "max_runs_per_day": 6,
    "max_consecutive_errors": 10,
    "max_targets_per_run": 10,
}
MIN_COOLDOWN_HOURS = 24.0  # cooldown setelah tanda bahaya tidak boleh lebih singkat
MAX_COOLDOWN_HOURS = 168.0  # satu minggu


@dataclass(frozen=True)
class SecondsRange:
    low: float
    high: float


@dataclass(frozen=True)
class Delays:
    action: SecondsRange
    scroll: SecondsRange
    between_targets: SecondsRange = SecondsRange(60, 180)  # dipakai mulai Fase 7


@dataclass(frozen=True)
class HoursRange:
    """Rentang jam, mis. jam operasi 8–22 atau cooldown 24–48 jam."""

    low: float
    high: float


@dataclass(frozen=True)
class Safety:
    # None = dimatikan (`false` di settings.yaml), untuk run manual. Cooldown TIDAK bisa dimatikan.
    active_hours: HoursRange | None = HoursRange(
        8, 22
    )  # jam laptop; mulai inklusif, akhir eksklusif
    max_runs_per_day: int | None = 3
    cooldown_hours: HoursRange = HoursRange(24, 48)  # dipilih acak setelah tanda bahaya
    max_consecutive_errors: int = 3  # respons tanpa data berturut-turut -> tanda bahaya
    max_targets_per_run: int = 5  # dipakai mulai Fase 7


@dataclass(frozen=True)
class Limits:
    max_posts: int
    max_scrolls: int
    max_minutes: float
    stop_after_empty_scrolls: int


DEFAULT_DELAYS = Delays(action=SecondsRange(3, 8), scroll=SecondsRange(2, 6))
DEFAULT_SAFETY = Safety()
DEFAULT_TAG_LIMITS = Limits(max_posts=30, max_scrolls=40, max_minutes=8, stop_after_empty_scrolls=3)


@dataclass(frozen=True)
class Settings:
    browser: BrowserName
    delays: Delays = DEFAULT_DELAYS
    tag_limits: Limits = DEFAULT_TAG_LIMITS
    search_limits: Limits = DEFAULT_TAG_LIMITS  # pencarian kata kunci (spec 0005)
    safety: Safety = DEFAULT_SAFETY
    auto_export: ExportFormat | None = None  # export otomatis setelah run selesai normal


def parse_browser(value: object) -> BrowserName:
    """Validasi nama browser. Fungsi murni."""
    if not isinstance(value, str) or value.strip().lower() not in SUPPORTED_BROWSERS:
        choices = ", ".join(SUPPORTED_BROWSERS)
        raise ConfigError(f"'browser' harus salah satu dari: {choices} (sekarang: {value!r})")
    return cast(BrowserName, value.strip().lower())


def parse_auto_export(value: object) -> ExportFormat | None:
    """`csv`, `json`, atau `false`/kosong = mati. Fungsi murni."""
    if value is None or value is False:
        return None
    if not isinstance(value, str) or value.strip().lower() not in EXPORT_FORMATS:
        raise ConfigError(f"'auto_export' harus csv, json, atau false (sekarang: {value!r})")
    return cast(ExportFormat, value.strip().lower())


def _mapping(value: object, where: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(f"'{where}' harus berisi pasangan 'nama: nilai'.")
    return cast(Mapping[str, Any], value)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def parse_range(value: object, default: SecondsRange, where: str) -> SecondsRange:
    """`[low, high]` dalam detik, minimal 1 detik, low <= high. Fungsi murni."""
    if value is None:
        return default
    if not isinstance(value, list | tuple) or len(value) != 2 or not all(map(_is_number, value)):
        raise ConfigError(f"'{where}' harus berbentuk [paling_cepat, paling_lama], mis. [3, 8].")
    low, high = float(value[0]), float(value[1])
    if low < MIN_DELAY_SECONDS or low > high:
        raise ConfigError(
            f"'{where}' tidak valid: minimal {MIN_DELAY_SECONDS:g} detik dan "
            f"angka pertama tidak boleh lebih besar dari angka kedua (sekarang: {value!r})."
        )
    return SecondsRange(low, high)


def parse_limit(value: object, default: float, name: str) -> float:
    """Bilangan positif, tidak melewati batas atas pengaman bila ada. Fungsi murni."""
    if value is None:
        return default
    ceiling = CEILINGS.get(name)
    number = float(cast(float, value)) if _is_number(value) else None
    if number is None or number <= 0:
        raise ConfigError(f"'{name}' harus angka lebih dari 0 (sekarang: {value!r}).")
    if ceiling is not None and number > ceiling:
        raise ConfigError(f"'{name}' paling besar {ceiling} (sekarang: {value!r}).")
    return number


def parse_limits(raw: object, default: Limits, where: str) -> Limits:
    data = _mapping(raw, where)
    return Limits(
        max_posts=int(parse_limit(data.get("max_posts"), default.max_posts, "max_posts")),
        max_scrolls=int(parse_limit(data.get("max_scrolls"), default.max_scrolls, "max_scrolls")),
        max_minutes=parse_limit(data.get("max_minutes"), default.max_minutes, "max_minutes"),
        stop_after_empty_scrolls=int(
            parse_limit(
                data.get("stop_after_empty_scrolls"),
                default.stop_after_empty_scrolls,
                "stop_after_empty_scrolls",
            )
        ),
    )


def parse_active_hours(value: object, default: HoursRange | None) -> HoursRange | None:
    """`[mulai, selesai]` jam bulat 0–24, mulai < selesai; `false` = dimatikan. Fungsi murni."""
    if value is None:
        return default
    if value is False:
        return None
    where = "safety.active_hours"
    if (
        not isinstance(value, list | tuple)
        or len(value) != 2
        or not all(isinstance(hour, int) and not isinstance(hour, bool) for hour in value)
    ):
        raise ConfigError(f"'{where}' harus berbentuk [jam_mulai, jam_selesai], mis. [8, 22].")
    start, end = int(value[0]), int(value[1])
    if not 0 <= start < end <= 24:
        raise ConfigError(
            f"'{where}' tidak valid: jam 0–24 dan jam mulai harus lebih awal (sekarang: {value!r})."
        )
    return HoursRange(start, end)


def parse_cooldown_hours(value: object, default: HoursRange) -> HoursRange:
    """`[paling_singkat, paling_lama]` jam, minimal 24, maksimal 168. Fungsi murni."""
    if value is None:
        return default
    where = "safety.cooldown_hours"
    if not isinstance(value, list | tuple) or len(value) != 2 or not all(map(_is_number, value)):
        raise ConfigError(
            f"'{where}' harus berbentuk [paling_singkat, paling_lama], mis. [24, 48]."
        )
    low, high = float(value[0]), float(value[1])
    if not MIN_COOLDOWN_HOURS <= low <= high <= MAX_COOLDOWN_HOURS:
        raise ConfigError(
            f"'{where}' tidak valid: antara {MIN_COOLDOWN_HOURS:g} dan {MAX_COOLDOWN_HOURS:g} jam, "
            f"angka pertama tidak boleh lebih besar (sekarang: {value!r})."
        )
    return HoursRange(low, high)


def parse_runs_per_day(value: object, default: int | None) -> int | None:
    """Kuota run per hari (1–6); `false` = dimatikan. Fungsi murni."""
    if value is False:
        return None
    return default if value is None else int(parse_limit(value, 0, "max_runs_per_day"))


def parse_safety(raw: object, default: Safety) -> Safety:
    data = _mapping(raw, "safety")

    def whole(name: str, fallback: int) -> int:
        return int(parse_limit(data.get(name), fallback, name))

    return Safety(
        active_hours=parse_active_hours(data.get("active_hours"), default.active_hours),
        max_runs_per_day=parse_runs_per_day(data.get("max_runs_per_day"), default.max_runs_per_day),
        cooldown_hours=parse_cooldown_hours(data.get("cooldown_hours"), default.cooldown_hours),
        max_consecutive_errors=whole("max_consecutive_errors", default.max_consecutive_errors),
        max_targets_per_run=whole("max_targets_per_run", default.max_targets_per_run),
    )


def parse_settings(raw: object) -> Settings:
    """Ubah isi YAML mentah menjadi `Settings`. Fungsi murni."""
    data = _mapping(raw, "settings.yaml")
    delays = _mapping(data.get("delays"), "delays")
    limits = _mapping(data.get("limits"), "limits")
    return Settings(
        browser=parse_browser(data.get("browser", "brave")),
        delays=Delays(
            action=parse_range(
                delays.get("action_seconds"), DEFAULT_DELAYS.action, "delays.action_seconds"
            ),
            scroll=parse_range(
                delays.get("scroll_seconds"), DEFAULT_DELAYS.scroll, "delays.scroll_seconds"
            ),
            between_targets=parse_range(
                delays.get("between_targets_seconds"),
                DEFAULT_DELAYS.between_targets,
                "delays.between_targets_seconds",
            ),
        ),
        tag_limits=parse_limits(limits.get("tag"), DEFAULT_TAG_LIMITS, "limits.tag"),
        search_limits=parse_limits(limits.get("search"), DEFAULT_TAG_LIMITS, "limits.search"),
        safety=parse_safety(data.get("safety"), DEFAULT_SAFETY),
        auto_export=parse_auto_export(data.get("auto_export")),
    )


def load_settings(path: Path = DEFAULT_SETTINGS_PATH) -> Settings:
    """Baca file pengaturan dari disk."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ConfigError(f"File pengaturan tidak ditemukan: {path}") from error
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"Format YAML di {path} tidak valid: {error}") from error
    return parse_settings(raw)
