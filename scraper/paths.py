"""Lokasi folder & file proyek. Semua path dihitung dari letak folder proyek."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
SETTINGS_PATH = CONFIG_DIR / "settings.yaml"
TARGETS_PATH = CONFIG_DIR / "targets.yaml"
PROFILE_DIR = PROJECT_ROOT / "browser_profile"  # RAHASIA: cookie login
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "threads.db"
EXPORTS_DIR = DATA_DIR / "exports"
LOGS_DIR = PROJECT_ROOT / "logs"
