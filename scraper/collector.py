"""Membuka halaman target dan menangkap respons GraphQL yang relevan.

Browser bekerja normal; kita hanya "ikut membaca" respons yang sudah diterimanya.
Respons dikenali lewat `fb_api_req_friendly_name` (lihat docs/specs/0001).
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse

from playwright.sync_api import BrowserContext, Page, Response

from scraper.parser import TagSort, compact_variables, friendly_name, request_variables

THREADS_ORIGIN = "https://www.threads.com"
GRAPHQL_PATHS = ("/graphql/query", "/api/graphql")


def tag_url(tag: str, sort: TagSort = "recent") -> str:
    """URL halaman tag; `recent` langsung membuka tab Terbaru. Fungsi murni."""
    url = f"{THREADS_ORIGIN}/search?q={quote(tag)}&serp_type=tags"
    return f"{url}&filter=recent" if sort == "recent" else url


def is_graphql_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.hostname is not None
        and (parsed.hostname == "threads.com" or parsed.hostname.endswith(".threads.com"))
        and parsed.path.rstrip("/") in GRAPHQL_PATHS
    )


@dataclass(frozen=True)
class CapturedResponse:
    friendly_name: str
    status: int
    url_path: str
    variables: dict[str, Any] | None  # HANYA field `variables`, tanpa token sesi
    text: str


def response_friendly_name(response: Response) -> str | None:
    """Friendly name dari form permintaan, atau dari header `x-fb-friendly-name`."""
    request = response.request
    return friendly_name(request.post_data) or request.headers.get("x-fb-friendly-name")


@dataclass(frozen=True)
class Listener:
    matched: list[Response]  # respons dengan friendly name yang dicari
    statuses: list[int]  # status HTTP semua respons GraphQL (untuk guard)
    seen_names: list[str]  # friendly name semua respons GraphQL (untuk diagnosa)


def listen_for(target: Page | BrowserContext, names: frozenset[str]) -> Listener:
    """Mulai mencatat respons GraphQL dengan friendly name tertentu.

    Dipasang di level BrowserContext agar respons dari semua tab/worker ikut tercatat.
    Isi respons dibaca nanti lewat `drain`, bukan di dalam event handler.
    """
    listener = Listener(matched=[], statuses=[], seen_names=[])

    def on_response(response: Response) -> None:
        if not is_graphql_url(response.url):
            return
        name = response_friendly_name(response)
        listener.statuses.append(response.status)
        listener.seen_names.append(name or "(tanpa nama)")
        if name in names:
            listener.matched.append(response)

    target.on("response", on_response)
    return listener


def drain(matched: list[Response]) -> tuple[CapturedResponse, ...]:
    """Ambil (dan kosongkan) semua respons yang tertangkap sejak drain terakhir."""
    responses = tuple(matched)
    matched.clear()
    return tuple(
        CapturedResponse(
            friendly_name=response_friendly_name(response) or "",
            status=response.status,
            url_path=urlparse(response.url).path,
            variables=compact_variables(request_variables(response.request.post_data)),
            text=response.text(),
        )
        for response in responses
    )
