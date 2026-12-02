"""Semua exception proyek ada di sini (lihat AGENTS.md, bagian Rules)."""


class ScraperError(Exception):
    """Induk semua error proyek."""


class ConfigError(ScraperError):
    """Isi file di folder config/ tidak valid."""


class BrowserNotFoundError(ScraperError):
    """Browser yang dipilih di settings.yaml tidak ditemukan di laptop ini."""


class BrowserLaunchError(ScraperError):
    """Browser ada, tapi gagal dibuka (mis. profil scraper sedang dipakai jendela lain)."""


class SessionError(ScraperError):
    """Status login tidak bisa diperiksa (mis. browser ditutup terlalu cepat)."""


class NotLoggedInError(ScraperError):
    """Profil scraper belum/tidak lagi login."""


class DatabaseError(ScraperError):
    """Database tidak bisa dipakai (mis. dibuat oleh versi kode yang lebih baru)."""


class ParseError(ScraperError):
    """Respons Threads tidak berbentuk seperti yang diharapkan (lihat docs/specs/0001)."""


class GuardTripped(ScraperError):
    """Tanda bahaya terdeteksi (login wall, checkpoint, 429, ...). Run dihentikan, tidak diulang."""
