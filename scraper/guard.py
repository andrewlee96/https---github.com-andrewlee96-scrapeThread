"""Penjaga keamanan: HANYA memutuskan, tidak pernah membuka browser/file.

Yang menjalankan keputusannya (berhenti, screenshot, cooldown, notifikasi) adalah
runner.py dan main.py. Isinya:
- tanda bahaya selama run (URL login/checkpoint, HTTP 401/403/429, data tidak muncul);
- kondisi berhenti normal per target;
- boleh mulai run atau tidak (cooldown, jam operasi, kuota harian). Spec: docs/specs/0003.
- target mana yang diproses dalam satu run, dan aturan berhenti `since`. Spec: docs/specs/0004.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Literal
from urllib.parse import urlparse

from scraper.settings import Limits, Safety

DANGER_PATH_PARTS = ("/login", "/challenge", "/checkpoint", "/suspended", "/accounts/disabled")
DANGER_STATUSES = {
    401: "HTTP 401: sesi login ditolak",
    403: "HTTP 403: akses ditolak",
    429: "HTTP 429: terlalu banyak permintaan (rate limit)",
}


def url_danger(url: str) -> str | None:
    """Halaman login/verifikasi muncul padahal seharusnya sudah login -> bahaya."""
    path = urlparse(url).path.lower()
    for part in DANGER_PATH_PARTS:
        if part in path:
            return f"Threads mengarahkan ke halaman '{part.strip('/')}' ({path})"
    return None


def status_danger(status: int) -> str | None:
    """Status HTTP dari respons GraphQL yang menandakan kita harus berhenti."""
    return DANGER_STATUSES.get(status)


@dataclass(frozen=True)
class Progress:
    posts: int  # jumlah postingan unik yang sudah didapat untuk target ini
    scrolls: int  # jumlah scroll yang sudah dilakukan
    minutes: float  # lama berjalan untuk target ini
    empty_scrolls: int  # scroll berturut-turut tanpa postingan baru
    has_next_page: bool  # menurut page_info terakhir
    caught_up: bool = False  # mode incremental: satu halaman penuh sudah ada di database
    responses: int = 0  # respons hasil pencarian yang tertangkap (urutan apa pun)
    failed_in_row: int = 0  # respons berturut-turut yang tidak terbaca / tanpa postingan
    past_since: bool = False  # satu halaman penuh lebih lama dari tanggal `since` target


def page_fully_known(post_ids: tuple[str, ...], known_before: frozenset[str]) -> bool:
    """Semua postingan di halaman ini sudah ada di database sebelum run? (halaman kosong: tidak)

    Ini aturan berhenti mode incremental (docs/specs/0001): bukan "postingan lama
    pertama", karena urutan Terbaru tidak mutlak.
    """
    return bool(post_ids) and all(post_id in known_before for post_id in post_ids)


def next_empty_scrolls(previous: int, new_posts: int, near_bottom: bool) -> int:
    """Hitung scroll "kosong" berturut-turut.

    Scroll hanya dianggap kosong jika tidak ada postingan baru DAN sudah dekat
    dasar halaman. Selama masih menggulir postingan yang sudah dimuat (halaman
    20 postingan bergambar bisa ±15.000 px), itu bukan tanda data habis.
    """
    if new_posts:
        return 0
    return previous + 1 if near_bottom else previous


def stop_reason(progress: Progress, limits: Limits) -> str | None:
    """Kondisi berhenti normal (bukan bahaya). None = boleh lanjut scroll."""
    if progress.posts >= limits.max_posts:
        return f"batas postingan tercapai ({progress.posts}/{limits.max_posts})"
    if progress.caught_up:
        return "satu halaman penuh sudah ada di database (sudah mengejar run sebelumnya)"
    if progress.past_since:
        return "satu halaman penuh berisi postingan sebelum tanggal 'since'"
    if not progress.has_next_page:
        return "Threads tidak punya halaman berikutnya"
    if progress.empty_scrolls >= limits.stop_after_empty_scrolls:
        return f"{progress.empty_scrolls} scroll berturut-turut tanpa postingan baru"
    if progress.scrolls >= limits.max_scrolls:
        return f"batas scroll tercapai ({progress.scrolls}/{limits.max_scrolls})"
    if progress.minutes >= limits.max_minutes:
        return f"batas waktu tercapai ({limits.max_minutes:g} menit)"
    return None


def next_failed_in_row(previous: int, readable_posts: int | None) -> int:
    """Hitung respons "gagal" berturut-turut.

    `readable_posts` None = respons tidak bisa dibaca (ParseError); 0 = terbaca tapi
    tanpa postingan. Keduanya gagal. Satu halaman berisi postingan mengembalikan ke 0.
    """
    return 0 if readable_posts else previous + 1


def health_danger(progress: Progress, max_failures: int, stopping: bool) -> str | None:
    """Tanda bahaya dari data yang (tidak) datang. None = sehat.

    `stopping`: run akan berhenti karena kondisi normal. Kalau saat itu belum ada
    satu pun respons pencarian yang tertangkap, data tidak muncul sama sekali.
    """
    if progress.failed_in_row >= max_failures:
        return (
            f"{progress.failed_in_row} respons berturut-turut tidak berisi postingan "
            "yang bisa dibaca"
        )
    if stopping and progress.responses == 0:
        return f"data tidak muncul sama sekali setelah {progress.scrolls} scroll"
    return None


# --- Boleh mulai run? (cooldown, jam operasi, kuota harian) ----------------------------

RunOutcome = Literal["running", "ok", "danger", "error", "interrupted"]


@dataclass(frozen=True)
class RunRecord:
    """Satu baris tabel `runs` (docs/specs/0003). Waktu selalu punya zona waktu."""

    run_id: int
    target: str
    started_at: datetime
    outcome: RunOutcome
    cooldown_until: datetime | None = None
    # Hanya untuk perintah `status` (Fase 9, docs/specs/0006); gerbang tidak memakainya.
    finished_at: datetime | None = None
    message: str | None = None
    unique_posts: int | None = None
    new_posts: int | None = None


@dataclass(frozen=True)
class RunHistory:
    cooldown_until: datetime | None  # cooldown paling akhir yang pernah dipasang
    runs_today: int  # run yang sudah dimulai hari ini (tanggal laptop), apa pun hasilnya


def history_from_runs(runs: Sequence[RunRecord], now: datetime) -> RunHistory:
    """Ringkas riwayat run. `now` harus punya zona waktu (zona waktu laptop)."""
    cooldowns = [run.cooldown_until for run in runs if run.cooldown_until is not None]
    today = now.date()
    runs_today = sum(1 for run in runs if run.started_at.astimezone(now.tzinfo).date() == today)
    return RunHistory(cooldown_until=max(cooldowns, default=None), runs_today=runs_today)


def describe_duration(delta: timedelta) -> str:
    """Fungsi murni: timedelta -> '25 jam 3 menit' (dibulatkan ke atas per menit)."""
    minutes = max(0, -(-int(delta.total_seconds()) // 60))
    hours, minutes = divmod(minutes, 60)
    return f"{hours} jam {minutes} menit" if hours else f"{minutes} menit"


def active_hours_reason(now: datetime, safety: Safety) -> str | None:
    """Di luar jam operasi? Dicek sebelum run DAN sebelum tiap target berikutnya.

    `safety.active_hours` None = jam operasi dimatikan (run manual), selalu boleh.
    """
    if safety.active_hours is None:
        return None
    start, end = int(safety.active_hours.low), int(safety.active_hours.high)
    if not start <= now.hour < end:
        return f"di luar jam operasi {start:02d}.00–{end:02d}.00 (sekarang {now:%H.%M})"
    return None


def gate_reason(now: datetime, history: RunHistory, safety: Safety) -> str | None:
    """Alasan run DITOLAK, atau None = boleh mulai. Urutan: cooldown, jam, kuota.

    Jam operasi dan kuota bisa dimatikan di settings.yaml (None); cooldown selalu berlaku.
    """
    if history.cooldown_until is not None and now < history.cooldown_until:
        until = history.cooldown_until.astimezone(now.tzinfo)
        return (
            f"masih cooldown setelah tanda bahaya, sampai {until:%Y-%m-%d %H:%M} "
            f"(sisa {describe_duration(until - now)})"
        )
    if outside := active_hours_reason(now, safety):
        return outside
    if safety.max_runs_per_day is not None and history.runs_today >= safety.max_runs_per_day:
        return (
            f"kuota harian habis ({history.runs_today}/{safety.max_runs_per_day} run hari ini); "
            "coba lagi besok"
        )
    return None


def pick_cooldown_until(now: datetime, rng: random.Random, safety: Safety) -> datetime:
    """Akhir cooldown acak dalam rentang `safety.cooldown_hours` (24–48 jam bawaan)."""
    hours = rng.uniform(safety.cooldown_hours.low, safety.cooldown_hours.high)
    return now + timedelta(hours=hours)


# --- Banyak target (Fase 7) ------------------------------------------------------------


def plan_targets[T](
    targets: Sequence[T], max_targets: int, rng: random.Random
) -> tuple[tuple[T, ...], tuple[T, ...]]:
    """Urutan acak, paling banyak `max_targets`. Mengembalikan (diproses, dilewati)."""
    shuffled = list(targets)
    rng.shuffle(shuffled)
    return tuple(shuffled[:max_targets]), tuple(shuffled[max_targets:])


def since_start(since: date, tz: tzinfo | None) -> datetime:
    """Tanggal `since` -> jam 00.00 pada zona waktu laptop."""
    return datetime.combine(since, time(0), tzinfo=tz)


def page_older_than(created_ats: Sequence[str], since: datetime) -> bool:
    """Semua postingan di halaman ini dibuat sebelum `since`? (halaman kosong: tidak)

    Sama seperti incremental: bukan "postingan lama pertama", karena urutan Terbaru
    tidak mutlak (docs/specs/0001). `created_ats` dalam ISO 8601 UTC (`...Z`).
    """
    return bool(created_ats) and all(
        datetime.fromisoformat(created_at) < since for created_at in created_ats
    )
