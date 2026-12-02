"""Login manual SATU KALI dan pemeriksaan sesi.

Skrip ini TIDAK PERNAH mengetik atau menyimpan password. Ia hanya membuka halaman
login di profil scraper; kamu yang mengetik sendiri. Setelah itu sesi tersimpan
di `browser_profile/` dan dipakai ulang oleh perintah lain.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError

from scraper.browser import open_profile_browser
from scraper.errors import SessionError
from scraper.settings import BrowserName

THREADS_HOME = "https://www.threads.com/"
LOGIN_URL = "https://www.threads.com/login"
THREADS_DOMAIN = "threads.com"
SESSION_COOKIE = "sessionid"

Cookie = Mapping[str, Any]


@dataclass(frozen=True)
class SessionState:
    logged_in: bool
    cookie_names: tuple[str, ...]  # hanya NAMA cookie Threads, tidak pernah nilainya


def is_threads_cookie(cookie: Cookie) -> bool:
    domain = str(cookie.get("domain", "")).lstrip(".")
    return domain == THREADS_DOMAIN or domain.endswith("." + THREADS_DOMAIN)


def session_state(cookies: Sequence[Cookie]) -> SessionState:
    """Fungsi murni: daftar cookie browser -> apakah akun Threads sedang login."""
    threads_cookies = [cookie for cookie in cookies if is_threads_cookie(cookie)]
    logged_in = any(
        cookie.get("name") == SESSION_COOKIE and bool(cookie.get("value"))
        for cookie in threads_cookies
    )
    names = tuple(sorted({str(cookie.get("name", "")) for cookie in threads_cookies}))
    return SessionState(logged_in=logged_in, cookie_names=names)


def read_session(context: BrowserContext) -> SessionState:
    try:
        cookies = context.cookies()
    except PlaywrightError as error:
        raise SessionError(
            "Browser sudah ditutup sebelum status login sempat diperiksa. Login yang sudah "
            "selesai tetap tersimpan; cek dengan `uv run python -m scraper check --session`."
        ) from error
    return session_state([dict(cookie) for cookie in cookies])


def _first_page(context: BrowserContext) -> Page:
    return context.pages[0] if context.pages else context.new_page()


def run_login(browser: BrowserName) -> SessionState:
    """Buka halaman login di profil scraper, tunggu kamu login, lalu periksa sesinya."""
    with open_profile_browser(browser) as context:
        page = _first_page(context)
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        print(
            "\nJendela browser scraper sudah terbuka.\n"
            "  1. Login ke Threads dengan AKUN CADANGAN (ketik sendiri di jendela itu).\n"
            "  2. Selesaikan verifikasi bila diminta (kode email/SMS, dsb.).\n"
            "  3. Tunggu sampai beranda Threads tampil.\n"
            "  4. JANGAN tutup jendelanya. Kembali ke terminal ini lalu tekan Enter.\n",
            flush=True,
        )
        input("Tekan Enter setelah login selesai ... ")
        return read_session(context)


def run_session_check(browser: BrowserName, wait_seconds: float = 3.0) -> SessionState:
    """Buka beranda Threads dengan profil scraper dan periksa apakah masih login."""
    with open_profile_browser(browser) as context:
        page = _first_page(context)
        page.goto(THREADS_HOME, wait_until="domcontentloaded")
        page.wait_for_timeout(wait_seconds * 1000)
        return read_session(context)
