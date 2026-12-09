"""Menyimpan data ke disk (modul "pinggir").

- Respons mentah per halaman di data/raw/<waktu>_<target>/page_NNN.json (Fase 4).
- Database SQLite data/threads.db: tabel `posts`, anti-duplikat lewat post_id (Fase 5).
- Export ke CSV/JSON di data/exports/ (Fase 5).
- Riwayat run (tabel `runs`): kuota harian & cooldown setelah tanda bahaya (Fase 6).
- Ringkasan per target untuk perintah `status` (Fase 9).
Skema & keputusan: docs/specs/0002-database-and-export.md, docs/specs/0003-safety-layer.md.
"""

import csv
import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any, Literal

from scraper.collector import CapturedResponse
from scraper.errors import DatabaseError, ParseError
from scraper.guard import RunOutcome, RunRecord
from scraper.parser import Post, parse_search_page
from scraper.paths import DB_PATH, RAW_DIR
from scraper.settings import ExportFormat
from scraper.status import TargetStats


def run_dir_name(target_slug: str, started_at: datetime) -> str:
    """Fungsi murni: '2026-12-02T120501_tag-foodthreads'."""
    return f"{started_at.strftime('%Y-%m-%dT%H%M%S')}_{target_slug}"


def new_run_dir(target_slug: str, started_at: datetime, root: Path = RAW_DIR) -> Path:
    path = root / run_dir_name(target_slug, started_at)
    path.mkdir(parents=True, exist_ok=False)
    return path


PageSource = Literal["graphql", "html"]


@dataclass(frozen=True)
class RawPageMeta:
    """Metadata satu halaman mentah. Tanpa token sesi: hanya `variables` permintaan."""

    friendly_name: str
    status: int | None
    url_path: str
    variables: dict[str, Any] | None
    target: str  # mis. 'search:salt bread'; dibaca `import-raw` sebelum nama folder
    source: PageSource  # 'graphql' (respons query) atau 'html' (blok preloader, spec 0005)


def graphql_meta(captured: CapturedResponse, target: str) -> RawPageMeta:
    """Fungsi murni: metadata halaman dari respons GraphQL yang tertangkap."""
    return RawPageMeta(
        friendly_name=captured.friendly_name,
        status=captured.status,
        url_path=captured.url_path,
        variables=captured.variables,
        target=target,
        source="graphql",
    )


def save_raw_page(
    run_dir: Path,
    index: int,
    meta: RawPageMeta,
    payload: dict[str, Any],
    captured_at: datetime,
) -> Path:
    """Simpan satu halaman + metadata (tanpa token sesi) sebagai page_001.json, dst."""
    record = {
        "friendly_name": meta.friendly_name,
        "status": meta.status,
        "url_path": meta.url_path,
        "captured_at": captured_at.isoformat(timespec="seconds"),
        "variables": meta.variables,
        "target": meta.target,
        "source": meta.source,
        "body": payload,
    }
    path = run_dir / f"page_{index:03d}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def target_from_run_dir(name: str) -> str:
    """Fungsi murni: '2026-12-02T121641_tag-foodthreads' -> 'tag:foodthreads'.

    Hanya untuk folder lama yang rekaman halamannya belum membawa `target`.
    """
    _, _, slug = name.partition("_")
    kind, _, value = slug.partition("-")
    if not kind or not value:
        raise ValueError(f"Nama folder run tidak dikenali: {name!r}")
    return f"{kind}:{value}"


# --- SQLite --------------------------------------------------------------------------

POSTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    post_id          TEXT PRIMARY KEY,
    code             TEXT NOT NULL,
    url              TEXT NOT NULL,
    author_username  TEXT NOT NULL,
    author_id        TEXT,
    text             TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    like_count       INTEGER,
    reply_count      INTEGER,
    repost_count     INTEGER,
    quote_count      INTEGER,
    media_type       INTEGER NOT NULL,
    media_urls       TEXT NOT NULL,
    is_reply         INTEGER NOT NULL,
    parent_post_id   TEXT,
    quoted_post_id   TEXT,
    source_target    TEXT NOT NULL,
    first_scraped_at TEXT NOT NULL,
    last_scraped_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_posts_target_created ON posts (source_target, created_at);
"""

RUNS_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    target         TEXT NOT NULL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    outcome        TEXT NOT NULL,
    message        TEXT,
    unique_posts   INTEGER,
    new_posts      INTEGER,
    cooldown_until TEXT
);
"""

# MIGRATIONS[i] membawa database dari versi i ke versi i + 1 (PRAGMA user_version).
# Semua langkah idempoten (IF NOT EXISTS), jadi aman walau terulang.
MIGRATIONS = (POSTS_SCHEMA, RUNS_SCHEMA)
SCHEMA_VERSION = len(MIGRATIONS)

UPSERT = """
INSERT INTO posts (
    post_id, code, url, author_username, author_id, text, created_at,
    like_count, reply_count, repost_count, quote_count, media_type, media_urls,
    is_reply, parent_post_id, quoted_post_id, source_target,
    first_scraped_at, last_scraped_at
) VALUES (
    :post_id, :code, :url, :author_username, :author_id, :text, :created_at,
    :like_count, :reply_count, :repost_count, :quote_count, :media_type, :media_urls,
    :is_reply, :parent_post_id, :quoted_post_id, :source_target,
    :scraped_at, :scraped_at
)
ON CONFLICT (post_id) DO UPDATE SET
    text = excluded.text,
    like_count = excluded.like_count,
    reply_count = excluded.reply_count,
    repost_count = excluded.repost_count,
    quote_count = excluded.quote_count,
    media_urls = excluded.media_urls,
    last_scraped_at = MAX(posts.last_scraped_at, excluded.last_scraped_at),
    first_scraped_at = MIN(posts.first_scraped_at, excluded.first_scraped_at)
"""

EXPORT_COLUMNS = (
    "post_id",
    "url",
    "author_username",
    "text",
    "created_at",
    "created_at_local",
    "like_count",
    "reply_count",
    "repost_count",
    "quote_count",
    "media_type",
    "media_urls",
    "is_reply",
    "parent_post_id",
    "quoted_post_id",
    "source_target",
    "first_scraped_at",
    "last_scraped_at",
)


@dataclass(frozen=True)
class UpsertResult:
    inserted: int  # postingan yang baru pertama kali masuk database
    updated: int  # postingan lama yang angkanya diperbarui


def post_to_row(post: Post) -> dict[str, object]:
    """Fungsi murni: `Post` -> parameter SQL."""
    return {
        "post_id": post.post_id,
        "code": post.code,
        "url": post.url,
        "author_username": post.author_username,
        "author_id": post.author_id,
        "text": post.text,
        "created_at": post.created_at,
        "like_count": post.like_count,
        "reply_count": post.reply_count,
        "repost_count": post.repost_count,
        "quote_count": post.quote_count,
        "media_type": post.media_type,
        "media_urls": json.dumps(list(post.media_urls)),
        "is_reply": int(post.is_reply),
        "parent_post_id": post.parent_post_id,
        "quoted_post_id": post.quoted_post_id,
        "source_target": post.source_target,
        "scraped_at": post.scraped_at,
    }


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Buka (dan bila perlu buat) database. Skema dibuat otomatis."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    migrate(connection)
    return connection


def migrate(connection: sqlite3.Connection) -> int:
    """Naikkan skema ke SCHEMA_VERSION. Mengembalikan versi sebelum migrasi."""
    current = connection.execute("PRAGMA user_version").fetchone()[0]
    if current > SCHEMA_VERSION:
        connection.close()
        raise DatabaseError(
            f"Database versi {current} lebih baru dari yang dikenal kode ini ({SCHEMA_VERSION})."
        )
    for version in range(current, SCHEMA_VERSION):
        connection.executescript(MIGRATIONS[version])
        connection.execute(f"PRAGMA user_version = {version + 1}")
    return current


def known_post_ids(connection: sqlite3.Connection, post_ids: Sequence[str]) -> frozenset[str]:
    """Dari `post_ids`, mana yang sudah ada di database."""
    if not post_ids:
        return frozenset()
    placeholders = ",".join("?" * len(post_ids))
    rows = connection.execute(
        f"SELECT post_id FROM posts WHERE post_id IN ({placeholders})", tuple(post_ids)
    )
    return frozenset(row[0] for row in rows)


def upsert_posts(connection: sqlite3.Connection, posts: Iterable[Post]) -> UpsertResult:
    """Simpan postingan: yang baru ditambah, yang lama diperbarui angkanya. Satu transaksi."""
    unique = {post.post_id: post for post in posts}
    known = known_post_ids(connection, tuple(unique))
    with connection:
        connection.executemany(UPSERT, [post_to_row(post) for post in unique.values()])
    return UpsertResult(inserted=len(unique) - len(known), updated=len(known))


def count_posts(connection: sqlite3.Connection, source_target: str | None = None) -> int:
    if source_target is None:
        return connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    return connection.execute(
        "SELECT COUNT(*) FROM posts WHERE source_target = ?", (source_target,)
    ).fetchone()[0]


EXPORT_ID_CHUNK = 500  # jumlah `?` per query, jauh di bawah batas SQLite


def fetch_for_export(
    connection: sqlite3.Connection,
    source_target: str | None = None,
    post_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], ...]:
    """Baris siap export, terbaru dulu. `media_urls` dikembalikan sebagai list.

    `post_ids`: hanya postingan ini (mis. yang terlihat di satu run), apa pun
    `source_target`-nya. Daftar kosong -> tidak ada baris.
    """
    columns = ", ".join(column for column in EXPORT_COLUMNS if column != "created_at_local")
    if post_ids is not None:
        unique = tuple(dict.fromkeys(post_ids))
        found: list[sqlite3.Row] = []
        for start in range(0, len(unique), EXPORT_ID_CHUNK):
            chunk = unique[start : start + EXPORT_ID_CHUNK]
            marks = ", ".join("?" for _ in chunk)
            query = f"SELECT {columns} FROM posts WHERE post_id IN ({marks})"
            found += connection.execute(query, chunk).fetchall()
        found.sort(key=lambda row: (row["created_at"], row["post_id"]), reverse=True)
        return tuple(_export_row(dict(row)) for row in found)
    query = f"SELECT {columns} FROM posts"
    params: tuple[str, ...] = ()
    if source_target is not None:
        query += " WHERE source_target = ?"
        params = (source_target,)
    query += " ORDER BY created_at DESC, post_id DESC"
    rows = connection.execute(query, params).fetchall()
    return tuple(_export_row(dict(row)) for row in rows)


def to_local_time(iso_utc: str, tz: tzinfo | None = None) -> str:
    """Fungsi murni: '2026-12-02T04:30:31Z' -> '2026-12-02 11:30:31' (zona waktu laptop)."""
    moment = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
    return moment.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")


def _export_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "created_at_local": to_local_time(row["created_at"]),
        "media_urls": json.loads(row["media_urls"]),
        "is_reply": bool(row["is_reply"]),
    }


def csv_cell(value: object) -> object:
    """Fungsi murni: list -> 'a | b', None -> '' (lebih rapi di Excel/Sheets)."""
    if isinstance(value, list):
        return " | ".join(str(item) for item in value)
    return "" if value is None else value


def write_export(rows: Sequence[dict[str, Any]], path: Path, fmt: ExportFormat) -> Path:
    """Tulis CSV (UTF-8 dengan BOM agar emoji tampil benar di Excel) atau JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        path.write_text(json.dumps(list(rows), ensure_ascii=False, indent=2), encoding="utf-8")
        return path
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPORT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: csv_cell(row[key]) for key in EXPORT_COLUMNS})
    return path


# --- Impor ulang data mentah ----------------------------------------------------------


@dataclass(frozen=True)
class ImportResult:
    pages: int
    inserted: int
    updated: int
    unreadable_pages: int


def import_run_dir(connection: sqlite3.Connection, run_dir: Path) -> ImportResult:
    """Masukkan ulang semua page_NNN.json dari satu folder run ke database.

    Berguna untuk data lama (mis. Fase 4) atau setelah parser diperbaiki.
    Aman dijalankan berkali-kali: duplikat tidak bertambah. Target diambil dari
    rekaman halaman (`target`); rekaman lama tanpa kolom itu memakai nama folder.
    """
    pages = inserted = updated = unreadable = 0
    for page_file in sorted(run_dir.glob("page_*.json")):
        record = json.loads(page_file.read_text(encoding="utf-8"))
        recorded = record.get("target") if isinstance(record, dict) else None
        target = recorded if isinstance(recorded, str) else target_from_run_dir(run_dir.name)
        try:
            parsed = parse_search_page(record["body"], target, str(record["captured_at"]))
        except (ParseError, KeyError, TypeError):
            unreadable += 1
            continue
        result = upsert_posts(connection, parsed.posts)
        pages += 1
        inserted += result.inserted
        updated += result.updated
    return ImportResult(pages, inserted, updated, unreadable)


# --- Riwayat run (kuota harian & cooldown) ---------------------------------------------


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat(timespec="seconds")


def start_run(connection: sqlite3.Connection, target: str, started_at: datetime) -> int:
    """Catat run yang baru dimulai (outcome 'running'). Dicatat SEBELUM browser dibuka,
    jadi run yang macet/crash tetap terhitung di kuota harian."""
    with connection:
        cursor = connection.execute(
            "INSERT INTO runs (target, started_at, outcome) VALUES (?, ?, 'running')",
            (target, _iso(started_at)),
        )
    return int(cursor.lastrowid or 0)


def finish_run(
    connection: sqlite3.Connection,
    run_id: int,
    finished_at: datetime,
    outcome: RunOutcome,
    message: str,
    unique_posts: int | None = None,
    new_posts: int | None = None,
    cooldown_until: datetime | None = None,
) -> None:
    with connection:
        connection.execute(
            """
            UPDATE runs SET finished_at = ?, outcome = ?, message = ?, unique_posts = ?,
                            new_posts = ?, cooldown_until = ?
            WHERE run_id = ?
            """,
            (
                _iso(finished_at),
                outcome,
                message,
                unique_posts,
                new_posts,
                _iso(cooldown_until),
                run_id,
            ),
        )


def _optional_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _run_record(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        run_id=row["run_id"],
        target=row["target"],
        started_at=datetime.fromisoformat(row["started_at"]),
        outcome=row["outcome"],
        cooldown_until=_optional_time(row["cooldown_until"]),
        finished_at=_optional_time(row["finished_at"]),
        message=row["message"],
        unique_posts=row["unique_posts"],
        new_posts=row["new_posts"],
    )


def recent_runs(connection: sqlite3.Connection, limit: int = 50) -> tuple[RunRecord, ...]:
    """Run terbaru dulu. 50 sudah jauh melebihi kuota harian + masa cooldown."""
    rows = connection.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT ?", (limit,))
    return tuple(_run_record(row) for row in rows)


# --- Ringkasan per target (perintah `status`, docs/specs/0006) --------------------------


def target_stats(connection: sqlite3.Connection) -> tuple[TargetStats, ...]:
    """Jumlah postingan per `source_target`, postingan terbaru, dan kapan terakhir diambil."""
    rows = connection.execute(
        """
        SELECT source_target, COUNT(*) AS posts, MAX(created_at) AS newest_post_at,
               MAX(last_scraped_at) AS last_scraped_at
        FROM posts GROUP BY source_target ORDER BY source_target
        """
    )
    return tuple(
        TargetStats(
            target=row["source_target"],
            posts=row["posts"],
            newest_post_at=row["newest_post_at"],
            last_scraped_at=row["last_scraped_at"],
        )
        for row in rows
    )
