"""Keputusan lapisan keamanan Fase 6 (fungsi murni di guard.py, docs/specs/0003)."""

import random
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from scraper.guard import (
    Progress,
    RunHistory,
    RunRecord,
    active_hours_reason,
    describe_duration,
    gate_reason,
    health_danger,
    history_from_runs,
    next_failed_in_row,
    page_older_than,
    pick_cooldown_until,
    plan_targets,
    since_start,
    stop_reason,
)
from scraper.settings import HoursRange, Limits, Safety

WIB = timezone(timedelta(hours=7))
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=WIB)
SAFETY = Safety()  # jam 8–22, 3 run/hari, cooldown 24–48 jam, 3 error berturut-turut
CLEAN = RunHistory(cooldown_until=None, runs_today=0)
LIMITS = Limits(max_posts=30, max_scrolls=20, max_minutes=8, stop_after_empty_scrolls=3)


def test_clean_history_at_noon_is_allowed() -> None:
    assert gate_reason(NOON, CLEAN, SAFETY) is None


def test_active_cooldown_refuses_with_remaining_time() -> None:
    history = RunHistory(cooldown_until=NOON + timedelta(hours=25, minutes=3), runs_today=0)
    reason = gate_reason(NOON, history, SAFETY)
    assert reason is not None
    assert "cooldown" in reason and "2026-12-03 13:03" in reason and "25 jam 3 menit" in reason


def test_cooldown_wins_over_other_reasons() -> None:
    history = RunHistory(cooldown_until=NOON + timedelta(hours=20), runs_today=9)
    reason = gate_reason(NOON.replace(hour=23), history, SAFETY)
    assert reason is not None and "cooldown" in reason


def test_cooldown_in_other_timezone_is_shown_in_local_time() -> None:
    until = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)  # = 13.00 WIB
    reason = gate_reason(NOON, RunHistory(until, 0), SAFETY)
    assert reason is not None and "2026-12-02 13:00" in reason and "1 jam 0 menit" in reason


def test_finished_cooldown_allows_run() -> None:
    assert gate_reason(NOON, RunHistory(NOON, 0), SAFETY) is None
    assert gate_reason(NOON, RunHistory(NOON - timedelta(hours=1), 0), SAFETY) is None


@pytest.mark.parametrize(("hour", "minute"), [(7, 59), (22, 0), (23, 30), (0, 0), (3, 15)])
def test_outside_active_hours_is_refused(hour: int, minute: int) -> None:
    reason = gate_reason(NOON.replace(hour=hour, minute=minute), CLEAN, SAFETY)
    assert reason is not None and "jam operasi 08.00–22.00" in reason


@pytest.mark.parametrize(("hour", "minute"), [(8, 0), (12, 0), (21, 59)])
def test_inside_active_hours_is_allowed(hour: int, minute: int) -> None:
    assert gate_reason(NOON.replace(hour=hour, minute=minute), CLEAN, SAFETY) is None


def test_daily_quota() -> None:
    assert gate_reason(NOON, RunHistory(None, 2), SAFETY) is None
    reason = gate_reason(NOON, RunHistory(None, 3), SAFETY)
    assert reason is not None and "kuota harian habis (3/3" in reason


def test_custom_safety_settings() -> None:
    late = Safety(active_hours=HoursRange(0, 24), max_runs_per_day=1)
    assert gate_reason(NOON.replace(hour=23), CLEAN, late) is None
    assert gate_reason(NOON, RunHistory(None, 1), late) is not None


MANUAL = Safety(active_hours=None, max_runs_per_day=None)  # run manual (2026-12-02)


def test_manual_mode_ignores_hours_and_quota() -> None:
    late_and_busy = RunHistory(cooldown_until=None, runs_today=50)
    assert gate_reason(NOON.replace(hour=2), late_and_busy, MANUAL) is None
    assert active_hours_reason(NOON.replace(hour=23), MANUAL) is None


def test_manual_mode_still_honours_cooldown() -> None:
    history = RunHistory(cooldown_until=NOON + timedelta(hours=30), runs_today=0)
    reason = gate_reason(NOON, history, MANUAL)
    assert reason is not None and "masih cooldown" in reason


def test_hours_and_quota_switch_off_independently() -> None:
    no_hours = Safety(active_hours=None)
    assert gate_reason(NOON.replace(hour=23), CLEAN, no_hours) is None
    assert gate_reason(NOON, RunHistory(None, 3), no_hours) is not None
    no_quota = Safety(max_runs_per_day=None)
    assert gate_reason(NOON, RunHistory(None, 9), no_quota) is None
    assert gate_reason(NOON.replace(hour=23), CLEAN, no_quota) is not None


def record(run_id: int, started: datetime, cooldown: datetime | None = None) -> RunRecord:
    outcome = "danger" if cooldown else "ok"
    return RunRecord(run_id, "tag:foodthreads", started, outcome, cooldown)


def test_history_counts_runs_on_the_local_day_only() -> None:
    runs = (
        record(4, NOON - timedelta(hours=1)),
        record(3, NOON.replace(hour=0, minute=5)),
        # 23.30 WIB kemarin, tersimpan dalam UTC: tetap kemarin
        record(2, datetime(2026, 12, 1, 16, 30, tzinfo=UTC)),
        # 00.30 WIB hari ini, tersimpan dalam UTC (masih tanggal 1 di UTC): hari ini
        record(1, datetime(2026, 12, 1, 17, 30, tzinfo=UTC)),
    )
    assert history_from_runs(runs, NOON) == RunHistory(cooldown_until=None, runs_today=3)


def test_history_keeps_the_latest_cooldown() -> None:
    early = NOON + timedelta(hours=2)
    late = NOON + timedelta(hours=30)
    runs = (
        record(3, NOON - timedelta(days=1), late),
        record(2, NOON - timedelta(days=2), early),
        record(1, NOON - timedelta(days=3)),
    )
    assert history_from_runs(runs, NOON).cooldown_until == late


def test_empty_history() -> None:
    assert history_from_runs((), NOON) == CLEAN


def test_cooldown_is_random_between_24_and_48_hours() -> None:
    rng = random.Random(1)
    for _ in range(200):
        hours = (pick_cooldown_until(NOON, rng, SAFETY) - NOON).total_seconds() / 3600
        assert 24 <= hours <= 48


def test_cooldown_uses_settings() -> None:
    fixed = Safety(cooldown_hours=HoursRange(36, 36))
    assert pick_cooldown_until(NOON, random.Random(), fixed) == NOON + timedelta(hours=36)


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(hours=25, minutes=3), "25 jam 3 menit"),
        (timedelta(minutes=59, seconds=1), "1 jam 0 menit"),  # dibulatkan ke atas
        (timedelta(seconds=30), "1 menit"),
        (timedelta(0), "0 menit"),
        (timedelta(seconds=-5), "0 menit"),
    ],
)
def test_describe_duration(delta: timedelta, expected: str) -> None:
    assert describe_duration(delta) == expected


def test_failed_in_row_counter() -> None:
    assert next_failed_in_row(0, None) == 1  # tidak terbaca
    assert next_failed_in_row(1, 0) == 2  # terbaca tapi tanpa postingan
    assert next_failed_in_row(2, 20) == 0  # halaman normal mengembalikan ke 0


def progress(responses: int, failed_in_row: int = 0, scrolls: int = 5) -> Progress:
    return Progress(
        posts=0,
        scrolls=scrolls,
        minutes=1.0,
        empty_scrolls=0,
        has_next_page=True,
        responses=responses,
        failed_in_row=failed_in_row,
    )


def test_repeated_failures_are_dangerous() -> None:
    reason = health_danger(progress(responses=3, failed_in_row=3), 3, stopping=False)
    assert reason is not None and "3 respons berturut-turut" in reason


def test_fewer_failures_are_not_dangerous_yet() -> None:
    assert health_danger(progress(responses=2, failed_in_row=2), 3, stopping=True) is None


def test_no_data_at_all_is_dangerous_only_when_stopping() -> None:
    assert health_danger(progress(responses=0, scrolls=3), 3, stopping=False) is None
    reason = health_danger(progress(responses=0, scrolls=3), 3, stopping=True)
    assert reason is not None and "data tidak muncul sama sekali setelah 3 scroll" in reason


def test_healthy_run_has_no_danger() -> None:
    assert health_danger(progress(responses=2), 3, stopping=True) is None


# --- Fase 7: banyak target & since -------------------------------------------------------


def test_active_hours_reason() -> None:
    assert active_hours_reason(NOON, SAFETY) is None
    reason = active_hours_reason(NOON.replace(hour=22, minute=5), SAFETY)
    assert reason is not None and "22.05" in reason


def test_plan_targets_shuffles_and_caps() -> None:
    items = tuple(range(8))
    chosen, skipped = plan_targets(items, 5, random.Random(3))
    assert len(chosen) == 5 and len(skipped) == 3
    assert sorted(chosen + skipped) == list(items)
    orders = {plan_targets(items, 8, random.Random(seed))[0] for seed in range(20)}
    assert len(orders) > 1  # urutan memang acak


def test_plan_targets_fewer_than_max() -> None:
    chosen, skipped = plan_targets(("a",), 5, random.Random())
    assert (chosen, skipped) == (("a",), ())


def test_since_start_is_local_midnight() -> None:
    assert since_start(date(2026, 11, 1), WIB) == datetime(2026, 11, 1, 0, 0, tzinfo=WIB)


def test_page_older_than() -> None:
    since = since_start(date(2026, 11, 1), WIB)  # = 2026-10-31T17:00Z
    assert page_older_than(("2026-10-30T10:00:00Z", "2026-10-31T16:59:59Z"), since)
    assert not page_older_than(("2026-10-30T10:00:00Z", "2026-10-31T17:00:00Z"), since)
    assert not page_older_than((), since)  # halaman kosong bukan tanda "sudah lewat"


def test_past_since_stops_the_run() -> None:
    progress = Progress(10, 5, 2.0, 0, True, past_since=True)
    reason = stop_reason(progress, LIMITS)
    assert reason is not None and "since" in reason
