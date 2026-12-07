from datetime import date, datetime
from pathlib import Path

import pytest

from scraper.errors import ConfigError
from scraper.login import SessionState
from scraper.main import (
    DEFAULT_CHECK_URL,
    build_parser,
    describe_import,
    describe_run,
    describe_session,
    export_choice,
    export_path,
    limit_option,
    option_target,
    run_exports,
    run_label,
    single_tag_target,
)
from scraper.runner import MultiRunResult, RunSummary
from scraper.settings import Limits
from scraper.storage import ImportResult
from scraper.targets import Job, SearchTarget, TagTarget


def test_check_uses_threads_home_and_settings_browser_by_default() -> None:
    args = build_parser().parse_args(["check"])
    assert args.command == "check"
    assert args.url == DEFAULT_CHECK_URL
    assert args.browser is None
    assert args.session is False


def test_check_accepts_custom_url_and_browser() -> None:
    args = build_parser().parse_args(
        ["check", "--url", "https://example.com/", "--browser", "chrome"]
    )
    assert args.url == "https://example.com/"
    assert args.browser == "chrome"


def test_check_session_flag() -> None:
    assert build_parser().parse_args(["check", "--session"]).session is True


def test_login_command_with_browser_override() -> None:
    args = build_parser().parse_args(["login", "--browser", "brave"])
    assert args.command == "login"
    assert args.browser == "brave"


def test_check_rejects_unknown_browser() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["check", "--browser", "firefox"])


def test_command_is_required() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_describe_logged_in() -> None:
    assert describe_session(SessionState(True, ("sessionid",))).startswith("✅")


def test_describe_logged_out_lists_cookie_names_only() -> None:
    message = describe_session(SessionState(False, ("csrftoken", "mid")))
    assert message.startswith("❌")
    assert "csrftoken, mid" in message


def test_describe_logged_out_without_cookies() -> None:
    assert "(tidak ada)" in describe_session(SessionState(False, ()))


def test_run_command_defaults() -> None:
    args = build_parser().parse_args(["run", "--tag", "foodthreads"])
    assert (args.command, args.tag, args.sort, args.limit) == ("run", "foodthreads", None, None)
    assert args.since is None


def test_run_without_tag_uses_targets_file() -> None:
    args = build_parser().parse_args(["run"])
    assert args.tag is None


def test_run_since_option() -> None:
    args = build_parser().parse_args(["run", "--tag", "x", "--since", "2026-11-01"])
    assert args.since == date(2026, 11, 1)
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--tag", "x", "--since", "1 November"])


def test_single_tag_target() -> None:
    target = single_tag_target("#FoodThreads", None, None)
    assert (target.tag, target.sort, target.since, target.max_posts) == (
        "foodthreads",
        "recent",
        None,
        None,
    )
    assert single_tag_target("x", "top", date(2026, 11, 1)).sort == "top"


def test_limit_option() -> None:
    assert limit_option(None) is None
    assert limit_option(10) == 10


def test_limit_option_has_no_ceiling() -> None:
    assert limit_option(1000) == 1000


@pytest.mark.parametrize("limit", [0, -5])
def test_limit_option_is_validated(limit: int) -> None:
    with pytest.raises(ConfigError):
        limit_option(limit)


def summary() -> RunSummary:
    return RunSummary(
        target="tag:x",
        run_dir=Path("data/raw/run"),
        pages_saved=2,
        unique_posts=40,
        new_in_db=35,
        updated_in_db=5,
        scrolls=3,
        minutes=1.5,
        stop_reason="batas postingan",
    )


def test_describe_run() -> None:
    text = describe_run(summary())
    assert "40 postingan unik" in text and "batas postingan" in text
    assert "35 postingan baru, 5 diperbarui" in text


def test_run_full_flag() -> None:
    assert build_parser().parse_args(["run", "--tag", "x", "--full"]).full is True
    assert build_parser().parse_args(["run", "--tag", "x"]).full is False


def test_import_raw_and_export_parse() -> None:
    args = build_parser().parse_args(["import-raw", "data/raw/a", "data/raw/b"])
    assert args.folders == [Path("data/raw/a"), Path("data/raw/b")]
    assert build_parser().parse_args(["import-raw"]).folders == []
    args = build_parser().parse_args(["export", "--format", "json", "--tag", "foodthreads"])
    assert (args.format, args.tag, args.output) == ("json", "foodthreads", None)


def test_export_path() -> None:
    now = datetime(2026, 12, 2, 13, 5)
    assert export_path("foodthreads", "csv", now).name == "posts_foodthreads_2026-12-02T1305.csv"
    assert export_path(None, "json", now).name == "posts_semua_2026-12-02T1305.json"


def test_describe_import() -> None:
    text = describe_import(Path("data/raw/2026_tag-x"), ImportResult(2, 30, 9, 1))
    assert text == "2026_tag-x: 2 halaman -> 30 baru, 9 sudah ada, 1 halaman tidak terbaca"


def test_run_export_option() -> None:
    assert build_parser().parse_args(["run"]).export is None
    assert build_parser().parse_args(["run", "--export", "json"]).export == "json"
    assert build_parser().parse_args(["run", "--export", "none"]).export == "none"
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--export", "xlsx"])


@pytest.mark.parametrize(
    ("option", "configured", "expected"),
    [
        (None, "csv", "csv"),
        (None, None, None),
        ("json", "csv", "json"),
        ("csv", None, "csv"),
        ("none", "csv", None),
    ],
)
def test_export_choice(option: str | None, configured: str | None, expected: str | None) -> None:
    assert export_choice(option, configured) == expected  # type: ignore[arg-type]


def _summary(target: str, post_ids: tuple[str, ...] = ()) -> RunSummary:
    return RunSummary(target, Path("x"), 1, 20, 1, 19, 3, 1.0, "selesai", post_ids)


def test_run_exports_follow_run_order_and_merge_same_tag() -> None:
    limits = Limits(30, 40, 8, 3)
    jobs = (
        Job(TagTarget("kuliner"), limits),
        Job(TagTarget("resep", sort="top"), limits),
        Job(TagTarget("resep"), limits),
        Job(TagTarget("belum"), limits),
    )
    result = MultiRunResult(
        (
            _summary("tag:resep", ("r1", "r2")),
            _summary("tag:kuliner", ("k1",)),
            _summary("tag:resep", ("r2", "r3")),
        ),
        ("tag:belum",),
        "di luar jam operasi",
    )
    exports = run_exports(result, jobs)
    assert [(target.slug, ids) for target, ids in exports] == [
        ("resep", ("r1", "r2", "r3")),
        ("kuliner", ("k1",)),
    ]


def test_export_path_for_run() -> None:
    now = datetime(2026, 12, 2, 15, 21)
    assert export_path("momthreads", "csv", now, from_run=True).name == (
        "posts_momthreads_2026-12-02T1521_run.csv"
    )


# --- Pencarian kata kunci (spec 0005) ---------------------------------------------------


def test_run_search_option() -> None:
    args = build_parser().parse_args(["run", "--search", "salt bread", "--sort", "top"])
    assert (args.tag, args.search, args.sort) == (None, "salt bread", "top")
    assert build_parser().parse_args(["export", "--search", "salt bread"]).search == "salt bread"


def test_option_target() -> None:
    assert option_target(None, None, None, None) is None
    assert option_target("#Kuliner", None, "top", None) == TagTarget("kuliner", sort="top")
    target = option_target(None, "Salt Bread ", None, date(2026, 11, 1))
    assert target == SearchTarget("Salt Bread ", "recent", None, date(2026, 11, 1))


@pytest.mark.parametrize(
    ("tag", "search", "sort", "message"),
    [
        ("x", "y", None, "salah satu"),
        (None, None, "top", "hanya bersama --tag atau --search"),
        (None, "", None, "kosong"),
        (None, "salt\nbread", None, "karakter kontrol"),
    ],
)
def test_option_target_refusals(
    tag: str | None, search: str | None, sort: str | None, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        option_target(tag, search, sort, None)  # type: ignore[arg-type]


def test_export_path_for_search_target() -> None:
    now = datetime(2026, 12, 3, 9, 7)
    target = SearchTarget("salt bread")
    assert export_path(target.slug, "csv", now, from_run=True).name == (
        "posts_search-salt_bread_2026-12-03T0907_run.csv"
    )


def test_run_label_mixes_kinds() -> None:
    limits = Limits(30, 40, 8, 3)
    jobs = (Job(TagTarget("foodthreads"), limits), Job(SearchTarget("salt bread"), limits))
    assert run_label(jobs) == "tag:foodthreads,search:salt bread"
