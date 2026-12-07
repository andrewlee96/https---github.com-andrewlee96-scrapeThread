"""Menjalankan target dari awal sampai berhenti (modul "pinggir").

Satu run: buka browser SEKALI -> cek login -> untuk tiap target: [jeda acak antar
target + cek jam operasi (mulai target kedua)] -> buka halaman target -> (kata kunci:
baca halaman 1 dari blok preloader HTML, spec 0005) -> ulangi: [baca respons
tertangkap -> simpan mentah + ke database -> cek bahaya & kondisi berhenti -> scroll].
Keputusan ada di guard.py; modul ini hanya menjalankannya.
"""

import logging
import random
import sqlite3
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Page

from scraper.browser import open_profile_browser
from scraper.collector import Listener, drain, listen_for, read_preloader_scripts
from scraper.errors import GuardTripped, NotLoggedInError, ParseError
from scraper.guard import (
    Progress,
    active_hours_reason,
    health_danger,
    next_empty_scrolls,
    next_failed_in_row,
    page_fully_known,
    page_older_than,
    since_start,
    status_danger,
    stop_reason,
    url_danger,
)
from scraper.human import is_near_bottom, pause, pick_seconds, scroll_like_human
from scraper.login import read_session
from scraper.parser import (
    SEARCH_PRELOADER_NAME,
    SEARCH_QUERY_NAMES,
    parse_body,
    parse_search_page,
    preloaded_search_page,
    search_sort_matches,
)
from scraper.paths import LOGS_DIR
from scraper.settings import BrowserName, Settings
from scraper.storage import (
    RawPageMeta,
    connect,
    graphql_meta,
    known_post_ids,
    new_run_dir,
    save_raw_page,
    upsert_posts,
)
from scraper.targets import Job, SearchTarget

NEAR_BOTTOM_PX = 2000
log = logging.getLogger("scraper.run")


@dataclass(frozen=True)
class RunSummary:
    target: str
    run_dir: Path
    pages_saved: int
    unique_posts: int  # postingan unik yang terlihat di run ini
    new_in_db: int  # yang baru pertama kali masuk database
    updated_in_db: int  # yang sudah ada; angka like/balasan diperbarui
    scrolls: int
    minutes: float
    stop_reason: str
    post_ids: tuple[str, ...] = ()  # postingan yang terlihat di run ini, urut saat ditemukan


@dataclass(frozen=True)
class PageResult:
    post_ids: tuple[str, ...]
    inserted: int
    updated: int
    fully_known: bool  # semua postingan di halaman ini sudah ada di database sebelumnya
    has_next_page: bool
    created_ats: tuple[str, ...]  # ISO 8601 UTC, untuk aturan `since`


@dataclass(frozen=True)
class MultiRunResult:
    summaries: tuple[RunSummary, ...]  # satu per target yang sudah diproses
    not_run: tuple[str, ...]  # target yang tidak sempat diproses (mis. jam operasi habis)
    stopped_early: str | None  # alasan berhenti sebelum semua target selesai


def _stop_for_danger(page: Page, reason: str) -> GuardTripped:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    shot = LOGS_DIR / f"danger_{datetime.now().strftime('%Y-%m-%dT%H%M%S')}.png"
    page.screenshot(path=str(shot))
    log.error("BAHAYA: %s. Run dihentikan. Screenshot: %s", reason, shot)
    return GuardTripped(f"{reason}. Run dihentikan dan TIDAK diulang. Screenshot: {shot}")


def _check_danger(page: Page, statuses: list[int]) -> None:
    seen_statuses = tuple(statuses)
    statuses.clear()
    reason = url_danger(page.url)
    for status in seen_statuses:
        reason = reason or status_danger(status)
    if reason:
        raise _stop_for_danger(page, reason)


def _store_page(
    connection: sqlite3.Connection,
    run_dir: Path,
    index: int,
    meta: RawPageMeta,
    payload: dict[str, Any],
) -> PageResult:
    """Parse satu halaman, simpan mentah + ke database. ParseError diteruskan ke pemanggil."""
    scraped_at = datetime.now()
    parsed = parse_search_page(payload, meta.target, scraped_at.isoformat(timespec="seconds"))
    save_raw_page(run_dir, index, meta, payload, scraped_at)
    post_ids = tuple(post.post_id for post in parsed.posts)
    known_before = known_post_ids(connection, post_ids)
    result = upsert_posts(connection, parsed.posts)
    if parsed.skipped:
        log.warning("Halaman %d: %d postingan tidak bisa dibaca, dilewati", index, parsed.skipped)
    return PageResult(
        post_ids=post_ids,
        inserted=result.inserted,
        updated=result.updated,
        fully_known=page_fully_known(post_ids, known_before),
        has_next_page=parsed.has_next_page,
        created_ats=tuple(post.created_at for post in parsed.posts),
    )


def _store_preloaded_page(
    page: Page, connection: sqlite3.Connection, run_dir: Path, target: str
) -> PageResult | None:
    """Halaman 1 pencarian kata kunci dari blok preloader HTML (spec 0005).

    Tidak ditemukan atau tidak terbaca -> None + peringatan; BUKAN tanda bahaya (AC-4).
    """
    payload = preloaded_search_page(read_preloader_scripts(page))
    if payload is None:
        log.warning(
            "Halaman 1 (blok %s) tidak ditemukan di HTML; lanjut dengan respons query saja",
            SEARCH_PRELOADER_NAME,
        )
        return None
    meta = RawPageMeta(
        friendly_name=SEARCH_PRELOADER_NAME,
        status=None,
        url_path=urlparse(page.url).path,
        variables=None,
        target=target,
        source="html",
    )
    try:
        return _store_page(connection, run_dir, 1, meta, payload)
    except ParseError as error:
        log.warning("Halaman 1 dari HTML tidak bisa dibaca (%s); lanjut tanpa halaman itu", error)
        return None


def run_targets(
    settings: Settings,
    browser: BrowserName,
    jobs: tuple[Job, ...],
    incremental: bool = True,
    rng: random.Random | None = None,
) -> MultiRunResult:
    """Jalankan semua `jobs` berurutan dalam SATU sesi browser.

    Tanda bahaya di target mana pun -> GuardTripped, target sisanya tidak dijalankan.
    """
    rng = rng or random.Random()
    summaries: list[RunSummary] = []
    with closing(connect()) as connection, open_profile_browser(browser) as context:
        if not read_session(context).logged_in:
            raise NotLoggedInError(
                "Profil scraper belum login. Jalankan `uv run python -m scraper login`."
            )
        page = context.pages[0] if context.pages else context.new_page()
        listener = listen_for(context, SEARCH_QUERY_NAMES)
        for index, job in enumerate(jobs):
            if index:
                wait = pick_seconds(rng, settings.delays.between_targets)
                log.info("Jeda %.0f detik sebelum target berikutnya (%s)", wait, job.target.name)
                pause(page, wait)
                if outside := active_hours_reason(datetime.now().astimezone(), settings.safety):
                    log.warning("Berhenti sebelum %s: %s", job.target.name, outside)
                    not_run = tuple(rest.target.name for rest in jobs[index:])
                    return MultiRunResult(tuple(summaries), not_run, outside)
            summaries.append(
                _scrape_target(page, connection, listener, settings, job, incremental, rng)
            )
    return MultiRunResult(tuple(summaries), (), None)


def _scrape_target(
    page: Page,
    connection: sqlite3.Connection,
    listener: Listener,
    settings: Settings,
    job: Job,
    incremental: bool,
    rng: random.Random,
) -> RunSummary:
    target, limits = job.target, job.limits
    run_dir = new_run_dir(target.folder_slug, datetime.now())
    since = since_start(target.since, datetime.now().astimezone().tzinfo) if target.since else None
    log.info(
        "Mulai %s (sort=%s, incremental=%s, since=%s), batas: %s. Simpan ke %s",
        target.name,
        target.sort,
        incremental,
        target.since,
        limits,
        run_dir,
    )
    matched, statuses = listener.matched, listener.statuses
    _check_danger(page, statuses)  # respons yang datang selama jeda antar target
    matched.clear()  # sisa respons target sebelumnya bukan milik target ini

    seen: dict[str, None] = {}  # dict, bukan set: urutan ditemukan tetap terjaga
    pages_saved = scrolls = empty_scrolls = inserted = updated = 0
    responses = failed_in_row = 0
    has_next = True
    near_bottom = caught_up = past_since = False
    skipped_other_sort = 0
    started = time.monotonic()

    page.goto(target.url, wait_until="domcontentloaded")
    pause(page, pick_seconds(rng, settings.delays.action))
    _check_danger(page, statuses)
    log.info("Halaman dibuka: %s", page.url)
    kind = "search" if isinstance(target, SearchTarget) else "tag"
    page.screenshot(path=str(run_dir / f"{kind}_page.png"))

    if isinstance(target, SearchTarget) and (
        first := _store_preloaded_page(page, connection, run_dir, target.name)
    ):
        # Dihitung sebagai data pencarian (guard), tapi tidak memicu incremental (AC-9):
        # 4 postingan terlalu sedikit untuk urutan Terbaru yang tidak mutlak.
        responses += 1
        failed_in_row = next_failed_in_row(failed_in_row, len(first.post_ids))
        pages_saved = 1
        has_next = first.has_next_page
        inserted, updated = first.inserted, first.updated
        past_since = since is not None and page_older_than(first.created_ats, since)
        seen.update(dict.fromkeys(first.post_ids))
        log.info(
            "Halaman 1 (HTML): %d postingan (%d baru di database, %d diperbarui)",
            len(first.post_ids),
            first.inserted,
            first.updated,
        )

    while True:
        _check_danger(page, statuses)
        new_posts = 0
        for captured in drain(matched):
            if danger := status_danger(captured.status):
                raise _stop_for_danger(page, danger)
            responses += 1
            sort_ok = search_sort_matches(captured.variables, target.sort)
            if sort_ok is False:
                skipped_other_sort += 1
                log.info("Dilewati: respons urutan lain (bukan %s)", target.sort)
                continue
            if sort_ok is None:
                log.warning("Urutan respons tidak diketahui; tetap disimpan")
            try:
                payload = parse_body(captured.text)
                meta = graphql_meta(captured, target.name)
                result = _store_page(connection, run_dir, pages_saved + 1, meta, payload)
            except ParseError as error:
                bad = run_dir / f"unparsed_{responses:03d}.txt"
                bad.write_text(captured.text, encoding="utf-8")
                log.warning("Respons tidak bisa dibaca (%s), disimpan di %s", error, bad)
                failed_in_row = next_failed_in_row(failed_in_row, None)
                continue
            failed_in_row = next_failed_in_row(failed_in_row, len(result.post_ids))
            pages_saved += 1
            has_next = result.has_next_page
            inserted += result.inserted
            updated += result.updated
            caught_up = caught_up or (incremental and result.fully_known)
            past_since = past_since or (
                since is not None and page_older_than(result.created_ats, since)
            )
            fresh = [post_id for post_id in result.post_ids if post_id not in seen]
            seen.update(dict.fromkeys(fresh))
            new_posts += len(fresh)
            log.info(
                "Halaman %d: %d postingan (%d baru di database, %d diperbarui), total run %d",
                pages_saved,
                len(result.post_ids),
                result.inserted,
                result.updated,
                len(seen),
            )

        if scrolls > 0:
            empty_scrolls = next_empty_scrolls(empty_scrolls, new_posts, near_bottom)
        progress = Progress(
            posts=len(seen),
            scrolls=scrolls,
            minutes=(time.monotonic() - started) / 60,
            empty_scrolls=empty_scrolls,
            has_next_page=has_next,
            caught_up=caught_up,
            responses=responses,
            failed_in_row=failed_in_row,
            past_since=past_since,
        )
        reason = stop_reason(progress, limits)
        max_failures = settings.safety.max_consecutive_errors
        if danger := health_danger(progress, max_failures, stopping=reason is not None):
            raise _stop_for_danger(page, danger)
        if reason:
            log.info("Berhenti: %s", reason)
            break
        scroll_like_human(page, rng, settings.delays.scroll)
        scrolls += 1
        y, viewport, height = page.evaluate(
            "[scrollY, innerHeight, document.documentElement.scrollHeight]"
        )
        near_bottom = is_near_bottom(y, viewport, height, NEAR_BOTTOM_PX)
        log.info(
            "Scroll ke-%d: %d/%d px%s",
            scrolls,
            y + viewport,
            height,
            " (dekat dasar)" if near_bottom else "",
        )

    log.info("Respons urutan lain yang dilewati: %d", skipped_other_sort)
    log.info("GraphQL yang terlihat sejauh ini: %s", dict(Counter(listener.seen_names)))
    return RunSummary(
        target=target.name,
        run_dir=run_dir,
        pages_saved=pages_saved,
        unique_posts=len(seen),
        new_in_db=inserted,
        updated_in_db=updated,
        scrolls=scrolls,
        minutes=round((time.monotonic() - started) / 60, 1),
        stop_reason=reason,
        post_ids=tuple(seen),
    )
