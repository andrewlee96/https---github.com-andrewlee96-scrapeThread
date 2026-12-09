"""Perintah `status` (Fase 9, docs/specs/0006): fungsi murni di status.py + jalur CLI."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

import scraper.main as main_module
from scraper.errors import ConfigError
from scraper.guard import RunOutcome, RunRecord
from scraper.main import build_parser, main, run_status, runs_option
from scraper.settings import HoursRange, Safety, Settings
from scraper.status import (
    DEFAULT_SHOWN_RUNS,
    MAX_SHOWN_RUNS,
    TargetStats,
    describe_gate,
    describe_run_record,
    describe_runs,
    describe_targets,
    local_time,
    status_report,
    status_warnings,
)
from scraper.storage import connect, finish_run, recent_runs, start_run, target_stats

WIB = timezone(timedelta(hours=7))
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=WIB)
MANUAL = Safety(active_hours=None, max_runs_per_day=None)


def run(
    run_id: int,
    outcome: RunOutcome = "ok",
    started: datetime = NOW - timedelta(days=1),
    minutes: float | None = 2,
    unique_posts: int | None = 20,
    new_posts: int | None = 5,
    message: str | None = "tag:foodthreads: batas postingan tercapai (20/20)",
    cooldown_until: datetime | None = None,
) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        target="tag:foodthreads",
        started_at=started,
        outcome=outcome,
        cooldown_until=cooldown_until,
        finished_at=None if minutes is None else started + timedelta(minutes=minutes),
        message=message,
        unique_posts=unique_posts,
        new_posts=new_posts,
    )


STATS = (
    TargetStats("search:salt bread", 41, "2026-12-07T15:38:17Z", "2026-12-08T00:32:11"),
    TargetStats("tag:foodthreads", 191, "2026-12-02T08:10:32Z", "2026-12-02T15:21:23"),
)


# --- Fungsi murni ---------------------------------------------------------------------


def test_local_time_converts_utc_and_keeps_naive_local_time() -> None:
    assert local_time("2026-12-07T15:38:17Z", WIB) == "2026-12-07 22:38"
    assert local_time("2026-12-07T20:00:00Z", WIB) == "2026-12-08 03:00"  # ganti hari
    assert local_time("2026-12-08T00:32:11", WIB) == "2026-12-08 00:32"  # tanpa zona: apa adanya


def test_gate_in_manual_mode_with_no_history() -> None:
    text = describe_gate(NOW, (), MANUAL)
    assert "Boleh run sekarang? ✅ Ya" in text
    assert "Cooldown:     tidak pernah ada" in text
    assert "Jam operasi:  mati (run manual)" in text
    assert "Kuota harian: mati (run manual); 0 run hari ini" in text


def test_gate_shows_active_cooldown_and_refuses() -> None:
    until = NOW + timedelta(hours=25, minutes=3)
    text = describe_gate(NOW, (run(1, "danger", cooldown_until=until),), MANUAL)
    assert "⛔ Tidak: masih cooldown" in text
    assert "AKTIF sampai 2026-12-10 16:03 (sisa 25 jam 3 menit)" in text


def test_gate_shows_finished_cooldown_in_local_time() -> None:
    until = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)  # = 08.00 WIB
    text = describe_gate(NOW, (run(1, "danger", cooldown_until=until),), MANUAL)
    assert "✅ Ya" in text
    assert "tidak aktif (terakhir selesai 2026-12-08 08:00)" in text


def test_gate_with_hours_and_quota_switched_on() -> None:
    safety = Safety(active_hours=HoursRange(8, 22), max_runs_per_day=3)
    today = (run(2, started=NOW - timedelta(hours=1)), run(1))
    text = describe_gate(NOW, today, safety)
    assert "Jam operasi:  08.00–22.00" in text
    assert "Kuota harian: 1/3 run hari ini" in text
    late = describe_gate(NOW.replace(hour=23), today, safety)
    assert "⛔ Tidak: di luar jam operasi" in late


def test_run_record_lines() -> None:
    text = describe_run_record(run(8), WIB)
    lines = text.splitlines()
    assert lines[0].startswith("  #8   2026-12-08 15:00  ✅ ok")
    assert lines[0].endswith("tag:foodthreads")
    assert lines[1].strip() == "20 postingan unik, 5 baru · 2 menit"
    assert lines[2].strip() == "tag:foodthreads: batas postingan tercapai (20/20)"


def test_unfinished_run_has_only_its_header() -> None:
    record = run(9, "running", minutes=None, unique_posts=None, new_posts=None, message=None)
    text = describe_run_record(record, WIB)
    assert text.splitlines() == [text]
    assert "⏳ belum selesai" in text


def test_error_run_without_post_counts_shows_duration_and_message() -> None:
    record = run(3, "error", unique_posts=None, new_posts=None, message="NotLoggedInError: x")
    lines = describe_run_record(record, WIB).splitlines()
    assert "❌ error" in lines[0]
    assert lines[1].strip() == "2 menit"
    assert lines[2].strip() == "NotLoggedInError: x"


def test_run_with_posts_but_no_new_count() -> None:
    record = run(4, unique_posts=10, new_posts=None, minutes=None, message=None)
    assert describe_run_record(record, WIB).splitlines()[1].strip() == "10 postingan unik, 0 baru"


def test_runs_list_shows_only_the_requested_number() -> None:
    runs = tuple(run(i, started=NOW - timedelta(days=i)) for i in range(8, 0, -1))
    text = describe_runs(runs, 3, WIB)
    assert text.startswith("Run terakhir (3 dari 8 tercatat, terbaru dulu):")
    assert "#8 " in text and "#6 " in text and "#5 " not in text


def test_no_runs_yet() -> None:
    assert describe_runs((), 5, WIB) == "Run terakhir: belum ada run yang tercatat."


def test_targets_table_is_aligned_and_totalled() -> None:
    lines = describe_targets(STATS, WIB).splitlines()
    assert lines[0] == "Database: 232 postingan dari 2 target"
    assert lines[1] == (
        "  search:salt bread   41  postingan terbaru 2026-12-07 22:38 · "
        "diambil terakhir 2026-12-08 00:32"
    )
    assert lines[2].startswith("  tag:foodthreads    191  postingan terbaru 2026-12-02 15:10")


def test_empty_database() -> None:
    assert describe_targets((), WIB) == "Database: 0 postingan (belum ada data)."


def test_no_warnings_for_healthy_history() -> None:
    assert status_warnings((run(2), run(1))) == ()
    assert status_warnings(()) == ()


def test_latest_danger_is_warned_with_login_hint() -> None:
    (warning,) = status_warnings((run(2, "danger", message="HTTP 429"), run(1)))
    assert warning.startswith("Run #2 berhenti karena tanda bahaya: HTTP 429.")
    assert "scraper login" in warning


def test_latest_error_is_warned_with_session_check_hint() -> None:
    (warning,) = status_warnings((run(2, "error", message="NotLoggedInError: x"), run(1)))
    assert warning.startswith("Run #2 gagal: NotLoggedInError: x.")
    assert "check --session" in warning


def test_only_the_latest_finished_run_decides_danger_or_error() -> None:
    # Bahaya lama yang sudah disusul run ok tidak diungkit lagi (cooldown-nya tetap tampil di atas).
    assert status_warnings((run(3), run(2, "danger"), run(1, "error"))) == ()
    # Run terbaru yang masih berjalan dilewati: run selesai terakhir yang menentukan.
    warnings = status_warnings((run(3, "running", minutes=None), run(2, "error", message="x")))
    assert warnings == (
        "Run #2 gagal: x. Cek log di logs/ dan jalankan "
        "`uv run python -m scraper check --session`.",
    )


def test_ok_run_without_posts_hints_threads_changed() -> None:
    (warning,) = status_warnings((run(2, unique_posts=0, new_posts=0), run(1)))
    assert warning.startswith("Run #2 selesai tanpa satu pun postingan")
    assert "Fase 9" in warning


def test_interrupted_run_is_not_a_warning() -> None:
    assert status_warnings((run(2, "interrupted", unique_posts=None),)) == ()


def test_running_row_that_is_not_the_latest_never_finished() -> None:
    runs = (run(3), run(2, "running", minutes=None, unique_posts=None, message=None), run(1))
    (warning,) = status_warnings(runs)
    assert warning.startswith("Run #2 tercatat mulai tetapi tidak pernah selesai")
    # Run terbaru yang masih `running` mungkin memang sedang berjalan: bukan peringatan.
    assert status_warnings((run(4, "running", minutes=None),)) == ()


def test_full_report_sections() -> None:
    report = status_report(NOW, (run(2), run(1)), STATS, MANUAL)
    sections = report.split("\n\n")
    assert sections[0] == "Status scraper — 2026-12-09 15:00"
    assert sections[1].startswith("Boleh run sekarang? ✅ Ya")
    assert sections[2].startswith("Run terakhir (2 dari 2")
    assert sections[3].startswith("Database: 232 postingan")
    assert sections[4] == "Tidak ada peringatan."


def test_report_lists_warnings_only_for_shown_runs() -> None:
    runs = (run(3), run(2), run(1, unique_posts=0))
    assert status_report(NOW, runs, STATS, MANUAL, shown=2).endswith("Tidak ada peringatan.")
    report = status_report(NOW, runs, STATS, MANUAL, shown=3)
    assert "⚠️  Perlu diperhatikan:\n  - Run #1 selesai tanpa satu pun postingan" in report


# --- Storage --------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(tmp_path / "threads.db")) as connection:
        yield connection


def test_recent_runs_carry_message_counts_and_finish_time(db: sqlite3.Connection) -> None:
    started = NOW - timedelta(hours=2)
    run_id = start_run(db, "tag:foodthreads", started)
    finish_run(db, run_id, started + timedelta(minutes=3), "ok", "selesai", 20, 7)
    start_run(db, "tag:foodthreads", NOW)  # belum selesai
    latest, first = recent_runs(db)
    assert (latest.finished_at, latest.message, latest.unique_posts) == (None, None, None)
    assert first.finished_at == started + timedelta(minutes=3)
    assert (first.message, first.unique_posts, first.new_posts) == ("selesai", 20, 7)


def test_target_stats_groups_posts_by_target(db: sqlite3.Connection) -> None:
    assert target_stats(db) == ()
    rows = [
        ("1", "tag:foodthreads", "2026-12-01T10:00:00Z", "2026-12-02T09:00:00"),
        ("2", "tag:foodthreads", "2026-12-02T10:00:00Z", "2026-12-02T08:00:00"),
        ("3", "search:salt bread", "2026-12-07T15:38:17Z", "2026-12-08T00:32:11"),
    ]
    with db:
        db.executemany(
            """
            INSERT INTO posts (post_id, code, url, author_username, text, created_at,
                media_type, media_urls, is_reply, source_target, first_scraped_at,
                last_scraped_at)
            VALUES (?, 'c', 'u', 'a', 't', ?, 19, '[]', 0, ?, ?, ?)
            """,
            [(pid, created, target, scraped, scraped) for pid, target, created, scraped in rows],
        )
    assert target_stats(db) == (
        TargetStats("search:salt bread", 1, "2026-12-07T15:38:17Z", "2026-12-08T00:32:11"),
        TargetStats("tag:foodthreads", 2, "2026-12-02T10:00:00Z", "2026-12-02T09:00:00"),
    )


# --- CLI ------------------------------------------------------------------------------


def test_status_command_parses_runs_option() -> None:
    assert build_parser().parse_args(["status"]).runs == DEFAULT_SHOWN_RUNS
    assert build_parser().parse_args(["status", "--runs", "12"]).runs == 12


@pytest.mark.parametrize("shown", [0, -1, MAX_SHOWN_RUNS + 1])
def test_runs_option_out_of_range(shown: int) -> None:
    with pytest.raises(ConfigError, match="--runs harus antara 1 dan 50"):
        runs_option(shown)


def test_runs_option_accepts_bounds() -> None:
    assert runs_option(1) == 1
    assert runs_option(MAX_SHOWN_RUNS) == MAX_SHOWN_RUNS


@pytest.fixture
def manual_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(browser="brave", safety=MANUAL)
    monkeypatch.setattr(main_module, "load_settings", lambda: settings)
    monkeypatch.setattr(main_module, "now_local", lambda: NOW)


@pytest.mark.usefixtures("manual_settings")
def test_status_without_database_does_not_create_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "threads.db"
    assert run_status(5, path) == 0
    assert not path.exists()
    assert "Belum ada database" in capsys.readouterr().out


@pytest.mark.usefixtures("manual_settings")
def test_status_reads_runs_and_posts_from_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "threads.db"
    with closing(connect(path)) as connection:
        run_id = start_run(connection, "tag:foodthreads", NOW - timedelta(hours=1))
        finish_run(connection, run_id, NOW, "ok", "tag:foodthreads: selesai", 0, 0)
    assert run_status(5, path) == 0
    out = capsys.readouterr().out
    assert "Boleh run sekarang? ✅ Ya" in out
    assert "#1 " in out and "1 run hari ini" in out
    assert "Database: 0 postingan" in out
    assert "Run #1 selesai tanpa satu pun postingan" in out


def test_status_bad_runs_option_fails_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "--runs", "0"]) == 1
    assert "--runs harus antara 1 dan 50" in capsys.readouterr().err
