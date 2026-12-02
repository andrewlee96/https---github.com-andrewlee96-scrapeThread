"""Parser postingan lengkap, diuji terhadap respons asli di tests/fixtures/."""

import json
from pathlib import Path
from typing import Any

import pytest

from scraper.errors import ParseError
from scraper.parser import Post, iso_utc, media_urls, parse_post, parse_search_page

FIXTURES = Path(__file__).parent / "fixtures"
TARGET = "tag:foodthreads"
SCRAPED_AT = "2026-12-02T12:00:00"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def page(name: str) -> tuple[Post, ...]:
    return parse_search_page(load(name), TARGET, SCRAPED_AT).posts


def raw_post(**overrides: Any) -> dict[str, Any]:
    post: dict[str, Any] = {
        "pk": "111",
        "code": "ABC",
        "permalink": "https://www.threads.com/@budi/post/ABC",
        "user": {"username": "budi", "pk": "9"},
        "caption": {"text": "halo"},
        "taken_at": 1796185831,
        "like_count": 5,
        "like_and_view_counts_disabled": False,
        "media_type": 19,
        "text_post_app_info": {
            "direct_reply_count": 1,
            "repost_count": 2,
            "quote_count": 3,
            "is_reply": False,
            "reply_to_post_id": None,
            "share_info": {"quoted_post": None},
        },
    }
    post.update(overrides)
    return post


# --- Respons asli ---------------------------------------------------------------------


def test_fixture_pages_parse_completely() -> None:
    for name in ("tag_recent_scroll_1.json", "tag_recent_scroll_2.json"):
        parsed = parse_search_page(load(name), TARGET, SCRAPED_AT)
        assert len(parsed.posts) == 20
        assert parsed.skipped == 0
        assert parsed.has_next_page is True


def test_first_post_fields_match_spec() -> None:
    first = page("tag_recent_scroll_1.json")[0]
    assert first.post_id == "4043022245618240073"
    assert first.code == "Dgbs0_BE8pJ"
    assert first.url == "https://www.threads.com/@ftr.andriyn18/post/Dgbs0_BE8pJ"
    assert first.author_username == "ftr.andriyn18"
    assert first.author_id == "21897555601"
    assert first.created_at == "2026-12-02T04:30:31Z"  # 11:30 WIB
    assert (first.like_count, first.reply_count, first.repost_count, first.quote_count) == (
        15,
        3,
        0,
        0,
    )
    assert first.media_type == 8
    assert first.media_urls and all(url.startswith("https://") for url in first.media_urls)
    assert first.text  # ada teks caption
    assert first.source_target == TARGET
    assert first.scraped_at == SCRAPED_AT


def test_every_fixture_post_is_well_formed() -> None:
    posts = page("tag_recent_scroll_1.json") + page("tag_recent_scroll_2.json")
    assert len({post.post_id for post in posts}) == 40
    for post in posts:
        assert post.url.endswith(f"/post/{post.code}")
        assert post.created_at.endswith("Z")
        assert post.like_count is not None and post.like_count >= 0
        assert post.media_type in (1, 2, 8, 19)
        assert (post.media_type == 19) == (not post.media_urls)


def test_carousel_has_one_url_per_item() -> None:
    data = load("tag_recent_scroll_2.json")
    edges = data["data"]["searchResults"]["edges"]
    raw = next(
        edge["node"]["thread"]["thread_items"][0]["post"]
        for edge in edges
        if edge["node"]["thread"]["thread_items"][0]["post"]["media_type"] == 8
    )
    assert len(media_urls(raw)) == len(raw["carousel_media"])


def test_quote_post_without_caption() -> None:
    quote = next(p for p in page("tag_recent_scroll_2.json") if p.code == "DgbmdmrkcYY")
    assert quote.text == ""
    assert quote.quoted_post_id is not None
    assert quote.media_type == 19


# --- Kasus khusus --------------------------------------------------------------------


def test_hidden_likes_become_none() -> None:
    post = parse_post(raw_post(like_and_view_counts_disabled=True), TARGET, SCRAPED_AT)
    assert post.like_count is None


def test_reply_and_quote_ids() -> None:
    info = {
        "is_reply": True,
        "reply_to_post_id": "777",
        "share_info": {"quoted_post": {"pk": "888"}},
    }
    post = parse_post(raw_post(text_post_app_info=info), TARGET, SCRAPED_AT)
    assert (post.is_reply, post.parent_post_id, post.quoted_post_id) == (True, "777", "888")
    assert post.reply_count is None  # tidak ada di info -> None, bukan 0


def test_missing_permalink_is_rebuilt() -> None:
    post = parse_post(raw_post(permalink=None), TARGET, SCRAPED_AT)
    assert post.url == "https://www.threads.com/@budi/post/ABC"


def test_video_preferred_over_cover_image() -> None:
    raw = raw_post(
        media_type=2,
        video_versions=[{"url": "https://v/1.mp4"}],
        image_versions2={"candidates": [{"url": "https://i/1.jpg"}]},
    )
    assert media_urls(raw) == ("https://v/1.mp4",)


def test_photo_url() -> None:
    raw = raw_post(media_type=1, image_versions2={"candidates": [{"url": "https://i/1.jpg"}]})
    assert media_urls(raw) == ("https://i/1.jpg",)


@pytest.mark.parametrize("missing", ["pk", "code", "user"])
def test_required_fields(missing: str) -> None:
    with pytest.raises(ParseError):
        parse_post(raw_post(**{missing: None}), TARGET, SCRAPED_AT)


@pytest.mark.parametrize("value", [None, "1796185831", True])
def test_bad_timestamp(value: object) -> None:
    with pytest.raises(ParseError):
        iso_utc(value)


def test_unreadable_edges_are_counted_not_fatal() -> None:
    payload = {
        "data": {
            "searchResults": {
                "edges": [
                    {"node": {"thread": {"thread_items": [{"post": raw_post()}]}}},
                    {"node": {"thread": {"thread_items": [{"post": raw_post(pk=None)}]}}},
                    {"node": None},
                ],
                "page_info": {"has_next_page": False},
            }
        }
    }
    parsed = parse_search_page(payload, TARGET, SCRAPED_AT)
    assert [post.post_id for post in parsed.posts] == ["111"]
    assert parsed.skipped == 2
    assert parsed.has_next_page is False
