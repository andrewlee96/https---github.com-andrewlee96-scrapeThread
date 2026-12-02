"""Perilaku manusiawi: jeda acak dan scroll bertahap.

Fungsi `plan_*`/`pick_*` murni (menerima `random.Random`, mudah dites).
Fungsi `pause`/`scroll_like_human` menyentuh halaman. Jeda memakai
`page.wait_for_timeout`, bukan `time.sleep`, supaya respons jaringan tetap
tertangkap selama menunggu.
"""

import random

from playwright.sync_api import Page

from scraper.settings import SecondsRange

SCROLL_STEPS = (2, 4)  # berapa kali "putaran roda mouse" per scroll
SCROLL_STEP_PIXELS = (250, 600)
STEP_GAP_SECONDS = SecondsRange(0.15, 0.6)
READING_PAUSE_CHANCE = 0.15  # kadang berhenti lebih lama, seperti sedang membaca
READING_PAUSE = SecondsRange(8, 15)


def pick_seconds(rng: random.Random, window: SecondsRange) -> float:
    return rng.uniform(window.low, window.high)


def plan_scroll(rng: random.Random) -> tuple[int, ...]:
    """Jarak (pixel) tiap putaran roda mouse untuk satu kali scroll."""
    steps = rng.randint(*SCROLL_STEPS)
    return tuple(rng.randint(*SCROLL_STEP_PIXELS) for _ in range(steps))


def plan_reading_pause(rng: random.Random) -> float | None:
    """Kadang-kadang (≈15%) jeda baca tambahan 8–15 detik."""
    if rng.random() < READING_PAUSE_CHANCE:
        return pick_seconds(rng, READING_PAUSE)
    return None


def is_near_bottom(scroll_y: float, viewport: float, page_height: float, margin: float) -> bool:
    """Sudah (hampir) sampai dasar halaman? Fungsi murni."""
    return scroll_y + viewport >= page_height - margin


def pause(page: Page, seconds: float) -> None:
    page.wait_for_timeout(seconds * 1000)


def _move_mouse_to_content(page: Page, rng: random.Random) -> None:
    size = page.evaluate("() => [window.innerWidth, window.innerHeight]")
    width, height = int(size[0]), int(size[1])
    page.mouse.move(width * rng.uniform(0.35, 0.65), height * rng.uniform(0.4, 0.7))


def scroll_like_human(page: Page, rng: random.Random, after: SecondsRange) -> None:
    """Scroll beberapa putaran kecil dengan jeda pendek, lalu jeda acak `after`."""
    _move_mouse_to_content(page, rng)
    for pixels in plan_scroll(rng):
        page.mouse.wheel(0, pixels)
        pause(page, pick_seconds(rng, STEP_GAP_SECONDS))
    pause(page, pick_seconds(rng, after))
    extra = plan_reading_pause(rng)
    if extra is not None:
        pause(page, extra)
