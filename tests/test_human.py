import random

from scraper.human import (
    READING_PAUSE,
    SCROLL_STEP_PIXELS,
    SCROLL_STEPS,
    is_near_bottom,
    pick_seconds,
    plan_reading_pause,
    plan_scroll,
)
from scraper.settings import SecondsRange


def test_pick_seconds_stays_in_window() -> None:
    rng = random.Random(1)
    window = SecondsRange(3, 8)
    values = [pick_seconds(rng, window) for _ in range(500)]
    assert all(3 <= value <= 8 for value in values)
    assert max(values) - min(values) > 3  # benar-benar acak, bukan angka tetap


def test_scroll_plan_is_varied_and_bounded() -> None:
    rng = random.Random(2)
    plans = [plan_scroll(rng) for _ in range(300)]
    assert all(SCROLL_STEPS[0] <= len(plan) <= SCROLL_STEPS[1] for plan in plans)
    assert all(SCROLL_STEP_PIXELS[0] <= px <= SCROLL_STEP_PIXELS[1] for p in plans for px in p)
    assert len(set(plans)) > 250


def test_reading_pause_is_occasional() -> None:
    rng = random.Random(3)
    pauses = [plan_reading_pause(rng) for _ in range(2000)]
    taken = [value for value in pauses if value is not None]
    assert 0.08 < len(taken) / len(pauses) < 0.22
    assert all(READING_PAUSE.low <= value <= READING_PAUSE.high for value in taken)


def test_near_bottom() -> None:
    assert is_near_bottom(scroll_y=13000, viewport=1000, page_height=15500, margin=2000)
    assert not is_near_bottom(scroll_y=3000, viewport=1000, page_height=15500, margin=2000)
