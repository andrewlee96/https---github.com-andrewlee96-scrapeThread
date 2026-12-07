"""Langkah halaman 1 kata kunci di runner (spec 0005), dengan halaman palsu.

Tidak ada browser atau threads.com sungguhan: halaman palsu hanya menjawab panggilan
yang dipakai runner (goto, evaluate, screenshot, mouse, wait_for_timeout).
"""

import json
import logging
import random
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

import scraper.runner as runner_module
from scraper.collector import Listener
from scraper.parser import (
    SEARCH_PRELOADER_NAME,
    SEARCH_QUERY_NAME,
    parse_search_page,
    preloaded_search_page,
)
from scraper.runner import RunSummary
from scraper.settings import Delays, Limits, SecondsRange, Settings
from scraper.storage import connect, new_run_dir, upsert_posts
from scraper.targets import Job, SearchTarget

FIXTURES = Path(__file__).parent / "fixtures"
TARGET = SearchTarget("salt bread")


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@dataclass
class FakeRequest:
    post_data: str
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class FakeResponse:
    request: FakeRequest
    body: str
    url: str = "https://www.threads.com/graphql/query"
    status: int = 200

    def text(self) -> str:
        return self.body


def query_response(fixture: str) -> FakeResponse:
    variables = json.loads(fixture_text(f"{fixture}.variables.json"))["variables"]
    form = urlencode(
        {
            "fb_api_req_friendly_name": SEARCH_QUERY_NAME,
            "variables": json.dumps(variables),
            "fb_dtsg": "TOKEN_RAHASIA",
        }
    )
    return FakeResponse(FakeRequest(form), fixture_text(f"{fixture}.json"))


@dataclass
class FakeMouse:
    def move(self, x: float, y: float) -> None:
        pass

    def wheel(self, dx: float, dy: float) -> None:
        pass


@dataclass
class FakePage:
    scripts: list[str]  # teks blok preloader yang "ada" di HTML
    listener: Listener
    on_open: list[FakeResponse] = field(default_factory=list)  # respons query setelah dibuka
    url: str = "about:blank"
    mouse: FakeMouse = field(default_factory=FakeMouse)
    evaluated_markers: list[Any] = field(default_factory=list)

    def goto(self, url: str, wait_until: str) -> None:
        self.url = url
        self.listener.matched.extend(self.on_open)  # type: ignore[arg-type]

    def wait_for_timeout(self, milliseconds: float) -> None:
        pass

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"")

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        if arg is not None:
            self.evaluated_markers.append(arg)
            return [text for text in self.scripts if arg in text]
        if "scrollY" in expression:
            return [0, 900, 1000]  # selalu dekat dasar halaman
        return [1200, 900]


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(tmp_path / "threads.db")) as connection:
        yield connection


@pytest.fixture(autouse=True)
def raw_dir_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "raw"
    monkeypatch.setattr(
        runner_module,
        "new_run_dir",
        lambda slug, started: new_run_dir(slug, started, root=root),
    )
    return root


def scrape(page: FakePage, db: sqlite3.Connection, limits: Limits) -> RunSummary:
    fast = SecondsRange(1, 1)
    settings = Settings(browser="brave", delays=Delays(fast, fast, fast))
    return runner_module._scrape_target(
        page,  # type: ignore[arg-type]
        db,
        page.listener,
        settings,
        Job(TARGET, limits),
        incremental=True,
        rng=random.Random(5),
    )


def new_listener() -> Listener:
    return Listener(matched=[], statuses=[], seen_names=[])


def test_first_page_comes_from_html_and_never_stops_incremental(
    db: sqlite3.Connection, raw_dir_in_tmp: Path
) -> None:
    preloader = fixture_text("keyword_recent_page_1.html_script.json")
    first = preloaded_search_page((preloader,))
    assert first is not None
    upsert_posts(db, parse_search_page(first, TARGET.name, "2026-12-03T08:00:00").posts)

    page = FakePage(scripts=["{}", preloader], listener=new_listener())
    summary = scrape(page, db, Limits(50, 2, 5, 9))

    assert page.url == TARGET.url
    assert page.evaluated_markers == [SEARCH_PRELOADER_NAME]
    # Semua 4 postingan halaman HTML sudah ada, tetapi run tetap lanjut scroll (AC-9).
    assert summary.stop_reason == "batas scroll tercapai (2/2)"
    assert (summary.pages_saved, summary.unique_posts, summary.updated_in_db) == (1, 4, 4)
    (run_dir,) = raw_dir_in_tmp.iterdir()
    assert run_dir.name.endswith("_search-salt_bread")
    record = json.loads((run_dir / "page_001.json").read_text(encoding="utf-8"))
    assert (record["source"], record["target"], record["variables"]) == (
        "html",
        "search:salt bread",
        None,
    )
    assert record["friendly_name"] == SEARCH_PRELOADER_NAME
    assert record["body"] == first  # hanya {data, extensions}, tanpa HTML lain


def test_missing_preloader_is_a_warning_and_query_pages_still_count(
    db: sqlite3.Connection, raw_dir_in_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    listener = new_listener()
    page = FakePage(
        scripts=[],
        listener=listener,
        on_open=[query_response("keyword_top_page_2"), query_response("keyword_recent_page_2")],
    )
    with caplog.at_level(logging.INFO, logger="scraper.run"):
        summary = scrape(page, db, Limits(5, 3, 5, 3))

    assert "tidak ditemukan di HTML" in caplog.text  # peringatan, bukan tanda bahaya (AC-4)
    assert "Dilewati: respons urutan lain" in caplog.text  # Top dilewati (AC-3)
    assert summary.pages_saved == 1 and summary.unique_posts >= 5
    (run_dir,) = raw_dir_in_tmp.iterdir()
    assert sorted(path.name for path in run_dir.glob("page_*.json")) == ["page_001.json"]
    record = json.loads((run_dir / "page_001.json").read_text(encoding="utf-8"))
    assert (record["source"], record["variables"]["recent"]) == ("graphql", 1)
    assert "TOKEN_RAHASIA" not in (run_dir / "page_001.json").read_text(encoding="utf-8")
    rows = db.execute("SELECT DISTINCT source_target FROM posts").fetchall()
    assert [row[0] for row in rows] == ["search:salt bread"]


def test_unreadable_preloader_block_is_skipped(
    db: sqlite3.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    broken = '{"x": "' + SEARCH_PRELOADER_NAME + '", "rusak'
    page = FakePage(
        scripts=[broken], listener=new_listener(), on_open=[query_response("keyword_recent_page_2")]
    )
    with caplog.at_level(logging.WARNING, logger="scraper.run"):
        summary = scrape(page, db, Limits(5, 3, 5, 3))
    assert "tidak ditemukan di HTML" in caplog.text
    assert summary.pages_saved == 1
