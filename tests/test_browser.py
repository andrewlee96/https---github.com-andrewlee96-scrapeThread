import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from playwright.sync_api import BrowserContext

from scraper.browser import (
    BLANK_PAGE,
    BRAVE_EXECUTABLE,
    LaunchOptions,
    classify_launch_error,
    ensure_profile_dir,
    launch_options,
    tidy_tabs,
)
from scraper.errors import BrowserLaunchError, BrowserNotFoundError


def test_brave_uses_its_app_file() -> None:
    assert launch_options("brave") == LaunchOptions(channel=None, executable_path=BRAVE_EXECUTABLE)


def test_chrome_uses_playwright_channel() -> None:
    assert launch_options("chrome") == LaunchOptions(channel="chrome", executable_path=None)


def test_missing_chrome_is_reported_as_not_found() -> None:
    error = classify_launch_error("chrome", "Chromium distribution 'chrome' is not found at ...")
    assert isinstance(error, BrowserNotFoundError)


def test_other_launch_failures_mention_open_window() -> None:
    error = classify_launch_error("brave", "Target page, context or browser has been closed\n...")
    assert isinstance(error, BrowserLaunchError)
    assert "Target page, context or browser has been closed" in str(error)
    assert "jendela scraper lain" in str(error)


def test_empty_launch_message_still_gives_clear_error() -> None:
    assert isinstance(classify_launch_error("brave", ""), BrowserLaunchError)


def test_profile_dir_is_private(tmp_path: Path) -> None:
    profile = ensure_profile_dir(tmp_path / "browser_profile")
    assert profile.is_dir()
    assert stat.S_IMODE(profile.stat().st_mode) == 0o700


def test_profile_dir_permissions_are_tightened_if_it_exists(tmp_path: Path) -> None:
    existing = tmp_path / "browser_profile"
    existing.mkdir(mode=0o755)
    ensure_profile_dir(existing)
    assert stat.S_IMODE(existing.stat().st_mode) == 0o700


@dataclass
class FakePage:
    owner: "FakeContext"
    url: str
    closed: bool = False

    def close(self) -> None:
        self.closed = True
        self.owner.open_pages.remove(self)

    def goto(self, url: str) -> None:
        self.url = url


@dataclass
class FakeContext:
    open_pages: list[FakePage] = field(default_factory=list)

    @property
    def pages(self) -> list[FakePage]:
        return list(self.open_pages)

    def new_page(self) -> FakePage:
        page = FakePage(self, "about:blank")
        self.open_pages.append(page)
        return page


def test_tidy_tabs_closes_tabs_restored_from_last_session() -> None:
    context = FakeContext()
    for url in (
        "https://www.threads.com/search?q=a",
        "https://www.threads.com/@x",
        "chrome://newtab",
    ):
        context.open_pages.append(FakePage(context, url))
    first, *rest = context.pages

    kept = tidy_tabs(cast(BrowserContext, context))

    assert kept is first
    assert context.pages == [first]
    assert first.url == BLANK_PAGE
    assert all(page.closed for page in rest)


def test_tidy_tabs_opens_a_tab_when_none_is_open() -> None:
    context = FakeContext()

    kept = tidy_tabs(cast(BrowserContext, context))

    assert context.pages == [kept]
    assert kept.url == BLANK_PAGE
