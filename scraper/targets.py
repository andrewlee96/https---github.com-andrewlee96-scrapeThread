"""Membaca config/targets.yaml menjadi daftar target yang tidak bisa diubah (Fase 7).

Jenis target: `tag` (spec 0004) dan `search`, pencarian kata kunci (spec 0005).
Jenis `profile` dan `post` sudah direncanakan (PLAN.md bagian 4) tetapi butuh
eksplorasi respons GraphQL-nya dulu oleh manusia (seperti Fase 2), jadi ditolak
dengan pesan yang jelas. Semua fungsi di sini murni kecuali `load_targets`.
"""

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast, get_args
from urllib.parse import quote

import yaml

from scraper.errors import ConfigError
from scraper.parser import TagSort
from scraper.paths import TARGETS_PATH
from scraper.settings import Limits, Settings, parse_limit

SEARCH_PAGE_URL = "https://www.threads.com/search"
TAG_PATTERN = re.compile(r"^[0-9A-Za-z_]{1,100}$")
TAG_KEYS = frozenset({"type", "tag", "sort", "max_posts", "since", "enabled"})
SEARCH_KEYS = frozenset({"type", "query", "sort", "max_posts", "since", "enabled"})
PLANNED_TYPES = ("profile", "post")
QUERY_MAX_LENGTH = 100
SLUG_UNSAFE = re.compile(r"[^0-9A-Za-z_]+")
SLUG_MAX_LENGTH = 60


def normalize_tag(raw: str) -> str:
    """'#FoodThreads ' -> 'foodthreads'. Fungsi murni."""
    tag = raw.strip().lstrip("#").lower()
    if not TAG_PATTERN.match(tag):
        raise ConfigError(f"Tag tidak valid: {raw!r} (hanya huruf, angka, garis bawah).")
    return tag


def validate_query(raw: str) -> str:
    """Kata kunci dipakai PERSIS seperti diketik; hanya ditolak bila tidak valid. Fungsi murni."""
    if not raw.strip():
        raise ConfigError("Kata kunci tidak boleh kosong atau hanya spasi.")
    if len(raw) > QUERY_MAX_LENGTH:
        raise ConfigError(
            f"Kata kunci paling panjang {QUERY_MAX_LENGTH} karakter (sekarang: {len(raw)})."
        )
    if any(unicodedata.category(char) == "Cc" for char in raw):
        raise ConfigError(f"Kata kunci berisi karakter kontrol (mis. baris baru): {raw!r}.")
    return raw


def tag_url(tag: str, sort: TagSort = "recent") -> str:
    """URL halaman tag; `recent` langsung membuka tab Terbaru. Fungsi murni."""
    url = f"{SEARCH_PAGE_URL}?q={quote(tag)}&serp_type=tags"
    return f"{url}&filter=recent" if sort == "recent" else url


def search_url(query: str, sort: TagSort = "recent") -> str:
    """URL pencarian kata kunci; `recent` membuka tab Terbaru. Fungsi murni."""
    url = f"{SEARCH_PAGE_URL}?q={quote(query, safe='')}&serp_type=default"
    return f"{url}&filter=recent" if sort == "recent" else url


def search_slug(query: str) -> str:
    """'salt bread' -> 'search-salt_bread', aman untuk nama folder & file. Fungsi murni."""
    return f"search-{SLUG_UNSAFE.sub('_', query)[:SLUG_MAX_LENGTH]}"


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

    @property
    def slug(self) -> str:
        """Bagian nama file export: 'foodthreads' (sama seperti sebelum ada jenis lain)."""
        return self.tag

    @property
    def folder_slug(self) -> str:
        """Bagian nama folder data/raw/: 'tag-foodthreads'."""
        return f"tag-{self.tag}"

    @property
    def url(self) -> str:
        return tag_url(self.tag, self.sort)


@dataclass(frozen=True)
class SearchTarget:
    query: str  # persis seperti diketik (tidak dikecilkan, spasi tidak dirapikan)
    sort: TagSort = "recent"
    max_posts: int | None = None  # None = pakai limits.search.max_posts dari settings.yaml
    since: date | None = None

    @property
    def name(self) -> str:
        """'search:salt bread' (sama dengan `source_target` di database)."""
        return f"search:{self.query}"

    @property
    def slug(self) -> str:
        return search_slug(self.query)

    @property
    def folder_slug(self) -> str:
        return self.slug

    @property
    def url(self) -> str:
        return search_url(self.query, self.sort)


Target = TagTarget | SearchTarget


@dataclass(frozen=True)
class Job:
    """Satu target yang siap dijalankan, dengan batas yang sudah final."""

    target: Target
    limits: Limits


def limits_for(target: Target, settings: Settings) -> Limits:
    """Batas dasar sesuai jenis target: limits.tag atau limits.search. Fungsi murni."""
    return settings.search_limits if isinstance(target, SearchTarget) else settings.tag_limits


def make_job(target: Target, base: Limits, limit_override: int | None = None) -> Job:
    """Fungsi murni. max_posts: --limit (sekali jalan) > max_posts target > settings.yaml."""
    max_posts = limit_override or target.max_posts or base.max_posts
    return Job(target=target, limits=replace(base, max_posts=max_posts))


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


def _check_keys(data: Mapping[str, Any], allowed: frozenset[str], where: str) -> None:
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        names = ", ".join(sorted(allowed))
        raise ConfigError(f"'{where}': kolom tidak dikenal {unknown}. Yang boleh: {names}.")


def _required_text(
    data: Mapping[str, Any], key: str, example: str, check: Callable[[str], str], where: str
) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ConfigError(f"'{where}.{key}' wajib diisi teks, mis. {key}: {example}.")
    try:
        return check(value)
    except ConfigError as error:
        raise ConfigError(f"'{where}.{key}': {error}") from error


def _max_posts(data: Mapping[str, Any], where: str) -> int | None:
    value = data.get("max_posts")
    try:
        return None if value is None else int(parse_limit(value, 0, "max_posts"))
    except ConfigError as error:
        raise ConfigError(f"'{where}': {error}") from error


def parse_target(raw: object, where: str) -> Target | None:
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
    if kind not in ("tag", "search"):
        raise ConfigError(f"'{where}.type' harus 'tag' atau 'search' (sekarang: {kind!r}).")
    _check_keys(data, TAG_KEYS if kind == "tag" else SEARCH_KEYS, where)
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"'{where}.enabled' harus true atau false.")
    sort, since = parse_sort(data.get("sort"), where), parse_since(data.get("since"), where)
    target: Target
    if kind == "tag":
        tag = _required_text(data, "tag", "foodthreads", normalize_tag, where)
        target = TagTarget(tag=tag, sort=sort, max_posts=_max_posts(data, where), since=since)
    else:
        query = _required_text(data, "query", '"salt bread"', validate_query, where)
        target = SearchTarget(
            query=query, sort=sort, max_posts=_max_posts(data, where), since=since
        )
    return target if enabled else None


def parse_targets(raw: object) -> tuple[Target, ...]:
    """Isi YAML mentah -> target aktif, urutan sesuai file. Fungsi murni."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("targets"), list):
        raise ConfigError("targets.yaml harus berisi daftar 'targets:' (lihat PLAN.md bagian 7).")
    items = cast(list[object], cast(Mapping[str, Any], raw)["targets"])
    parsed = [parse_target(item, f"targets[{index}]") for index, item in enumerate(items)]
    active = tuple(target for target in parsed if target is not None)
    if not active:
        raise ConfigError("targets.yaml tidak berisi target aktif (semua kosong/enabled: false).")
    keys = [(target.name, target.sort) for target in active]
    duplicates = sorted({f"{name} ({sort})" for name, sort in keys if keys.count((name, sort)) > 1})
    if duplicates:
        raise ConfigError(f"Target ganda di targets.yaml: {', '.join(duplicates)}.")
    return active


def load_targets(path: Path = TARGETS_PATH) -> tuple[Target, ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ConfigError(
            f"File target tidak ditemukan: {path}. Buat dulu (contoh di PLAN.md bagian 7), "
            'atau pakai `run --tag <nama>` / `run --search "kata kunci"`.'
        ) from error
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"Format YAML di {path} tidak valid: {error}") from error
    return parse_targets(raw)
