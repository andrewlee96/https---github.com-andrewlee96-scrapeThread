"""Membaca respons GraphQL Threads. Semua fungsi di sini MURNI (tanpa browser/file).

Struktur respons: docs/specs/0001-tag-search-response.md.
Fase 4: ID postingan (anti-duplikat & kondisi berhenti).
Fase 5: pemetaan lengkap ke objek `Post` (`parse_search_page`).
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast
from urllib.parse import parse_qs

from scraper.errors import ParseError

SEARCH_QUERY_NAME = "BarcelonaSearchResultsRefetchableQuery"  # halaman berikutnya (scroll)
SEARCH_FIRST_PAGE_NAME = "BarcelonaSearchResultsQuery"  # halaman pertama saat dibuka
SEARCH_QUERY_NAMES = frozenset({SEARCH_QUERY_NAME, SEARCH_FIRST_PAGE_NAME})
# Halaman 1 pencarian kata kunci tertanam di HTML, bukan respons `query` (spec 0005).
SEARCH_PRELOADER_NAME = "BarcelonaSearchResultsQueryRelayPreloader"
JSON_PREFIX = "for (;;);"
RELAY_FLAG_PREFIX = "__relay_internal__"

TagSort = Literal["recent", "top"]


def _form_field(post_data: str | None, name: str) -> str | None:
    if not post_data:
        return None
    values = parse_qs(post_data, keep_blank_values=True).get(name)
    return values[0] if values else None


def friendly_name(post_data: str | None) -> str | None:
    """Ambil `fb_api_req_friendly_name` dari isi form permintaan GraphQL."""
    return _form_field(post_data, "fb_api_req_friendly_name")


def request_variables(post_data: str | None) -> dict[str, Any] | None:
    """Ambil HANYA field `variables` (kata kunci, cursor, dsb.).

    Field lain di form (fb_dtsg, lsd, jazoest, ...) adalah token sesi dan sengaja
    tidak pernah dibaca/disimpan.
    """
    raw = _form_field(post_data, "variables")
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


def compact_variables(variables: dict[str, Any] | None) -> dict[str, Any] | None:
    """Buang puluhan flag internal `__relay_internal__*` agar file mentah tetap ringkas."""
    if variables is None:
        return None
    return {key: value for key, value in variables.items() if not key.startswith(RELAY_FLAG_PREFIX)}


def search_sort_matches(variables: Mapping[str, Any] | None, sort: TagSort) -> bool | None:
    """Apakah respons ini dari urutan yang diminta?

    Threads mengirim `variables.recent` = 1 (Terbaru) atau 0 (Teratas). Saat
    membuka URL `filter=recent`, halaman Teratas tetap dimuat dulu (lihat
    docs/specs/0001), jadi respons harus disaring. None = tidak bisa dipastikan.
    """
    if variables is None or variables.get("recent") is None:
        return None
    is_recent = bool(variables["recent"])
    return is_recent if sort == "recent" else not is_recent


def parse_body(text: str) -> dict[str, Any]:
    """Teks respons -> objek JSON. Menangani awalan `for (;;);` dan respons multi-baris."""
    cleaned = text.strip().removeprefix(JSON_PREFIX).strip()
    if not cleaned:
        raise ParseError("Respons kosong.")
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        value = _first_json_line_with_data(cleaned)
    if not isinstance(value, dict):
        raise ParseError("Respons bukan objek JSON.")
    return cast(dict[str, Any], value)


def _first_json_line_with_data(text: str) -> object:
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and "data" in value:
            return value
    raise ParseError("Respons bukan JSON yang valid.")


def search_results(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    data = payload.get("data")
    results = data.get("searchResults") if isinstance(data, Mapping) else None
    if not isinstance(results, Mapping):
        raise ParseError("Tidak ada 'data.searchResults' di respons.")
    return cast(Mapping[str, Any], results)


def _preloaded_result(value: object) -> Mapping[str, Any] | None:
    """Cari objek `result` pertama yang berisi `data.searchResults` (tanpa rekursi dalam)."""
    stack: list[object] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, Mapping):
            mapping = cast(Mapping[str, Any], current)
            result = mapping.get("result")
            if isinstance(result, Mapping) and isinstance(
                _mapping_at(result, "data").get("searchResults"), Mapping
            ):
                return cast(Mapping[str, Any], result)
            stack.extend(reversed(list(mapping.values())))
        elif isinstance(current, list):
            stack.extend(reversed(cast(list[object], current)))
    return None


def preloaded_search_page(script_texts: Sequence[str]) -> dict[str, Any] | None:
    """Halaman 1 pencarian kata kunci dari teks blok `<script type="application/json">`.

    Hanya teks yang memuat penanda preloader yang dibaca. Hasilnya `{data, extensions}`,
    bentuknya sama dengan respons `query`. None = tidak ditemukan atau tidak terbaca.
    """
    for text in script_texts:
        if SEARCH_PRELOADER_NAME not in text:
            continue
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            continue
        result = _preloaded_result(value)
        if result is not None:
            return {"data": result["data"], "extensions": result.get("extensions")}
    return None


def _post_of(edge: object) -> Mapping[str, Any] | None:
    try:
        post = edge["node"]["thread"]["thread_items"][0]["post"]  # type: ignore[index]
    except (KeyError, IndexError, TypeError):
        return None
    return cast(Mapping[str, Any], post) if isinstance(post, Mapping) else None


def search_post_ids(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """ID (`pk`) setiap postingan di satu halaman hasil pencarian, sesuai urutan."""
    edges = search_results(payload).get("edges") or []
    posts = (_post_of(edge) for edge in edges)
    return tuple(str(post["pk"]) for post in posts if post is not None and post.get("pk"))


def search_has_next_page(payload: Mapping[str, Any]) -> bool:
    page_info = search_results(payload).get("page_info")
    return bool(page_info.get("has_next_page")) if isinstance(page_info, Mapping) else False


# --- Postingan lengkap (Fase 5) -----------------------------------------------------


@dataclass(frozen=True)
class Post:
    """Satu postingan Threads dalam bentuk rapi. Pemetaan kolom: docs/specs/0001."""

    post_id: str
    code: str
    url: str
    author_username: str
    author_id: str | None
    text: str
    created_at: str  # ISO 8601 UTC, mis. 2026-12-02T04:30:31Z
    like_count: int | None  # None jika pemilik menyembunyikan jumlah like
    reply_count: int | None
    repost_count: int | None
    quote_count: int | None
    media_type: int  # 1 foto, 2 video, 8 carousel, 19 teks saja
    media_urls: tuple[str, ...]
    is_reply: bool
    parent_post_id: str | None
    quoted_post_id: str | None
    source_target: str  # mis. "tag:foodthreads"
    scraped_at: str  # ISO 8601 waktu lokal saat diambil


@dataclass(frozen=True)
class ParsedPage:
    posts: tuple[Post, ...]
    skipped: int  # edge yang tidak bisa dibaca (dicatat, bukan error)
    has_next_page: bool


def _mapping_at(value: object, *keys: str) -> Mapping[str, Any]:
    current: object = value
    for key in keys:
        current = current.get(key) if isinstance(current, Mapping) else None
    return cast(Mapping[str, Any], current) if isinstance(current, Mapping) else {}


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_str(value: object) -> str | None:
    return str(value) if value not in (None, "") else None


def _first_url(candidates: object) -> str | None:
    if isinstance(candidates, list) and candidates and isinstance(candidates[0], Mapping):
        return _optional_str(candidates[0].get("url"))
    return None


def _media_url(item: Mapping[str, Any]) -> str | None:
    """Video jika ada, selain itu gambar resolusi terbesar (kandidat pertama)."""
    return _first_url(item.get("video_versions")) or _first_url(
        _mapping_at(item, "image_versions2").get("candidates")
    )


def media_urls(post: Mapping[str, Any]) -> tuple[str, ...]:
    """Semua URL media sebuah postingan. URL ini bertanda tangan & kedaluwarsa."""
    carousel = post.get("carousel_media")
    items = carousel if isinstance(carousel, list) and carousel else [post]
    urls = (_media_url(item) for item in items if isinstance(item, Mapping))
    return tuple(url for url in urls if url)


def iso_utc(timestamp: object) -> str:
    if not isinstance(timestamp, int) or isinstance(timestamp, bool):
        raise ParseError(f"taken_at tidak valid: {timestamp!r}")
    moment = datetime.fromtimestamp(timestamp, tz=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_post(post: Mapping[str, Any], source_target: str, scraped_at: str) -> Post:
    """Objek `post` dari respons Threads -> `Post`. ParseError jika kolom wajib hilang."""
    post_id = _optional_str(post.get("pk"))
    code = _optional_str(post.get("code"))
    user = _mapping_at(post, "user")
    username = _optional_str(user.get("username"))
    if not (post_id and code and username):
        raise ParseError("Postingan tanpa pk/code/username.")
    info = _mapping_at(post, "text_post_app_info")
    caption = _mapping_at(post, "caption")
    likes_hidden = bool(post.get("like_and_view_counts_disabled"))
    quoted = _mapping_at(info, "share_info", "quoted_post")
    return Post(
        post_id=post_id,
        code=code,
        url=_optional_str(post.get("permalink"))
        or f"https://www.threads.com/@{username}/post/{code}",
        author_username=username,
        author_id=_optional_str(user.get("pk")),
        text=str(caption.get("text") or ""),
        created_at=iso_utc(post.get("taken_at")),
        like_count=None if likes_hidden else _optional_int(post.get("like_count")),
        reply_count=_optional_int(info.get("direct_reply_count")),
        repost_count=_optional_int(info.get("repost_count")),
        quote_count=_optional_int(info.get("quote_count")),
        media_type=_optional_int(post.get("media_type")) or 0,
        media_urls=media_urls(post),
        is_reply=bool(info.get("is_reply")),
        parent_post_id=_optional_str(info.get("reply_to_post_id")),
        quoted_post_id=_optional_str(quoted.get("pk")),
        source_target=source_target,
        scraped_at=scraped_at,
    )


def parse_search_page(
    payload: Mapping[str, Any], source_target: str, scraped_at: str
) -> ParsedPage:
    """Satu halaman hasil pencarian -> postingan rapi + jumlah yang dilewati."""
    edges = search_results(payload).get("edges") or []
    posts: list[Post] = []
    skipped = 0
    for edge in edges:
        raw = _post_of(edge)
        try:
            if raw is None:
                raise ParseError("Edge tanpa postingan.")
            posts.append(parse_post(raw, source_target, scraped_at))
        except ParseError:
            skipped += 1
    return ParsedPage(
        posts=tuple(posts), skipped=skipped, has_next_page=search_has_next_page(payload)
    )
