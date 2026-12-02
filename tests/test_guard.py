import pytest

from scraper.guard import (
    Progress,
    next_empty_scrolls,
    page_fully_known,
    status_danger,
    stop_reason,
    url_danger,
)
from scraper.settings import Limits

LIMITS = Limits(max_posts=30, max_scrolls=20, max_minutes=8, stop_after_empty_scrolls=3)
OK = Progress(posts=10, scrolls=5, minutes=2.0, empty_scrolls=0, has_next_page=True)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.threads.com/login?next=%2Fsearch",
        "https://www.threads.com/challenge/123/",
        "https://www.threads.com/accounts/suspended/",
        "https://www.threads.com/checkpoint/xyz",
        "https://www.threads.com/accounts/disabled/",
    ],
)
def test_dangerous_urls(url: str) -> None:
    assert url_danger(url) is not None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.threads.com/search?q=foodthreads&serp_type=tags",
        "https://www.threads.com/search?q=login&serp_type=tags",  # kata 'login' di query aman
        "https://www.threads.com/",
    ],
)
def test_safe_urls(url: str) -> None:
    assert url_danger(url) is None


@pytest.mark.parametrize("status", [401, 403, 429])
def test_dangerous_statuses(status: int) -> None:
    assert status_danger(status) is not None


@pytest.mark.parametrize("status", [200, 204, 304, 500])
def test_non_danger_statuses(status: int) -> None:
    assert status_danger(status) is None


def test_keep_going_when_nothing_reached() -> None:
    assert stop_reason(OK, LIMITS) is None


@pytest.mark.parametrize(
    ("progress", "expected"),
    [
        (Progress(30, 5, 2.0, 0, True), "batas postingan"),
        (Progress(10, 5, 2.0, 0, False), "tidak punya halaman berikutnya"),
        (Progress(10, 5, 2.0, 3, True), "tanpa postingan baru"),
        (Progress(10, 20, 2.0, 0, True), "batas scroll"),
        (Progress(10, 5, 8.0, 0, True), "batas waktu"),
    ],
)
def test_each_stop_condition(progress: Progress, expected: str) -> None:
    reason = stop_reason(progress, LIMITS)
    assert reason is not None and expected in reason


def test_post_limit_wins_when_several_reached() -> None:
    reason = stop_reason(Progress(30, 20, 9.0, 3, False), LIMITS)
    assert reason is not None and "batas postingan" in reason


def test_new_posts_reset_empty_count() -> None:
    assert next_empty_scrolls(2, new_posts=5, near_bottom=True) == 0


def test_scrolling_through_loaded_posts_is_not_empty() -> None:
    assert next_empty_scrolls(1, new_posts=0, near_bottom=False) == 1


def test_bottom_without_new_posts_counts_as_empty() -> None:
    assert next_empty_scrolls(1, new_posts=0, near_bottom=True) == 2


def test_caught_up_stops_the_run() -> None:
    progress = Progress(10, 5, 2.0, 0, True, caught_up=True)
    reason = stop_reason(progress, LIMITS)
    assert reason is not None and "sudah ada di database" in reason


def test_page_fully_known() -> None:
    assert page_fully_known(("1", "2"), frozenset({"1", "2", "3"}))
    assert not page_fully_known(("1", "4"), frozenset({"1", "2", "3"}))  # ada yang baru
    assert not page_fully_known((), frozenset({"1"}))  # halaman kosong bukan tanda "sudah"
