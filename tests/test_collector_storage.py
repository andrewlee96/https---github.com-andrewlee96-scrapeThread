import json
from datetime import datetime
from pathlib import Path

import pytest

from scraper.collector import CapturedResponse, is_graphql_url
from scraper.errors import ConfigError
from scraper.storage import graphql_meta, new_run_dir, run_dir_name, save_raw_page
from scraper.targets import normalize_tag, tag_url


@pytest.mark.parametrize("raw", ["foodthreads", "#FoodThreads", "  foodthreads  ", "food_123"])
def test_normalize_tag(raw: str) -> None:
    assert normalize_tag(raw).startswith("food")
    assert normalize_tag(raw) == normalize_tag(raw).lower()


@pytest.mark.parametrize("raw", ["", "#", "food threads", "food&x=1", "a" * 101])
def test_invalid_tags(raw: str) -> None:
    with pytest.raises(ConfigError):
        normalize_tag(raw)


def test_tag_url_recent_by_default() -> None:
    assert tag_url("foodthreads") == (
        "https://www.threads.com/search?q=foodthreads&serp_type=tags&filter=recent"
    )


def test_tag_url_top() -> None:
    assert tag_url("foodthreads", "top") == (
        "https://www.threads.com/search?q=foodthreads&serp_type=tags"
    )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.threads.com/graphql/query", True),
        ("https://www.threads.com/api/graphql", True),
        ("https://www.threads.com/graphql/query?x=1", True),
        ("https://www.threads.com/search?q=graphql", False),
        ("https://evil.example/graphql/query", False),
        ("https://evilthreads.com/graphql/query", False),
        ("not a url", False),
    ],
)
def test_is_graphql_url(url: str, expected: bool) -> None:
    assert is_graphql_url(url) is expected


def test_run_dir_name() -> None:
    assert run_dir_name("tag-foodthreads", datetime(2026, 12, 2, 12, 5, 1)) == (
        "2026-12-02T120501_tag-foodthreads"
    )


def test_save_raw_page_keeps_only_safe_metadata(tmp_path: Path) -> None:
    run_dir = new_run_dir("tag-x", datetime(2026, 12, 2, 12, 0, 0), root=tmp_path)
    captured = CapturedResponse(
        friendly_name="BarcelonaSearchResultsRefetchableQuery",
        status=200,
        url_path="/graphql/query",
        variables={"query": "x"},
        text="{}",
    )
    meta = graphql_meta(captured, "tag:x")
    path = save_raw_page(run_dir, 1, meta, {"data": {}}, datetime(2026, 12, 2, 12, 0, 5))
    assert path.name == "page_001.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert set(record) == {
        "friendly_name",
        "status",
        "url_path",
        "captured_at",
        "variables",
        "target",
        "source",
        "body",
    }
    assert record["body"] == {"data": {}}
    assert (record["target"], record["source"]) == ("tag:x", "graphql")


def test_run_dir_is_never_reused(tmp_path: Path) -> None:
    started = datetime(2026, 12, 2, 12, 0, 0)
    new_run_dir("tag-x", started, root=tmp_path)
    with pytest.raises(FileExistsError):
        new_run_dir("tag-x", started, root=tmp_path)
