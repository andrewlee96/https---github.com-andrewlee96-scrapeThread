"""Ringkasan perintah `status` (Fase 9, docs/specs/0006).

Fungsi murni: menerima riwayat run, ringkasan database, waktu sekarang, dan pengaturan
keamanan; mengembalikan teks. Tidak membuka file, database, atau browser. Yang membaca
database dan mencetak adalah `main.run_status`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo

from scraper.guard import (
    RunOutcome,
    RunRecord,
    describe_duration,
    gate_reason,
    history_from_runs,
)
from scraper.settings import Safety

DEFAULT_SHOWN_RUNS = 5
MAX_SHOWN_RUNS = 50  # sama dengan jumlah run yang dibaca `storage.recent_runs`

OUTCOME_LABELS: dict[RunOutcome, str] = {
    "ok": "✅ ok",
    "danger": "🛑 bahaya",
    "error": "❌ error",
    "interrupted": "⏹  dibatalkan",
    "running": "⏳ belum selesai",
}


@dataclass(frozen=True)
class TargetStats:
    """Ringkasan postingan satu `source_target` di database."""

    target: str  # mis. 'tag:foodthreads', 'search:salt bread'
    posts: int
    newest_post_at: str  # `created_at` paling baru, ISO 8601 UTC (`...Z`)
    last_scraped_at: str  # `last_scraped_at` paling baru, ISO 8601 (jam laptop)


def local_time(text: str, tz: tzinfo | None) -> str:
    """Fungsi murni: waktu ISO -> 'YYYY-MM-DD HH:MM' di zona waktu laptop.

    Waktu tanpa zona (mis. `last_scraped_at`) sudah jam laptop, jadi tidak diubah.
    """
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is not None:
        moment = moment.astimezone(tz)
    return f"{moment:%Y-%m-%d %H:%M}"


def describe_gate(now: datetime, runs: Sequence[RunRecord], safety: Safety) -> str:
    """Boleh `run` sekarang? Memakai `gate_reason` yang sama persis dengan `run`."""
    history = history_from_runs(runs, now)
    refusal = gate_reason(now, history, safety)
    verdict = f"⛔ Tidak: {refusal}" if refusal else "✅ Ya"

    if history.cooldown_until is None:
        cooldown = "tidak pernah ada"
    elif now < history.cooldown_until:
        until = history.cooldown_until.astimezone(now.tzinfo)
        cooldown = f"AKTIF sampai {until:%Y-%m-%d %H:%M} (sisa {describe_duration(until - now)})"
    else:
        until = history.cooldown_until.astimezone(now.tzinfo)
        cooldown = f"tidak aktif (terakhir selesai {until:%Y-%m-%d %H:%M})"

    if safety.active_hours is None:
        hours = "mati (run manual)"
    else:
        start, end = int(safety.active_hours.low), int(safety.active_hours.high)
        hours = f"{start:02d}.00–{end:02d}.00"

    if safety.max_runs_per_day is None:
        quota = f"mati (run manual); {history.runs_today} run hari ini"
    else:
        quota = f"{history.runs_today}/{safety.max_runs_per_day} run hari ini"

    return "\n".join(
        (
            f"Boleh run sekarang? {verdict}",
            f"  Cooldown:     {cooldown}",
            f"  Jam operasi:  {hours}",
            f"  Kuota harian: {quota}",
        )
    )


def describe_run_record(run: RunRecord, tz: tzinfo | None) -> str:
    """Fungsi murni: satu run -> dua atau tiga baris."""
    started = run.started_at.astimezone(tz)
    lines = [
        f"  #{run.run_id:<3} {started:%Y-%m-%d %H:%M}  {OUTCOME_LABELS[run.outcome]:<16} "
        f"{run.target}"
    ]
    details: list[str] = []
    if run.unique_posts is not None:
        details.append(f"{run.unique_posts} postingan unik, {run.new_posts or 0} baru")
    if run.finished_at is not None:
        details.append(describe_duration(run.finished_at - run.started_at))
    if details:
        lines.append("       " + " · ".join(details))
    if run.message:
        lines.append(f"       {run.message}")
    return "\n".join(lines)


def describe_runs(runs: Sequence[RunRecord], shown: int, tz: tzinfo | None) -> str:
    """Fungsi murni: `shown` run terbaru (`runs` sudah urut terbaru dulu)."""
    if not runs:
        return "Run terakhir: belum ada run yang tercatat."
    picked = runs[:shown]
    header = f"Run terakhir ({len(picked)} dari {len(runs)} tercatat, terbaru dulu):"
    return "\n".join((header, *(describe_run_record(run, tz) for run in picked)))


def describe_targets(stats: Sequence[TargetStats], tz: tzinfo | None) -> str:
    """Fungsi murni: jumlah postingan per target di database."""
    total = sum(item.posts for item in stats)
    if not stats:
        return "Database: 0 postingan (belum ada data)."
    width = max(len(item.target) for item in stats)
    digits = len(str(max(item.posts for item in stats)))
    lines = [f"Database: {total} postingan dari {len(stats)} target"]
    lines.extend(
        f"  {item.target:<{width}}  {item.posts:>{digits}}  "
        f"postingan terbaru {local_time(item.newest_post_at, tz)} · "
        f"diambil terakhir {local_time(item.last_scraped_at, tz)}"
        for item in stats
    )
    return "\n".join(lines)


def status_warnings(runs: Sequence[RunRecord]) -> tuple[str, ...]:
    """Fungsi murni: hal yang perlu diperhatikan pengguna. `runs` = run yang ditampilkan,
    urut terbaru dulu (run lama di luar tampilan tidak diungkit lagi).

    - Run terakhir yang selesai berakhir bahaya / error.
    - Run `ok` tanpa satu pun postingan: gejala Threads mengubah struktur datanya.
    - Run `running` yang bukan run terbaru: tidak pernah selesai (sleep, crash, terminal
      ditutup). Run terbaru yang masih `running` bisa jadi memang sedang berjalan.
    """
    warnings: list[str] = []
    finished = [run for run in runs if run.outcome != "running"]
    if finished and finished[0].outcome == "danger":
        last = finished[0]
        warnings.append(
            f"Run #{last.run_id} berhenti karena tanda bahaya: {last.message}. Kalau Threads "
            "meminta verifikasi, selesaikan sendiri lewat `uv run python -m scraper login`."
        )
    elif finished and finished[0].outcome == "error":
        last = finished[0]
        warnings.append(
            f"Run #{last.run_id} gagal: {last.message}. Cek log di logs/ dan jalankan "
            "`uv run python -m scraper check --session`."
        )
    warnings.extend(
        f"Run #{run.run_id} selesai tanpa satu pun postingan: mungkin Threads mengubah "
        "struktur datanya (lihat PLAN.md Fase 9)."
        for run in runs
        if run.outcome == "ok" and run.unique_posts == 0
    )
    warnings.extend(
        f"Run #{run.run_id} tercatat mulai tetapi tidak pernah selesai "
        "(laptop sleep, terminal ditutup, atau crash). Lihat log-nya di logs/."
        for run in runs[1:]
        if run.outcome == "running"
    )
    return tuple(warnings)


def status_report(
    now: datetime,
    runs: Sequence[RunRecord],
    stats: Sequence[TargetStats],
    safety: Safety,
    shown: int = DEFAULT_SHOWN_RUNS,
) -> str:
    """Fungsi murni: seluruh teks `status`. `now` harus punya zona waktu (jam laptop)."""
    warnings = status_warnings(runs[:shown])
    warning_text = (
        "\n".join(("⚠️  Perlu diperhatikan:", *(f"  - {text}" for text in warnings)))
        if warnings
        else "Tidak ada peringatan."
    )
    return "\n\n".join(
        (
            f"Status scraper — {now:%Y-%m-%d %H:%M}",
            describe_gate(now, runs, safety),
            describe_runs(runs, shown, now.tzinfo),
            describe_targets(stats, now.tzinfo),
            warning_text,
        )
    )
