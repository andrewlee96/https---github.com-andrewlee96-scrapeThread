import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

from scraper.errors import ParseError
from scraper.parser import (
    SEARCH_PRELOADER_NAME,
    SEARCH_QUERY_NAME,
    compact_variables,
    friendly_name,
    parse_body,
    parse_search_page,
    preloaded_search_page,
    request_variables,
    search_has_next_page,
    search_post_ids,
    search_sort_matches,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def form(**fields: str) -> str:
    return urlencode(fields)


# --- friendly_name & variables -------------------------------------------------


def test_friendly_name_from_form() -> None:
    post_data = form(fb_dtsg="RAHASIA", fb_api_req_friendly_name=SEARCH_QUERY_NAME)
    assert friendly_name(post_data) == SEARCH_QUERY_NAME


@pytest.mark.parametrize("post_data", [None, "", "a=b"])
def test_friendly_name_missing(post_data: str | None) -> None:
    assert friendly_name(post_data) is None


def test_variables_are_read_but_tokens_are_not() -> None:
    post_data = form(fb_dtsg="RAHASIA", lsd="RAHASIA2", variables='{"query": "foodthreads"}')
    variables = request_variables(post_data)
    assert variables == {"query": "foodthreads"}
    assert "RAHASIA" not in json.dumps(variables)


@pytest.mark.parametrize("raw", ["not json", "[1, 2]"])
def test_bad_variables_give_none(raw: str) -> None:
    assert request_variables(form(variables=raw)) is None


def test_no_variables_field() -> None:
    assert request_variables(form(a="b")) is None


# --- parse_body ------------------------------------------------------------------


def test_plain_json() -> None:
    assert parse_body('{"data": {"x": 1}}') == {"data": {"x": 1}}


def test_for_loop_prefix_is_removed() -> None:
    assert parse_body('for (;;);{"data": {}}') == {"data": {}}


def test_multi_line_response_takes_line_with_data() -> None:
    text = '{"label": "x"}\n{"data": {"y": 2}}\n{"extensions": {}}'
    assert parse_body(text) == {"data": {"y": 2}}


@pytest.mark.parametrize("text", ["", "   ", "<html>", "[1, 2]", "a\nb"])
def test_unreadable_bodies_raise(text: str) -> None:
    with pytest.raises(ParseError):
        parse_body(text)


# --- search results (memakai respons asli di tests/fixtures) ---------------------


def test_fixture_page_1_has_20_unique_ids() -> None:
    ids = search_post_ids(load_fixture("tag_recent_scroll_1.json"))
    assert len(ids) == 20
    assert len(set(ids)) == 20
    assert all(post_id.isdigit() for post_id in ids)


def test_fixture_pages_do_not_overlap() -> None:
    page_1 = set(search_post_ids(load_fixture("tag_recent_scroll_1.json")))
    page_2 = set(search_post_ids(load_fixture("tag_recent_scroll_2.json")))
    assert len(page_2) == 20
    assert not page_1 & page_2


def test_fixture_has_next_page() -> None:
    assert search_has_next_page(load_fixture("tag_recent_scroll_1.json")) is True


def test_missing_search_results_raises() -> None:
    with pytest.raises(ParseError):
        search_post_ids({"data": {"somethingElse": {}}})
    with pytest.raises(ParseError):
        search_post_ids({"errors": [{"message": "x"}]})


def test_broken_edges_are_skipped() -> None:
    payload = {
        "data": {
            "searchResults": {
                "edges": [
                    {"node": {"thread": {"thread_items": [{"post": {"pk": "1"}}]}}},
                    {"node": {"thread": {"thread_items": []}}},
                    {"node": None},
                    {"node": {"thread": {"thread_items": [{"post": {"pk": None}}]}}},
                    {"node": {"thread": {"thread_items": [{"post": "bukan objek"}]}}},
                ],
                "page_info": {"has_next_page": False},
            }
        }
    }
    assert search_post_ids(payload) == ("1",)
    assert search_has_next_page(payload) is False


def test_missing_page_info_means_no_next_page() -> None:
    assert search_has_next_page({"data": {"searchResults": {"edges": []}}}) is False


# --- variables: urutan & ringkas --------------------------------------------------


def test_relay_flags_are_dropped() -> None:
    variables = {"query": "x", "recent": 1, "__relay_internal__pv__BarcelonaIsDesktop": True}
    assert compact_variables(variables) == {"query": "x", "recent": 1}
    assert compact_variables(None) is None


@pytest.mark.parametrize(
    ("recent", "sort", "expected"),
    [
        (1, "recent", True),
        (0, "recent", False),  # halaman Teratas yang dimuat lebih dulu -> dibuang
        (0, "top", True),
        (1, "top", False),
        (True, "recent", True),
    ],
)
def test_sort_matching(recent: object, sort: str, expected: bool) -> None:
    assert search_sort_matches({"recent": recent}, sort) is expected  # type: ignore[arg-type]


@pytest.mark.parametrize("variables", [None, {}, {"recent": None}])
def test_unknown_sort(variables: dict | None) -> None:
    assert search_sort_matches(variables, "recent") is None


# --- Pencarian kata kunci: halaman 1 dari blok preloader HTML (spec 0005) ---------------

KEYWORD = "search:salt bread"


def preloader_text() -> str:
    return (FIXTURES / "keyword_recent_page_1.html_script.json").read_text(encoding="utf-8")


def test_preloaded_page_is_read_from_script_text() -> None:
    page = preloaded_search_page(("{}", "tidak relevan", preloader_text()))
    assert page == load_fixture("keyword_recent_page_1.json")
    assert set(page or {}) == {"data", "extensions"}


def test_preloaded_page_posts_and_cursor() -> None:
    page = preloaded_search_page((preloader_text(),))
    assert page is not None
    parsed = parse_search_page(page, KEYWORD, "2026-12-03T10:00:00")
    assert (len(parsed.posts), parsed.skipped, parsed.has_next_page) == (4, 0, True)
    assert {post.source_target for post in parsed.posts} == {KEYWORD}
    cursor = page["data"]["searchResults"]["page_info"]["end_cursor"]
    assert cursor.startswith("streaming:") and cursor.endswith(":1")


@pytest.mark.parametrize(
    "texts",
    [
        (),
        ('{"require": []}',),  # tanpa penanda
        ('{"x": "BarcelonaSearchResultsQueryRelayPreloader_1", "result": {"data": {}}}',),
        ('["BarcelonaSearchResultsQueryRelayPreloader_1", {"result": {"rusak"',),  # JSON rusak
        ('"BarcelonaSearchResultsQueryRelayPreloader_1"',),  # bukan objek
    ],
)
def test_preloaded_page_missing_or_unreadable(texts: tuple[str, ...]) -> None:
    assert preloaded_search_page(texts) is None


def test_preloaded_page_found_in_nested_list() -> None:
    body = {"data": {"searchResults": {"edges": []}}, "extensions": {"x": 1}}
    text = json.dumps({"a": [[1, {"id": SEARCH_PRELOADER_NAME, "result": body}]]})
    assert preloaded_search_page((text,)) == body


def test_keyword_query_pages_carry_ten_results_and_every_post_is_kept() -> None:
    payload = load_fixture("keyword_recent_page_2.json")
    parsed = parse_search_page(payload, KEYWORD, "2026-12-03T10:00:00")
    assert len(parsed.posts) + parsed.skipped == len(payload["data"]["searchResults"]["edges"])
    assert parsed.posts and {post.source_target for post in parsed.posts} == {KEYWORD}
    # Threads juga menampilkan postingan yang teksnya tidak memuat kata kunci (AC-8).
    assert any("salt bread" not in post.text.lower() for post in parsed.posts)


@pytest.mark.parametrize(
    ("fixture", "recent_ok", "top_ok"),
    [
        ("keyword_recent_page_2", True, False),
        ("keyword_recent_page_2_later", True, False),
        ("keyword_top_page_2", False, True),
        ("keyword_top_page_3", False, True),
    ],
)
def test_keyword_variables_sort(fixture: str, recent_ok: bool, top_ok: bool) -> None:
    variables = load_fixture(f"{fixture}.variables.json")["variables"]
    assert (variables["query"], variables["search_surface"]) == ("salt bread", "default")
    assert search_sort_matches(variables, "recent") is recent_ok
    assert search_sort_matches(variables, "top") is top_ok
