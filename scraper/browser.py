"""Membuka browser asli (Brave atau Chrome) lewat Playwright.

Modul "pinggir": menyentuh browser dan folder profil. Pilihan browser diatur di
config/settings.yaml.

Dua cara membuka browser:
- `read_page_title`: profil sementara, tanpa login, langsung dibuang (untuk `check`).
- `open_profile_browser`: profil tetap di `browser_profile/` yang menyimpan login
  akun cadangan. Folder itu RAHASIA (berisi cookie login) dan ada di .gitignore.
  Browser memulihkan tab sesi sebelumnya dari profil ini, jadi saat dibuka dan
  sebelum ditutup semua tab dirapikan menjadi satu tab kosong (`tidy_tabs`).
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import BrowserContext, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from scraper.errors import BrowserLaunchError, BrowserNotFoundError, ScraperError
from scraper.paths import PROFILE_DIR
from scraper.settings import BrowserName

log = logging.getLogger(__name__)

BLANK_PAGE = "about:blank"
BRAVE_EXECUTABLE = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
INSTALL_HINTS: dict[BrowserName, str] = {
    "brave": "Pasang Brave dari https://brave.com/download/",
    "chrome": "Pasang Google Chrome dari https://www.google.com/chrome/",
}


@dataclass(frozen=True)
class LaunchOptions:
    """Cara Playwright menemukan browser: lewat `channel` (Chrome) atau path file (Brave)."""

    channel: str | None
    executable_path: Path | None


def launch_options(browser: BrowserName) -> LaunchOptions:
    """Fungsi murni: nama browser -> cara meluncurkannya."""
    if browser == "brave":
        return LaunchOptions(channel=None, executable_path=BRAVE_EXECUTABLE)
    return LaunchOptions(channel="chrome", executable_path=None)


def not_found_error(browser: BrowserName) -> BrowserNotFoundError:
    return BrowserNotFoundError(
        f"Browser '{browser}' tidak ditemukan. {INSTALL_HINTS[browser]}, "
        "atau ganti 'browser' di config/settings.yaml."
    )


def classify_launch_error(browser: BrowserName, message: str) -> ScraperError:
    """Fungsi murni: pesan error Playwright saat membuka browser -> error proyek yang jelas."""
    if "is not found" in message or "doesn't exist" in message:
        return not_found_error(browser)
    first_line = message.strip().splitlines()[0] if message.strip() else "tanpa pesan"
    return BrowserLaunchError(
        f"Gagal membuka {browser}: {first_line}. Jika jendela scraper lain masih terbuka "
        "(mis. dari perintah `login`), tutup dulu lalu coba lagi."
    )


def _require_executable(browser: BrowserName, options: LaunchOptions) -> None:
    if options.executable_path is not None and not options.executable_path.exists():
        raise not_found_error(browser)


def ensure_profile_dir(path: Path = PROFILE_DIR) -> Path:
    """Buat folder profil bila belum ada, hanya bisa dibaca akun Mac kamu sendiri (700)."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def read_page_title(browser: BrowserName, url: str, wait_seconds: float = 3.0) -> str:
    """Buka `url` di jendela browser yang terlihat, tunggu sebentar, kembalikan judulnya.

    Memakai profil sementara (tanpa login, terpisah dari profil Brave/Chrome pribadimu),
    lalu menutupnya.
    """
    options = launch_options(browser)
    _require_executable(browser, options)

    with sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch(
                channel=options.channel,
                executable_path=options.executable_path,
                headless=False,
            )
        except PlaywrightError as error:
            raise classify_launch_error(browser, error.message) from error
        try:
            page = instance.new_page()
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(wait_seconds * 1000)
            return page.title()
        finally:
            instance.close()


def tidy_tabs(context: BrowserContext) -> Page:
    """Sisakan satu tab kosong: tutup tab lain (mis. pulihan dari sesi sebelumnya)."""
    page = context.pages[0] if context.pages else context.new_page()
    for extra in context.pages[1:]:
        extra.close()
    page.goto(BLANK_PAGE)
    return page


def _tidy_before_close(context: BrowserContext) -> None:
    """Rapikan tab sebelum browser ditutup agar sesi berikutnya tidak memulihkannya."""
    try:
        tidy_tabs(context)
    except PlaywrightError as error:
        log.warning("Tab tidak sempat dirapikan sebelum browser ditutup: %s", error.message)


@contextmanager
def open_profile_browser(
    browser: BrowserName, profile_dir: Path = PROFILE_DIR
) -> Iterator[BrowserContext]:
    """Buka browser dengan profil tetap (login tersimpan), jendela terlihat.

    `no_viewport=True`: ukuran halaman mengikuti jendela sungguhan, bukan ukuran
    tiruan bawaan Playwright. Yang diserahkan ke pemanggil selalu berisi tepat satu
    tab kosong (`context.pages[0]`).
    """
    options = launch_options(browser)
    _require_executable(browser, options)

    with sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                str(ensure_profile_dir(profile_dir)),
                channel=options.channel,
                executable_path=options.executable_path,
                headless=False,
                no_viewport=True,
            )
        except PlaywrightError as error:
            raise classify_launch_error(browser, error.message) from error
        try:
            tidy_tabs(context)
            yield context
        finally:
            _tidy_before_close(context)
            context.close()
