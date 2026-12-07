"""config/targets.yaml -> TagTarget / SearchTarget (Fase 7, docs/specs/0004 dan 0005)."""

from datetime import date, datetime
from pathlib import Path

import pytest

from scraper.errors import ConfigError
from scraper.paths import TARGETS_PATH
from scraper.settings import Limits, Settings
from scraper.targets import (
    Job,
    SearchTarget,
    TagTarget,
    limits_for,
    load_targets,
    make_job,
    parse_targets,
    search_slug,
    search_url,
    tag_url,
    validate_query,
)

BASE = Limits(max_posts=30, max_scrolls=40, max_minutes=8, stop_after_empty_scrolls=3)


def one(**fields: object) -> TagTarget:
    (target,) = parse_targets({"targets": [{"type": "tag", "tag": "foodthreads", **fields}]})
    assert isinstance(target, TagTarget)
    return target


def test_minimal_target_uses_defaults() -> None:
    assert one() == TagTarget(tag="foodthreads", sort="recent", max_posts=None, since=None)
    assert one().name == "tag:foodthreads"


def test_full_target() -> None:
    target = one(tag="#Kuliner", sort="Top", max_posts=50, since=date(2026, 11, 1))
    assert target == TagTarget("kuliner", "top", 50, date(2026, 11, 1))


@pytest.mark.parametrize(
    "since", [date(2026, 11, 1), "2026-11-01", " 2026-11-01 ", datetime(2026, 11, 1, 9, 30)]
)
def test_since_forms(since: object) -> None:
    assert one(since=since).since == date(2026, 11, 1)


def test_disabled_targets_are_left_out() -> None:
    targets = parse_targets(
        {
            "targets": [
                {"type": "tag", "tag": "a", "enabled": False},
                {"type": "tag", "tag": "b", "enabled": True},
                {"type": "tag", "tag": "c"},
            ]
        }
    )
    assert [target.name for target in targets] == ["tag:b", "tag:c"]


def test_same_tag_with_both_sorts_is_allowed() -> None:
    raw = {"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "a", "sort": "top"}]}
    assert len(parse_targets(raw)) == 2


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {"targets": "foodthreads"},
        {"target": [{"type": "tag", "tag": "a"}]},  # salah ketik
        {"targets": []},
        {"targets": [{"type": "tag", "tag": "a", "enabled": False}]},  # tidak ada yang aktif
        {"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "#A"}]},  # ganda
        {"targets": ["foodthreads"]},
        {"targets": [{"tag": "a"}]},  # type wajib
        {"targets": [{"type": "hashtag", "tag": "a"}]},
        {"targets": [{"type": "tag"}]},  # tag wajib
        {"targets": [{"type": "tag", "tag": 123}]},
        {"targets": [{"type": "tag", "tag": "food threads"}]},
        {"targets": [{"type": "tag", "tag": "a", "sort": "terbaru"}]},
        {"targets": [{"type": "tag", "tag": "a", "sort": 1}]},
        {"targets": [{"type": "tag", "tag": "a", "max_posts": 0}]},
        {"targets": [{"type": "tag", "tag": "a", "max_posts": -1}]},
        {"targets": [{"type": "tag", "tag": "a", "since": "1 November"}]},
        {"targets": [{"type": "tag", "tag": "a", "since": 20261101}]},
        {"targets": [{"type": "tag", "tag": "a", "enabled": "ya"}]},
        {"targets": [{"type": "tag", "tag": "a", "max_post": 10}]},  # kolom salah ketik
    ],
)
def test_invalid_targets(raw: object) -> None:
    with pytest.raises(ConfigError):
        parse_targets(raw)


@pytest.mark.parametrize("kind", ["profile", "post"])
def test_planned_types_explain_what_is_missing(kind: str) -> None:
    with pytest.raises(ConfigError, match="belum didukung"):
        parse_targets({"targets": [{"type": kind, "username": "x"}]})


def test_error_names_the_item() -> None:
    with pytest.raises(ConfigError, match=r"targets\[1\]"):
        parse_targets({"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "b!"}]})


def test_make_job_limit_priority() -> None:
    plain, own = TagTarget("a"), TagTarget("b", max_posts=10)
    assert make_job(plain, BASE) == Job(plain, BASE)
    assert make_job(own, BASE).limits.max_posts == 10
    assert make_job(own, BASE, 5).limits.max_posts == 5  # --limit menang
    assert make_job(own, BASE, 5).limits.max_scrolls == 40


def test_project_targets_file_is_valid() -> None:
    assert TagTarget("foodthreads") in load_targets(TARGETS_PATH)


def test_missing_targets_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="run --tag"):
        load_targets(tmp_path / "targets.yaml")


def test_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text("targets: [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_targets(path)


def test_yaml_dates_and_comments(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text(
        "# komentar\ntargets:\n  - type: tag\n    tag: foodthreads\n    since: 2026-11-01\n",
        encoding="utf-8",
    )
    assert load_targets(path) == (TagTarget("foodthreads", since=date(2026, 11, 1)),)


# --- Pencarian kata kunci (spec 0005) ---------------------------------------------------


def search(**fields: object) -> SearchTarget:
    (target,) = parse_targets({"targets": [{"type": "search", "query": "salt bread", **fields}]})
    assert isinstance(target, SearchTarget)
    return target


def test_minimal_search_target() -> None:
    target = search()
    assert target == SearchTarget(query="salt bread", sort="recent", max_posts=None, since=None)
    assert target.name == "search:salt bread"
    assert target.slug == target.folder_slug == "search-salt_bread"
    assert target.url == (
        "https://www.threads.com/search?q=salt%20bread&serp_type=default&filter=recent"
    )


def test_full_search_target() -> None:
    target = search(sort="Top", max_posts=20, since="2026-11-01", enabled=True)
    assert target == SearchTarget("salt bread", "top", 20, date(2026, 11, 1))
    assert target.url == "https://www.threads.com/search?q=salt%20bread&serp_type=default"


@pytest.mark.parametrize("query", ["Salt Bread", " salt bread ", "Roti #1 & kopi/teh?", "ラーメン"])
def test_query_is_kept_exactly_as_typed(query: str) -> None:
    assert search(query=query).query == query
    assert validate_query(query) == query


def test_search_url_escapes_everything() -> None:
    assert search_url("a&b=c/d#e", "top") == (
        "https://www.threads.com/search?q=a%26b%3Dc%2Fd%23e&serp_type=default"
    )


@pytest.mark.parametrize(
    ("query", "slug"),
    [
        ("salt bread", "search-salt_bread"),
        ("Salt  &  Bread!", "search-Salt_Bread_"),
        ("roti_tawar", "search-roti_tawar"),
        ("ラーメン", "search-_"),
        ("a" * 100, "search-" + "a" * 60),
    ],
)
def test_search_slug(query: str, slug: str) -> None:
    assert search_slug(query) == slug


def test_tag_target_slug_and_url_unchanged() -> None:
    target = TagTarget("foodthreads")
    assert (target.slug, target.folder_slug) == ("foodthreads", "tag-foodthreads")
    assert target.url == tag_url("foodthreads", "recent")


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("", "kosong"),
        ("   ", "kosong"),
        ("a" * 101, "100 karakter"),
        ("salt\nbread", "karakter kontrol"),
        ("salt\tbread", "karakter kontrol"),
    ],
)
def test_invalid_query_names_position(query: str, reason: str) -> None:
    raw = {"targets": [{"type": "tag", "tag": "a"}, {"type": "search", "query": query}]}
    with pytest.raises(ConfigError, match=rf"targets\[1\]\.query.*{reason}"):
        parse_targets(raw)


def test_query_of_exactly_100_characters_is_allowed() -> None:
    assert search(query="a" * 100).query == "a" * 100


@pytest.mark.parametrize(
    "item",
    [
        {"type": "search"},  # query wajib
        {"type": "search", "query": 123},
        {"type": "search", "query": None},
        {"type": "search", "query": "x", "tag": "x"},  # kolom milik jenis lain
        {"type": "search", "query": "x", "exact_match": True},
        {"type": "search", "query": "x", "sort": "terbaru"},
        {"type": "search", "query": "x", "max_posts": 0},
        {"type": "tag", "tag": "x", "query": "x"},
    ],
)
def test_invalid_search_items(item: dict) -> None:
    with pytest.raises(ConfigError, match=r"targets\[0\]"):
        parse_targets({"targets": [item]})


def test_duplicate_query_and_sort_is_refused() -> None:
    raw = {
        "targets": [
            {"type": "search", "query": "salt bread"},
            {"type": "search", "query": "salt bread", "sort": "recent"},
        ]
    }
    with pytest.raises(ConfigError, match=r"search:salt bread \(recent\)"):
        parse_targets(raw)


def test_queries_differing_only_in_case_or_sort_are_separate_targets() -> None:
    raw = {
        "targets": [
            {"type": "search", "query": "salt bread"},
            {"type": "search", "query": "Salt Bread"},
            {"type": "search", "query": "salt bread", "sort": "top"},
            {"type": "tag", "tag": "saltbread"},
            {"type": "search", "query": "saltbread"},  # sama dengan tag, tetapi jenis lain
            {"type": "search", "query": "x", "enabled": False},
        ]
    }
    assert len(parse_targets(raw)) == 5


def test_limits_follow_the_target_kind() -> None:
    search_limits = Limits(max_posts=12, max_scrolls=60, max_minutes=20, stop_after_empty_scrolls=4)
    settings = Settings(browser="brave", tag_limits=BASE, search_limits=search_limits)
    assert limits_for(TagTarget("a"), settings) == BASE
    assert limits_for(SearchTarget("a"), settings) == search_limits
    job = make_job(SearchTarget("a", max_posts=7), limits_for(SearchTarget("a"), settings))
    assert (job.limits.max_posts, job.limits.max_scrolls) == (7, 60)
    assert make_job(SearchTarget("a", max_posts=7), search_limits, 3).limits.max_posts == 3


def test_yaml_quoted_query(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text(
        'targets:\n  - type: search\n    query: "Salt Bread "\n    sort: top\n', encoding="utf-8"
    )
    assert load_targets(path) == (SearchTarget("Salt Bread ", sort="top"),)
