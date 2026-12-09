"""Kriteria selesai Fase 6, disimulasikan tanpa membuka browser atau threads.com:
halaman login muncul -> run berhenti -> cooldown -> `run` menolak jalan sampai cooldown selesai.
"""

import csv
import json
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import scraper.main as main_module
import scraper.notify as notify_module
import scraper.runner as runner_module
from scraper.errors import GuardTripped, NotLoggedInError
from scraper.main import main
from scraper.notify import DANGER_SOUND, notification_command, notify
from scraper.parser import parse_search_page
from scraper.runner import MultiRunResult, RunSummary
from scraper.settings import Limits, Safety, Settings
from scraper.storage import connect, recent_runs, upsert_posts
from scraper.targets import Job, SearchTarget, TagTarget, Target

WIB = timezone(timedelta(hours=7))
START = datetime(2026, 12, 2, 10, 0, tzinfo=WIB)
LOGIN_WALL = "https://www.threads.com/login/?next=%2Fsearch%3Fq%3Dfoodthreads"


@dataclass
class FakePage:
    """Cukup untuk runner._check_danger: alamat halaman + screenshot."""

    url: str
    screenshots: list[str] = field(default_factory=list)

    def screenshot(self, path: str) -> None:
        self.screenshots.append(path)


@dataclass
class World:
    db: Path
    clock: list[datetime]
    notices: list[tuple[str, bool]]
    run_calls: list[str]
    page: FakePage
    scenario: str = "login_wall"
    targets: tuple[Target, ...] = ()
    jobs: tuple[Job, ...] = ()
    seen: dict[str, tuple[str, ...]] = field(default_factory=dict)  # target -> post_id run ini
    settings_override: Settings | None = None

    def runs(self) -> list[tuple[str, str | None]]:
        with closing(connect(self.db)) as connection:
            return [(run.outcome, run.target) for run in recent_runs(connection)]

    def cooldown_until(self) -> datetime | None:
        with closing(connect(self.db)) as connection:
            row = connection.execute("SELECT MAX(cooldown_until) FROM runs").fetchone()
        return datetime.fromisoformat(row[0]) if row[0] else None


def ok_summary(target: str = "tag:foodthreads", post_ids: tuple[str, ...] = ()) -> RunSummary:
    return RunSummary(
        target=target,
        run_dir=Path("data/raw/x"),
        pages_saved=1,
        unique_posts=20,
        new_in_db=7,
        updated_in_db=13,
        scrolls=4,
        minutes=1.2,
        stop_reason="batas postingan tercapai (20/20)",
        post_ids=post_ids,
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    state = World(
        db=tmp_path / "threads.db",
        clock=[START],
        notices=[],
        run_calls=[],
        page=FakePage(LOGIN_WALL),
    )

    def fake_run_targets(settings, browser, jobs, incremental=True):
        state.run_calls.append(",".join(job.target.name for job in jobs))
        state.jobs = jobs
        if state.scenario == "login_wall":
            # Jalur sungguhan runner + guard: halaman login muncul padahal sudah login.
            runner_module._check_danger(state.page, [])  # type: ignore[arg-type]
        if state.scenario == "not_logged_in":
            raise NotLoggedInError("Profil scraper belum login.")
        if state.scenario == "interrupt":
            raise KeyboardInterrupt
        if state.scenario == "hours_ran_out":
            return MultiRunResult((ok_summary(),), ("tag:kuliner",), "di luar jam operasi")
        return MultiRunResult(
            tuple(ok_summary(job.target.name, state.seen.get(job.target.name, ())) for job in jobs),
            (),
            None,
        )

    monkeypatch.setattr(main_module, "connect", lambda *_: connect(state.db))
    monkeypatch.setattr(main_module, "now_local", lambda: state.clock[0])
    monkeypatch.setattr(
        main_module, "load_settings", lambda: state.settings_override or Settings(browser="brave")
    )
    monkeypatch.setattr(main_module, "setup_logging", lambda command: tmp_path / "run.log")
    monkeypatch.setattr(
        main_module, "notify", lambda message, danger=False: state.notices.append((message, danger))
    )
    monkeypatch.setattr(main_module, "run_targets", fake_run_targets)
    monkeypatch.setattr(main_module, "load_targets", lambda: state.targets)
    monkeypatch.setattr(runner_module, "LOGS_DIR", tmp_path / "logs")
    return state


def world_settings(world: World, settings: Settings) -> None:
    """Ganti Settings yang dibaca `main` (fixture `world` memakai bawaan)."""
    world.settings_override = settings


def test_login_wall_stops_run_and_blocks_until_cooldown_ends(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Halaman login muncul -> berhenti, screenshot, cooldown, notifikasi bahaya.
    assert main(["run", "--tag", "foodthreads"]) == 1
    error_output = capsys.readouterr().err
    assert "Threads mengarahkan ke halaman 'login'" in error_output
    assert "Cooldown otomatis sampai" in error_output
    assert len(world.page.screenshots) == 1 and "danger_" in world.page.screenshots[0]
    assert world.runs() == [("danger", "tag:foodthreads")]
    until = world.cooldown_until()
    assert until is not None and 24 <= (until - START).total_seconds() / 3600 <= 48
    assert len(world.notices) == 1 and world.notices[0][1] is True  # dengan bunyi

    # 2. Selama cooldown (sudah tidak ada login wall lagi): ditolak, browser tidak dibuka.
    world.scenario = "ok"
    for later in (timedelta(hours=1), timedelta(hours=23, minutes=59)):
        world.clock[0] = START + later
        assert main(["run", "--tag", "foodthreads"]) == 1
        assert "masih cooldown" in capsys.readouterr().err
    assert world.run_calls == ["tag:foodthreads"]  # hanya run pertama
    assert len(world.runs()) == 1  # penolakan tidak dicatat sebagai run

    # 3. Setelah cooldown selesai (pada jam operasi): boleh jalan lagi.
    world.clock[0] = (until + timedelta(days=1)).replace(hour=9, minute=0)
    assert main(["run", "--tag", "foodthreads"]) == 0
    assert "Selesai tag:foodthreads" in capsys.readouterr().out
    assert world.run_calls == ["tag:foodthreads", "tag:foodthreads"]
    assert world.runs()[0] == ("ok", "tag:foodthreads")
    assert world.notices[-1] == ("Selesai 1 target: 20 postingan, 7 baru.", False)


def test_status_reports_the_cooldown_after_a_login_wall(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fase 9: `status` memakai gerbang yang sama dengan `run`, tanpa membuka browser."""
    assert main(["run", "--tag", "foodthreads"]) == 1
    capsys.readouterr()
    world.clock[0] = START + timedelta(hours=1)
    assert main_module.run_status(5, world.db) == 0
    out = capsys.readouterr().out
    assert "Boleh run sekarang? ⛔ Tidak: masih cooldown" in out
    assert "Cooldown:     AKTIF sampai" in out
    assert "🛑 bahaya" in out
    assert "Run #1 berhenti karena tanda bahaya: Threads mengarahkan ke halaman 'login'" in out
    assert world.run_calls == ["tag:foodthreads"]  # status tidak menjalankan apa pun


def test_daily_quota_counts_every_started_run(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.scenario = "ok"
    for minutes in (0, 60, 120):
        world.clock[0] = START + timedelta(minutes=minutes)
        assert main(["run", "--tag", "foodthreads"]) == 0
    world.clock[0] = START + timedelta(hours=4)
    assert main(["run", "--tag", "foodthreads"]) == 1
    assert "kuota harian habis (3/3" in capsys.readouterr().err
    world.clock[0] = START + timedelta(days=1)  # besok jam 10.00
    assert main(["run", "--tag", "foodthreads"]) == 0


def test_outside_active_hours_is_refused(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.scenario = "ok"
    world.clock[0] = START.replace(hour=22, minute=30)
    assert main(["run", "--tag", "foodthreads"]) == 1
    assert "di luar jam operasi" in capsys.readouterr().err
    assert world.run_calls == []


def test_manual_mode_runs_any_hour_and_any_number_of_times(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manual = Settings(browser="brave", safety=Safety(active_hours=None, max_runs_per_day=None))
    monkeypatch.setattr(main_module, "load_settings", lambda: manual)
    world.scenario = "ok"
    for minutes in range(5):  # 23.00 dst., lebih dari 3 kali
        world.clock[0] = START.replace(hour=23) + timedelta(minutes=minutes)
        assert main(["run", "--tag", "foodthreads"]) == 0
    assert len(world.run_calls) == 5

    # Tanda bahaya tetap memasang cooldown, dan cooldown tetap menolak run berikutnya.
    world.scenario = "login_wall"
    assert main(["run", "--tag", "foodthreads"]) == 1
    world.scenario = "ok"
    world.clock[0] += timedelta(hours=2)
    capsys.readouterr()
    assert main(["run", "--tag", "foodthreads"]) == 1
    assert "masih cooldown" in capsys.readouterr().err
    assert len(world.run_calls) == 6


def test_error_is_recorded_without_cooldown(world: World) -> None:
    world.scenario = "not_logged_in"
    assert main(["run", "--tag", "foodthreads"]) == 1
    assert world.runs() == [("error", "tag:foodthreads")]
    assert world.cooldown_until() is None
    assert world.notices and world.notices[0][1] is False


def test_interrupt_is_recorded(world: World) -> None:
    world.scenario = "interrupt"
    assert main(["run", "--tag", "foodthreads"]) == 130
    assert world.runs() == [("interrupted", "tag:foodthreads")]


def test_safe_page_does_not_trip(world: World, tmp_path: Path) -> None:
    page = FakePage("https://www.threads.com/search?q=foodthreads&serp_type=tags")
    runner_module._check_danger(page, [200, 200])  # type: ignore[arg-type]
    assert page.screenshots == []


def test_rate_limit_status_trips(world: World) -> None:
    page = FakePage("https://www.threads.com/search?q=foodthreads&serp_type=tags")
    statuses = [200, 429]
    with pytest.raises(GuardTripped, match="429"):
        runner_module._check_danger(page, statuses)  # type: ignore[arg-type]
    assert statuses == []  # sudah dibaca


def test_existing_version_1_database_keeps_working(world: World) -> None:
    with closing(sqlite3.connect(world.db)) as old:
        old.execute("CREATE TABLE posts (post_id TEXT PRIMARY KEY)")
        old.execute("PRAGMA user_version = 1")
    world.scenario = "ok"
    assert main(["run", "--tag", "foodthreads"]) == 0
    assert world.runs() == [("ok", "tag:foodthreads")]


# --- notify.py ---------------------------------------------------------------------------


def test_notification_command_passes_text_as_arguments() -> None:
    command = notification_command("Judul", 'Pesan "dengan" kutip')
    assert command[0] == "osascript"
    assert command[-2:] == ("Judul", 'Pesan "dengan" kutip')
    assert all("kutip" not in part for part in command[:-1])  # teks tidak masuk ke skrip


def test_notification_command_with_sound() -> None:
    command = notification_command("Judul", "Pesan", "Basso")
    assert command[-3:] == ("Judul", "Pesan", "Basso")
    assert any("sound name (item 3 of argv)" in part for part in command)


@dataclass
class Completed:
    returncode: int
    stderr: str = ""


def test_notify_runs_osascript(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_run(command: tuple[str, ...], **kwargs: object) -> Completed:
        calls.append(command)
        return Completed(0)

    monkeypatch.setattr(notify_module.sys, "platform", "darwin")
    monkeypatch.setattr(notify_module.subprocess, "run", fake_run)
    assert notify("Halo", danger=True) is True
    assert calls[0][-1] == DANGER_SOUND


@pytest.mark.parametrize(
    "outcome",
    [Completed(1, "error"), OSError("tidak ada"), subprocess.TimeoutExpired("osascript", 10)],
)
def test_notify_failure_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, outcome: object
) -> None:
    def fake_run(command: tuple[str, ...], **kwargs: object) -> object:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(notify_module.sys, "platform", "darwin")
    monkeypatch.setattr(notify_module.subprocess, "run", fake_run)
    assert notify("Halo") is False
    assert "Notifikasi gagal" in caplog.text


def test_notify_outside_macos(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(notify_module.sys, "platform", "linux")
    assert notify("Halo") is False
    assert "hanya tersedia di macOS" in caplog.text


# --- Banyak target dari targets.yaml (Fase 7) ------------------------------------------


def test_run_without_tag_processes_targets_in_one_quota_slot(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.scenario = "ok"
    world.targets = (
        TagTarget("foodthreads"),
        TagTarget("kuliner", sort="top", max_posts=10),
        TagTarget("resep"),
    )
    assert main(["run", "--limit", "15"]) == 0
    assert sorted(job.target.name for job in world.jobs) == [
        "tag:foodthreads",
        "tag:kuliner",
        "tag:resep",
    ]
    assert {job.limits.max_posts for job in world.jobs} == {15}  # --limit menimpa semua
    runs = world.runs()
    assert len(runs) == 1  # satu run = satu jatah kuota
    assert sorted(str(runs[0][1]).split(",")) == ["tag:foodthreads", "tag:kuliner", "tag:resep"]
    output = capsys.readouterr().out
    assert "Total: 60 postingan dari 3 target, 21 baru." in output
    assert world.notices[-1] == ("Selesai 3 target: 60 postingan, 21 baru.", False)


def test_target_max_posts_used_without_limit(world: World) -> None:
    world.scenario = "ok"
    world.targets = (TagTarget("kuliner", max_posts=10), TagTarget("resep"))
    assert main(["run"]) == 0
    limits = {job.target.name: job.limits.max_posts for job in world.jobs}
    assert limits == {"tag:kuliner": 10, "tag:resep": 30}  # 30 = bawaan settings


def test_targets_over_the_per_run_maximum_are_skipped(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world.scenario = "ok"
    world.targets = tuple(TagTarget(f"tag{index}") for index in range(4))
    small = Settings(browser="brave", safety=Safety(max_targets_per_run=2))
    monkeypatch.setattr(main_module, "load_settings", lambda: small)
    assert main(["run"]) == 0
    assert len(world.jobs) == 2
    assert "melebihi safety.max_targets_per_run" in capsys.readouterr().out


def test_hours_running_out_between_targets_is_reported(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.scenario = "hours_ran_out"
    world.targets = (TagTarget("foodthreads"), TagTarget("kuliner"))
    assert main(["run"]) == 0
    assert "Berhenti lebih awal (di luar jam operasi). Belum diproses: tag:kuliner" in (
        capsys.readouterr().out
    )
    with closing(connect(world.db)) as connection:
        message = connection.execute("SELECT message FROM runs").fetchone()[0]
    assert "berhenti lebih awal: di luar jam operasi" in message


def test_sort_and_since_need_tag(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--sort", "top"]) == 1
    assert "hanya bersama --tag" in capsys.readouterr().err
    assert world.run_calls == []


def test_single_tag_options_reach_the_job(world: World) -> None:
    world.scenario = "ok"
    assert main(["run", "--tag", "#Kuliner", "--sort", "top", "--since", "2026-11-01"]) == 0
    (job,) = world.jobs
    assert job.target == TagTarget("kuliner", sort="top", since=date(2026, 11, 1))


# --- Export otomatis setelah run -------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"


def _seed_posts(
    world: World, target: str = "tag:foodthreads", fixture: str = "tag_recent_scroll_1.json"
) -> tuple[str, ...]:
    """Isi database seolah dari run-run sebelumnya. -> post_id yang dimasukkan."""
    payload = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    posts = parse_search_page(payload, target, "2026-12-02T10:00:00").posts
    with closing(connect(world.db)) as connection:
        upsert_posts(connection, posts)
    return tuple(post.post_id for post in posts)


def _csv_ids(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["post_id"] for row in csv.DictReader(handle)}


@pytest.fixture
def exports(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "exports"
    monkeypatch.setattr(main_module, "EXPORTS_DIR", folder)
    world.scenario = "ok"
    return folder


def _with_auto_export(monkeypatch: pytest.MonkeyPatch, fmt: str | None) -> None:
    settings = Settings(browser="brave", auto_export=fmt)  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "load_settings", lambda: settings)


def test_auto_export_contains_only_posts_from_this_run(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _seed_posts(world)  # sebagian dari run lama, sebagian terlihat lagi di run ini
    world.seen = {"tag:foodthreads": ids[:5]}
    _with_auto_export(monkeypatch, "csv")
    assert main(["run", "--tag", "foodthreads"]) == 0
    (path,) = exports.glob("posts_foodthreads_*_run.csv")
    assert _csv_ids(path) == set(ids[:5])


def test_two_tags_get_separate_files_with_only_their_run_posts(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    food = _seed_posts(world, "tag:foodthreads", "tag_recent_scroll_1.json")
    mom = _seed_posts(world, "tag:momthreads", "tag_recent_scroll_2.json")
    world.targets = (TagTarget("foodthreads"), TagTarget("momthreads"))
    world.seen = {"tag:foodthreads": food[:3], "tag:momthreads": mom[:4]}
    _with_auto_export(monkeypatch, "csv")
    assert main(["run"]) == 0
    (food_file,) = exports.glob("posts_foodthreads_*_run.csv")
    (mom_file,) = exports.glob("posts_momthreads_*_run.csv")
    assert _csv_ids(food_file) == set(food[:3])
    assert _csv_ids(mom_file) == set(mom[:4])


def test_post_seen_under_second_tag_goes_to_that_tags_file(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Postingan pertama kali ditemukan di foodthreads, run ini terlihat di momthreads:
    # source_target tetap foodthreads, tetapi masuk file momthreads run ini.
    food = _seed_posts(world, "tag:foodthreads")
    world.seen = {"tag:momthreads": food[:2]}
    _with_auto_export(monkeypatch, "csv")
    assert main(["run", "--tag", "momthreads"]) == 0
    (path,) = exports.glob("posts_momthreads_*_run.csv")
    assert _csv_ids(path) == set(food[:2])
    assert list(exports.glob("posts_foodthreads_*")) == []


def test_export_option_overrides_settings(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.seen = {"tag:foodthreads": _seed_posts(world)}
    _with_auto_export(monkeypatch, "csv")
    assert main(["run", "--tag", "foodthreads", "--export", "json"]) == 0
    assert [path.suffix for path in exports.iterdir()] == [".json"]
    assert main(["run", "--tag", "foodthreads", "--export", "none"]) == 0
    assert len(list(exports.iterdir())) == 1  # tidak ada file baru


def test_no_export_when_switched_off(world: World, exports: Path) -> None:
    world.seen = {"tag:foodthreads": _seed_posts(world)}
    assert main(["run", "--tag", "foodthreads"]) == 0  # Settings bawaan: auto_export mati
    assert not exports.exists()


def test_tag_without_posts_in_this_run_is_reported_not_failed(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed_posts(world, "tag:kuliner")  # ada data lama, tapi run ini tidak melihat apa pun
    _with_auto_export(monkeypatch, "csv")
    assert main(["run", "--tag", "kuliner"]) == 0
    assert "tag:kuliner: tidak ada postingan di run ini" in capsys.readouterr().out
    assert not exports.exists()


def test_no_export_after_danger_or_refusal(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.seen = {"tag:foodthreads": _seed_posts(world)}
    _with_auto_export(monkeypatch, "csv")
    world.scenario = "login_wall"
    assert main(["run", "--tag", "foodthreads"]) == 1  # tanda bahaya
    assert main(["run", "--tag", "foodthreads"]) == 1  # ditolak: cooldown
    assert not exports.exists()


def test_export_write_failure_keeps_run_ok(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world.seen = {"tag:foodthreads": _seed_posts(world)}
    _with_auto_export(monkeypatch, "csv")

    def broken_write(rows, path, fmt):
        raise PermissionError("tidak boleh menulis")

    monkeypatch.setattr(main_module, "write_export", broken_write)
    assert main(["run", "--tag", "foodthreads"]) == 1
    assert "Export otomatis gagal" in capsys.readouterr().err
    assert world.runs()[0][0] == "ok"  # run tetap tercatat selesai normal


def test_manual_export_still_contains_whole_tag(
    world: World, exports: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = _seed_posts(world)
    assert main(["export", "--tag", "foodthreads"]) == 0
    (path,) = exports.glob("posts_foodthreads_*.csv")
    assert not path.stem.endswith("_run")
    assert _csv_ids(path) == set(ids)


def test_manual_export_of_empty_database(
    world: World, exports: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["export", "--tag", "kuliner"]) == 1
    assert "Database kosong" in capsys.readouterr().out


# --- Pencarian kata kunci (spec 0005) ---------------------------------------------------


def test_search_run_passes_the_gate_and_records_one_run(world: World) -> None:
    world.scenario = "ok"
    search_limits = Limits(max_posts=12, max_scrolls=60, max_minutes=9, stop_after_empty_scrolls=4)
    settings = Settings(browser="brave", search_limits=search_limits)
    world_settings(world, settings)
    assert main(["run", "--search", "salt bread"]) == 0
    (job,) = world.jobs
    assert job.target == SearchTarget("salt bread")
    assert job.target.url.endswith("?q=salt%20bread&serp_type=default&filter=recent")
    assert job.limits == search_limits  # limits.search, bukan limits.tag
    assert world.runs() == [("ok", "search:salt bread")]


def test_search_top_and_limit_override(world: World) -> None:
    world.scenario = "ok"
    assert main(["run", "--search", "Salt Bread", "--sort", "top", "--limit", "7"]) == 0
    (job,) = world.jobs
    assert job.target == SearchTarget("Salt Bread", sort="top")
    assert "filter=recent" not in job.target.url
    assert job.limits.max_posts == 7


def test_search_is_refused_during_cooldown(world: World) -> None:
    assert main(["run", "--tag", "foodthreads"]) == 1  # halaman login -> cooldown
    world.scenario = "ok"
    assert main(["run", "--search", "salt bread"]) == 1
    assert world.run_calls == ["tag:foodthreads"]


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--tag", "foodthreads", "--search", "salt bread"],
        ["run", "--search", "   "],
        ["run", "--search", "a" * 101],
    ],
)
def test_bad_search_options_never_start_a_run(
    world: World, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    world.scenario = "ok"
    assert main(argv) == 1
    assert "Gagal:" in capsys.readouterr().err
    assert world.run_calls == [] and world.runs() == []


def test_mixed_targets_share_one_run_and_get_their_own_exports(
    world: World, exports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    food = _seed_posts(world, "tag:foodthreads", "tag_recent_scroll_1.json")
    salt = _seed_posts(world, "search:salt bread", "keyword_recent_page_2.json")
    world.targets = (TagTarget("foodthreads"), SearchTarget("salt bread"))
    world.seen = {"tag:foodthreads": food[:3], "search:salt bread": salt[:4] + food[3:4]}
    _with_auto_export(monkeypatch, "csv")
    assert main(["run"]) == 0
    assert len(world.run_calls) == 1
    ((outcome, label),) = world.runs()
    assert outcome == "ok"
    assert sorted(str(label).split(",")) == ["search:salt bread", "tag:foodthreads"]
    (food_file,) = exports.glob("posts_foodthreads_*_run.csv")
    (salt_file,) = exports.glob("posts_search-salt_bread_*_run.csv")
    assert _csv_ids(food_file) == set(food[:3])
    # Postingan yang pertama ditemukan lewat tag tetap ikut file kata kunci run ini.
    assert _csv_ids(salt_file) == set(salt[:4] + food[3:4])


def test_manual_export_of_search_target(
    world: World, exports: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    salt = _seed_posts(world, "search:salt bread", "keyword_recent_page_2.json")
    _seed_posts(world, "tag:foodthreads")
    assert main(["export", "--search", "salt bread"]) == 0
    (path,) = exports.glob("posts_search-salt_bread_*.csv")
    assert _csv_ids(path) == set(salt)
    assert main(["export", "--tag", "foodthreads", "--search", "salt bread"]) == 1
    assert "salah satu" in capsys.readouterr().err
