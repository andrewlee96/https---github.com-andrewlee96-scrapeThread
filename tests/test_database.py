"""Database SQLite, impor data mentah, dan export (memakai file sementara)."""

import csv
import json
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scraper.collector import CapturedResponse
from scraper.errors import DatabaseError
from scraper.parser import Post, parse_search_page
from scraper.storage import (
    EXPORT_COLUMNS,
    POSTS_SCHEMA,
    SCHEMA_VERSION,
    RawPageMeta,
    connect,
    count_posts,
    csv_cell,
    fetch_for_export,
    finish_run,
    graphql_meta,
    import_run_dir,
    known_post_ids,
    migrate,
    new_run_dir,
    recent_runs,
    save_raw_page,
    start_run,
    target_from_run_dir,
    to_local_time,
    upsert_posts,
    write_export,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_posts(
    name: str = "tag_recent_scroll_1.json", at: str = "2026-12-02T12:00:00"
) -> tuple[Post, ...]:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return parse_search_page(payload, "tag:foodthreads", at).posts


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "threads.db")
    yield connection
    connection.close()


def test_insert_then_update_without_duplicates(db: sqlite3.Connection) -> None:
    first = upsert_posts(db, fixture_posts())
    assert (first.inserted, first.updated) == (20, 0)

    later = tuple(
        replace(post, like_count=(post.like_count or 0) + 100, scraped_at="2026-12-03T09:00:00")
        for post in fixture_posts()
    )
    second = upsert_posts(db, later)
    assert (second.inserted, second.updated) == (0, 20)
    assert count_posts(db) == 20

    row = db.execute(
        "SELECT like_count, first_scraped_at, last_scraped_at FROM posts WHERE post_id = ?",
        ("4043022245618240073",),
    ).fetchone()
    assert row["like_count"] == 115  # angka diperbarui
    assert row["first_scraped_at"] == "2026-12-02T12:00:00"  # tetap waktu pertama
    assert row["last_scraped_at"] == "2026-12-03T09:00:00"


def test_duplicates_inside_one_batch(db: sqlite3.Connection) -> None:
    posts = fixture_posts()
    result = upsert_posts(db, posts + posts[:5])
    assert (result.inserted, result.updated) == (20, 0)


def test_known_post_ids(db: sqlite3.Connection) -> None:
    upsert_posts(db, fixture_posts())
    page_2_ids = tuple(post.post_id for post in fixture_posts("tag_recent_scroll_2.json"))
    assert known_post_ids(db, page_2_ids) == frozenset()
    some = ("4043022245618240073", "999")
    assert known_post_ids(db, some) == frozenset({"4043022245618240073"})
    assert known_post_ids(db, ()) == frozenset()


def test_count_by_target(db: sqlite3.Connection) -> None:
    upsert_posts(db, fixture_posts())
    assert count_posts(db, "tag:foodthreads") == 20
    assert count_posts(db, "tag:lain") == 0


def test_export_rows_are_newest_first(db: sqlite3.Connection) -> None:
    upsert_posts(db, fixture_posts() + fixture_posts("tag_recent_scroll_2.json"))
    rows = fetch_for_export(db)
    assert len(rows) == 40
    created = [row["created_at"] for row in rows]
    assert created == sorted(created, reverse=True)
    assert isinstance(rows[0]["media_urls"], list)
    assert isinstance(rows[0]["is_reply"], bool)
    assert fetch_for_export(db, "tag:lain") == ()


def test_export_by_post_ids_ignores_target_and_keeps_newest_first(
    db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scraper.storage as storage_module

    posts = fixture_posts()
    upsert_posts(db, posts)
    monkeypatch.setattr(storage_module, "EXPORT_ID_CHUNK", 2)  # paksa beberapa query
    wanted = [post.post_id for post in posts[:5]] + [posts[0].post_id, "tidak-ada"]
    rows = fetch_for_export(db, "tag:lain", post_ids=wanted)
    assert {row["post_id"] for row in rows} == {post.post_id for post in posts[:5]}
    keys = [(row["created_at"], row["post_id"]) for row in rows]
    assert keys == sorted(keys, reverse=True)
    assert fetch_for_export(db, post_ids=[]) == ()


def test_csv_export_opens_cleanly(db: sqlite3.Connection, tmp_path: Path) -> None:
    upsert_posts(db, fixture_posts())
    path = write_export(fetch_for_export(db), tmp_path / "out" / "posts.csv", "csv")
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM: Excel membaca UTF-8/emoji dengan benar
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert tuple(rows[0]) == EXPORT_COLUMNS
    assert len(rows) == 20
    assert all(row["url"].startswith("https://www.threads.com/") for row in rows)


def test_json_export(db: sqlite3.Connection, tmp_path: Path) -> None:
    upsert_posts(db, fixture_posts())
    path = write_export(fetch_for_export(db), tmp_path / "posts.json", "json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == 20 and isinstance(data[0]["media_urls"], list)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(["a", "b"], "a | b"), ([], ""), (None, ""), (5, 5), ("teks", "teks")],
)
def test_csv_cell(value: object, expected: object) -> None:
    assert csv_cell(value) == expected


def test_target_from_run_dir() -> None:
    assert target_from_run_dir("2026-12-02T121641_tag-foodthreads") == "tag:foodthreads"
    with pytest.raises(ValueError):
        target_from_run_dir("folder-asing")


def test_import_run_dir_is_idempotent(db: sqlite3.Connection, tmp_path: Path) -> None:
    run_dir = new_run_dir("tag-foodthreads", datetime(2026, 12, 2, 12, 16, 41), root=tmp_path)
    for index, name in enumerate(("tag_recent_scroll_1.json", "tag_recent_scroll_2.json"), 1):
        payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        captured = CapturedResponse("BarcelonaSearchResultsRefetchableQuery", 200, "/", None, "")
        meta = graphql_meta(captured, "tag:foodthreads")
        save_raw_page(run_dir, index, meta, payload, datetime(2026, 12, 2, 12, 17, index))
    shutil.copy(run_dir / "page_001.json", run_dir / "page_003.json")
    (run_dir / "page_004.json").write_text(json.dumps({"body": {"rusak": 1}}), encoding="utf-8")

    first = import_run_dir(db, run_dir)
    assert (first.pages, first.inserted, first.updated, first.unreadable_pages) == (3, 40, 20, 1)
    again = import_run_dir(db, run_dir)
    assert (again.inserted, again.updated) == (0, 60)
    assert count_posts(db, "tag:foodthreads") == 40


def test_schema_version(db: sqlite3.Connection) -> None:
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 2


def test_version_1_database_is_migrated_without_losing_posts(tmp_path: Path) -> None:
    path = tmp_path / "lama.db"
    old = sqlite3.connect(path)  # database seperti buatan Fase 5 (versi 1)
    old.executescript(POSTS_SCHEMA)
    old.execute("PRAGMA user_version = 1")
    old.close()
    with closing(sqlite3.connect(path)) as raw:
        raw.row_factory = sqlite3.Row
        assert migrate(raw) == 1
        upsert_posts(raw, fixture_posts())
    with closing(connect(path)) as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == 2
        assert count_posts(migrated) == 20
        assert recent_runs(migrated) == ()


def test_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "baru.db"
    with closing(sqlite3.connect(path)) as newer:
        newer.execute("PRAGMA user_version = 99")
    with pytest.raises(DatabaseError):
        connect(path)


WIB = timezone(timedelta(hours=7))


def test_run_history_roundtrip(db: sqlite3.Connection) -> None:
    started = datetime(2026, 12, 2, 9, 0, tzinfo=WIB)
    first = start_run(db, "tag:foodthreads", started)
    finish_run(db, first, started + timedelta(minutes=2), "ok", "batas postingan", 30, 12)
    second = start_run(db, "tag:foodthreads", started + timedelta(hours=3))
    until = started + timedelta(hours=30)
    finish_run(
        db, second, started + timedelta(hours=3, minutes=1), "danger", "429", None, None, until
    )
    third = start_run(db, "tag:foodthreads", started + timedelta(hours=4))  # masih jalan / crash

    runs = recent_runs(db)
    assert [run.run_id for run in runs] == [third, second, first]  # terbaru dulu
    assert [run.outcome for run in runs] == ["running", "danger", "ok"]
    assert runs[1].cooldown_until == until
    assert runs[2].cooldown_until is None
    assert runs[2].started_at == started  # zona waktu ikut tersimpan
    row = db.execute("SELECT * FROM runs WHERE run_id = ?", (first,)).fetchone()
    assert (row["message"], row["unique_posts"], row["new_posts"]) == ("batas postingan", 30, 12)
    assert len(recent_runs(db, limit=1)) == 1


def test_post_dataclass_is_immutable() -> None:
    post: Post = fixture_posts()[0]
    with pytest.raises(AttributeError):
        post.text = "diubah"  # type: ignore[misc]


def test_local_time_column() -> None:
    wib = timezone(timedelta(hours=7))
    assert to_local_time("2026-12-02T04:30:31Z", wib) == "2026-12-02 11:30:31"
    assert to_local_time("2026-12-01T20:00:00Z", wib) == "2026-12-02 03:00:00"  # ganti hari


def test_export_rows_have_local_time(db: sqlite3.Connection) -> None:
    upsert_posts(db, fixture_posts())
    row = fetch_for_export(db)[0]
    assert set(row) == set(EXPORT_COLUMNS)
    assert len(row["created_at_local"]) == 19


def _write_page(run_dir: Path, index: int, record: dict) -> None:
    (run_dir / f"page_{index:03d}.json").write_text(json.dumps(record), encoding="utf-8")


def test_import_search_run_reads_target_from_records(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    run_dir = new_run_dir("search-salt_bread", datetime(2026, 12, 3, 9, 0, 0), root=tmp_path)
    html_meta = RawPageMeta(
        "BarcelonaSearchResultsQueryRelayPreloader",
        None,
        "/search",
        None,
        "search:salt bread",
        "html",
    )
    page_1 = json.loads((FIXTURES / "keyword_recent_page_1.json").read_text(encoding="utf-8"))
    save_raw_page(run_dir, 1, html_meta, page_1, datetime(2026, 12, 3, 9, 0, 5))
    record = json.loads((run_dir / "page_001.json").read_text(encoding="utf-8"))
    assert (record["source"], record["variables"], set(record["body"])) == (
        "html",
        None,
        {"data", "extensions"},
    )
    page_2 = json.loads((FIXTURES / "keyword_recent_page_2.json").read_text(encoding="utf-8"))
    captured = CapturedResponse("BarcelonaSearchResultsRefetchableQuery", 200, "/", None, "")
    save_raw_page(
        run_dir, 2, graphql_meta(captured, "search:salt bread"), page_2, datetime(2026, 12, 3, 9, 1)
    )
    result = import_run_dir(db, run_dir)
    assert (result.pages, result.unreadable_pages) == (2, 0)
    assert count_posts(db, "search:salt bread") == result.inserted > 4
    assert count_posts(db, "search:salt_bread") == 0  # bukan dari nama folder


def test_import_old_tag_run_without_target_in_records(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    run_dir = new_run_dir("tag-foodthreads", datetime(2026, 12, 2, 12, 16, 41), root=tmp_path)
    payload = json.loads((FIXTURES / "tag_recent_scroll_1.json").read_text(encoding="utf-8"))
    _write_page(  # bentuk rekaman sebelum spec 0005: tanpa `target` dan `source`
        run_dir,
        1,
        {
            "friendly_name": "x",
            "status": 200,
            "url_path": "/",
            "captured_at": "2026-12-02T12:17:00",
            "variables": None,
            "body": payload,
        },
    )
    assert import_run_dir(db, run_dir).inserted == 20
    assert count_posts(db, "tag:foodthreads") == 20
