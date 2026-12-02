"""Membaca config/targets.yaml menjadi daftar target yang tidak bisa diubah (Fase 7).

Saat ini hanya jenis `tag`. Jenis `profile` dan `post` sudah direncanakan (PLAN.md
bagian 4) tetapi butuh eksplorasi respons GraphQL-nya dulu oleh manusia (seperti
Fase 2), jadi ditolak dengan pesan yang jelas. Spec: docs/specs/0004.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast, get_args

import yaml

from scraper.errors import ConfigError
from scraper.parser import TagSort
from scraper.paths import TARGETS_PATH
from scraper.settings import Limits, parse_limit

TAG_PATTERN = re.compile(r"^[0-9A-Za-z_]{1,100}$")
TAG_KEYS = frozenset({"type", "tag", "sort", "max_posts", "since", "enabled"})
PLANNED_TYPES = ("profile", "post")


def normalize_tag(raw: str) -> str:
    """'#FoodThreads ' -> 'foodthreads'. Fungsi murni."""
    tag = raw.strip().lstrip("#").lower()
    if not TAG_PATTERN.match(tag):
        raise ConfigError(f"Tag tidak valid: {raw!r} (hanya huruf, angka, garis bawah).")
    return tag


@dataclass(frozen=True)
class TagTarget:
    tag: str  # sudah dinormalisasi, tanpa '#'
    sort: TagSort = "recent"
    max_posts: int | None = None  # None = pakai limits.tag.max_posts dari settings.yaml
    since: date | None = None  # berhenti saat satu halaman penuh lebih lama dari tanggal ini

    @property
    def name(self) -> str:
        """'tag:foodthreads' (sama dengan `source_target` di database)."""
        return f"tag:{self.tag}"


@dataclass(frozen=True)
class TagJob:
    """Satu target yang siap dijalankan, dengan batas yang sudah final."""

    target: TagTarget
    limits: Limits


def make_job(target: TagTarget, base: Limits, limit_override: int | None = None) -> TagJob:
    """Fungsi murni. max_posts: --limit (sekali jalan) > max_posts target > settings.yaml."""
    max_posts = limit_override or target.max_posts or base.max_posts
    return TagJob(target=target, limits=replace(base, max_posts=max_posts))


def parse_since(value: object, where: str) -> date | None:
    """Tanggal `YYYY-MM-DD` (YAML sudah mengubahnya jadi `date`). Fungsi murni."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise ConfigError(f"'{where}.since' harus tanggal berbentuk YYYY-MM-DD, mis. 2026-11-01.")


def parse_sort(value: object, where: str) -> TagSort:
    choices = get_args(TagSort)
    if value is None:
        return "recent"
    if not isinstance(value, str) or value.strip().lower() not in choices:
        raise ConfigError(f"'{where}.sort' harus salah satu dari: {', '.join(choices)}.")
    return cast(TagSort, value.strip().lower())


def parse_target(raw: object, where: str) -> TagTarget | None:
    """Satu item daftar `targets`. None = dimatikan (`enabled: false`). Fungsi murni."""
    if not isinstance(raw, Mapping):
        raise ConfigError(f"'{where}' harus berisi pasangan 'nama: nilai' (mis. type: tag).")
    data = cast(Mapping[str, Any], raw)
    kind = data.get("type")
    if kind in PLANNED_TYPES:
        raise ConfigError(
            f"'{where}': jenis target '{kind}' belum didukung. Respons GraphQL-nya perlu "
            "dieksplorasi dulu secara manual (seperti Fase 2, PLAN.md bagian 6)."
        )
    if kind != "tag":
        raise ConfigError(f"'{where}.type' harus 'tag' (sekarang: {kind!r}).")
    unknown = sorted(str(key) for key in data if key not in TAG_KEYS)
    if unknown:
        allowed = ", ".join(sorted(TAG_KEYS))
        raise ConfigError(f"'{where}': kolom tidak dikenal {unknown}. Yang boleh: {allowed}.")
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"'{where}.enabled' harus true atau false.")
    tag = data.get("tag")
    if not isinstance(tag, str):
        raise ConfigError(f"'{where}.tag' wajib diisi, mis. tag: foodthreads.")
    try:
        clean_tag = normalize_tag(tag)
    except ConfigError as error:
        raise ConfigError(f"'{where}.tag': {error}") from error
    max_posts = data.get("max_posts")
    target = TagTarget(
        tag=clean_tag,
        sort=parse_sort(data.get("sort"), where),
        max_posts=None if max_posts is None else int(parse_limit(max_posts, 0, "max_posts")),
        since=parse_since(data.get("since"), where),
    )
    return target if enabled else None


def parse_targets(raw: object) -> tuple[TagTarget, ...]:
    """Isi YAML mentah -> target aktif, urutan sesuai file. Fungsi murni."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("targets"), list):
        raise ConfigError("targets.yaml harus berisi daftar 'targets:' (lihat PLAN.md bagian 7).")
    items = cast(list[object], cast(Mapping[str, Any], raw)["targets"])
    parsed = [parse_target(item, f"targets[{index}]") for index, item in enumerate(items)]
    active = tuple(target for target in parsed if target is not None)
    if not active:
        raise ConfigError("targets.yaml tidak berisi target aktif (semua kosong/enabled: false).")
    keys = [(target.tag, target.sort) for target in active]
    duplicates = sorted({f"{tag} ({sort})" for tag, sort in keys if keys.count((tag, sort)) > 1})
    if duplicates:
        raise ConfigError(f"Target ganda di targets.yaml: {', '.join(duplicates)}.")
    return active


def load_targets(path: Path = TARGETS_PATH) -> tuple[TagTarget, ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ConfigError(
            f"File target tidak ditemukan: {path}. Buat dulu (contoh di PLAN.md bagian 7), "
            "atau pakai `run --tag <nama>`."
        ) from error
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"Format YAML di {path} tidak valid: {error}") from error
    return parse_targets(raw)
