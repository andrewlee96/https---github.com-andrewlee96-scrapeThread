"""config/targets.yaml -> TagTarget (Fase 7, docs/specs/0004)."""

from datetime import date, datetime
from pathlib import Path

import pytest

from scraper.errors import ConfigError
from scraper.paths import TARGETS_PATH
from scraper.settings import Limits
from scraper.targets import TagJob, TagTarget, load_targets, make_job, parse_targets

BASE = Limits(max_posts=30, max_scrolls=40, max_minutes=8, stop_after_empty_scrolls=3)


def one(**fields: object) -> TagTarget:
    (target,) = parse_targets({"targets": [{"type": "tag", "tag": "foodthreads", **fields}]})
    return target


def test_minimal_target_uses_defaults() -> None:
    assert one() == TagTarget(tag="foodthreads", sort="recent", max_posts=None, since=None)
    assert one().name == "tag:foodthreads"


def test_full_target() -> None:
    target = one(tag="#Kuliner", sort="Top", max_posts=50, since=date(2026, 11, 1))
    assert target == TagTarget("kuliner", "top", 50, date(2026, 11, 1))


@pytest.mark.parametrize(
    "since", [date(2026, 11, 1), "2026-11-01", " 2026-11-01 ", datetime(2026, 11, 1, 9, 30)]
)
def test_since_forms(since: object) -> None:
    assert one(since=since).since == date(2026, 11, 1)


def test_disabled_targets_are_left_out() -> None:
    targets = parse_targets(
        {
            "targets": [
                {"type": "tag", "tag": "a", "enabled": False},
                {"type": "tag", "tag": "b", "enabled": True},
                {"type": "tag", "tag": "c"},
            ]
        }
    )
    assert [target.tag for target in targets] == ["b", "c"]


def test_same_tag_with_both_sorts_is_allowed() -> None:
    raw = {"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "a", "sort": "top"}]}
    assert len(parse_targets(raw)) == 2


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {"targets": "foodthreads"},
        {"target": [{"type": "tag", "tag": "a"}]},  # salah ketik
        {"targets": []},
        {"targets": [{"type": "tag", "tag": "a", "enabled": False}]},  # tidak ada yang aktif
        {"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "#A"}]},  # ganda
        {"targets": ["foodthreads"]},
        {"targets": [{"tag": "a"}]},  # type wajib
        {"targets": [{"type": "hashtag", "tag": "a"}]},
        {"targets": [{"type": "tag"}]},  # tag wajib
        {"targets": [{"type": "tag", "tag": 123}]},
        {"targets": [{"type": "tag", "tag": "food threads"}]},
        {"targets": [{"type": "tag", "tag": "a", "sort": "terbaru"}]},
        {"targets": [{"type": "tag", "tag": "a", "sort": 1}]},
        {"targets": [{"type": "tag", "tag": "a", "max_posts": 0}]},
        {"targets": [{"type": "tag", "tag": "a", "max_posts": -1}]},
        {"targets": [{"type": "tag", "tag": "a", "since": "1 November"}]},
        {"targets": [{"type": "tag", "tag": "a", "since": 20261101}]},
        {"targets": [{"type": "tag", "tag": "a", "enabled": "ya"}]},
        {"targets": [{"type": "tag", "tag": "a", "max_post": 10}]},  # kolom salah ketik
    ],
)
def test_invalid_targets(raw: object) -> None:
    with pytest.raises(ConfigError):
        parse_targets(raw)


@pytest.mark.parametrize("kind", ["profile", "post"])
def test_planned_types_explain_what_is_missing(kind: str) -> None:
    with pytest.raises(ConfigError, match="belum didukung"):
        parse_targets({"targets": [{"type": kind, "username": "x"}]})


def test_error_names_the_item() -> None:
    with pytest.raises(ConfigError, match=r"targets\[1\]"):
        parse_targets({"targets": [{"type": "tag", "tag": "a"}, {"type": "tag", "tag": "b!"}]})


def test_make_job_limit_priority() -> None:
    plain, own = TagTarget("a"), TagTarget("b", max_posts=10)
    assert make_job(plain, BASE) == TagJob(plain, BASE)
    assert make_job(own, BASE).limits.max_posts == 10
    assert make_job(own, BASE, 5).limits.max_posts == 5  # --limit menang
    assert make_job(own, BASE, 5).limits.max_scrolls == 40


def test_project_targets_file_is_valid() -> None:
    assert TagTarget("foodthreads") in load_targets(TARGETS_PATH)


def test_missing_targets_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="run --tag"):
        load_targets(tmp_path / "targets.yaml")


def test_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text("targets: [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_targets(path)


def test_yaml_dates_and_comments(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text(
        "# komentar\ntargets:\n  - type: tag\n    tag: foodthreads\n    since: 2026-11-01\n",
        encoding="utf-8",
    )
    assert load_targets(path) == (TagTarget("foodthreads", since=date(2026, 11, 1)),)
