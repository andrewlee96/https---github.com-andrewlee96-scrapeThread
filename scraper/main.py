"""Perintah baris (CLI) proyek: `uv run python -m scraper <perintah>`.

`run --tag X` menjalankan satu tag, `run --search "kata kunci"` satu pencarian kata
kunci (docs/specs/0005); `run` tanpa keduanya menjalankan target di
config/targets.yaml (Fase 7, docs/specs/0004). Keduanya dijaga lapisan keamanan Fase 6
(docs/specs/0003): sebelum mulai dicek cooldown, jam operasi, dan kuota harian; tanda
bahaya memasang cooldown dan mengirim notifikasi. `status` (Fase 9, docs/specs/0006)
meringkas riwayat run, isi database, dan apakah `run` boleh jalan sekarang, tanpa browser.
"""

import argparse
import logging
import random
import sys
from collections.abc import Sequence
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import cast

from scraper.browser import read_page_title
from scraper.errors import ConfigError, GuardTripped, ScraperError
from scraper.guard import gate_reason, history_from_runs, pick_cooldown_until, plan_targets
from scraper.login import SessionState, run_login, run_session_check
from scraper.notify import notify
from scraper.parser import TagSort
from scraper.paths import DB_PATH, EXPORTS_DIR, LOGS_DIR, RAW_DIR
from scraper.runner import MultiRunResult, RunSummary, run_targets
from scraper.settings import (
    EXPORT_FORMATS,
    SUPPORTED_BROWSERS,
    BrowserName,
    ExportFormat,
    Settings,
    load_settings,
    parse_limit,
)
from scraper.status import DEFAULT_SHOWN_RUNS, MAX_SHOWN_RUNS, status_report
from scraper.storage import (
    ImportResult,
    connect,
    count_posts,
    fetch_for_export,
    finish_run,
    import_run_dir,
    recent_runs,
    start_run,
    target_stats,
    write_export,
)
from scraper.targets import (
    Job,
    SearchTarget,
    TagTarget,
    Target,
    limits_for,
    load_targets,
    make_job,
    normalize_tag,
    validate_query,
)

DEFAULT_CHECK_URL = "https://www.threads.com/"
log = logging.getLogger("scraper.main")


def now_local() -> datetime:
    """Waktu sekarang dengan zona waktu laptop (diganti di tes)."""
    return datetime.now().astimezone()


def _add_browser_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--browser",
        choices=SUPPORTED_BROWSERS,
        default=None,
        help="timpa pilihan browser di config/settings.yaml untuk sekali jalan ini",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scraper",
        description="Threads scraper lokal yang pelan dan aman (lihat PLAN.md).",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser(
        "check",
        help="Pastikan browser bisa dibuka: buka satu halaman, tampilkan judulnya.",
    )
    check.add_argument("--url", default=DEFAULT_CHECK_URL, help="halaman yang dibuka")
    check.add_argument(
        "--session",
        action="store_true",
        help="pakai profil scraper (browser_profile/) dan periksa apakah masih login",
    )
    _add_browser_option(check)

    login = commands.add_parser(
        "login",
        help="Login manual SATU KALI dengan akun cadangan; sesi disimpan di browser_profile/.",
    )
    _add_browser_option(login)

    run = commands.add_parser(
        "run",
        help="Scrape pelan-pelan: satu tag (--tag), satu kata kunci (--search), "
        "atau semua target di config/targets.yaml.",
    )
    run.add_argument(
        "--tag", default=None, help="nama tag, mis. foodthreads (kosong = config/targets.yaml)"
    )
    run.add_argument(
        "--search",
        default=None,
        help='kata kunci, mis. "salt bread", dipakai persis seperti diketik',
    )
    run.add_argument(
        "--sort",
        choices=("recent", "top"),
        default=None,
        help="hanya bersama --tag/--search: recent = tab Terbaru (bawaan), top = tab Teratas",
    )
    run.add_argument(
        "--since",
        type=date.fromisoformat,
        default=None,
        help="hanya bersama --tag/--search: berhenti saat satu halaman penuh lebih lama dari "
        "tanggal ini (YYYY-MM-DD)",
    )
    run.add_argument(
        "--limit",
        type=int,
        default=None,
        help="timpa max_posts (settings.yaml & targets.yaml) untuk sekali jalan ini",
    )
    run.add_argument(
        "--full",
        action="store_true",
        help="matikan mode incremental (jangan berhenti saat bertemu data lama)",
    )
    run.add_argument(
        "--export",
        choices=(*EXPORT_FORMATS, "none"),
        default=None,
        help="export otomatis setelah run selesai normal (timpa auto_export di "
        "settings.yaml); none = jangan export",
    )
    _add_browser_option(run)

    import_raw = commands.add_parser(
        "import-raw",
        help="Masukkan data mentah lama (data/raw/<folder>) ke database. Tanpa membuka browser.",
    )
    import_raw.add_argument(
        "folders",
        nargs="*",
        type=Path,
        help="folder run di data/raw/ (kosong = semua folder)",
    )

    export = commands.add_parser(
        "export",
        help="Export isi database ke CSV/JSON di data/exports/. Tanpa membuka browser.",
    )
    export.add_argument("--format", choices=("csv", "json"), default="csv")
    export.add_argument("--tag", default=None, help="hanya tag ini (kosong = semua)")
    export.add_argument("--search", default=None, help="hanya kata kunci ini (kosong = semua)")
    export.add_argument("--output", type=Path, default=None, help="lokasi file hasil")

    status = commands.add_parser(
        "status",
        help="Ringkasan: boleh run sekarang? (cooldown, jam, kuota), run terakhir, isi "
        "database, peringatan. Tanpa membuka browser.",
    )
    status.add_argument(
        "--runs",
        type=int,
        default=DEFAULT_SHOWN_RUNS,
        help=f"jumlah run terakhir yang ditampilkan (1–{MAX_SHOWN_RUNS}, "
        f"bawaan {DEFAULT_SHOWN_RUNS})",
    )
    return parser


def runs_option(shown: int) -> int:
    """Fungsi murni: `status --runs` harus 1 sampai MAX_SHOWN_RUNS."""
    if not 1 <= shown <= MAX_SHOWN_RUNS:
        raise ConfigError(f"--runs harus antara 1 dan {MAX_SHOWN_RUNS} (diberikan: {shown}).")
    return shown


def limit_option(limit: int | None) -> int | None:
    """Fungsi murni: --limit divalidasi sama seperti max_posts di settings.yaml."""
    return None if limit is None else int(parse_limit(limit, 0, "max_posts"))


def single_tag_target(raw_tag: str, sort: TagSort | None, since: date | None) -> TagTarget:
    """Fungsi murni: target dari opsi `run --tag`."""
    return TagTarget(tag=normalize_tag(raw_tag), sort=sort or "recent", since=since)


def single_search_target(query: str, sort: TagSort | None, since: date | None) -> SearchTarget:
    """Fungsi murni: target dari opsi `run --search`, kata kunci persis."""
    return SearchTarget(query=validate_query(query), sort=sort or "recent", since=since)


def only_one_target_option(tag: str | None, search: str | None) -> None:
    """Fungsi murni: `--tag` dan `--search` tidak boleh dipakai bersamaan."""
    if tag is not None and search is not None:
        raise ConfigError("Pilih salah satu: --tag atau --search, tidak keduanya sekaligus.")


def option_target(
    tag: str | None, search: str | None, sort: TagSort | None, since: date | None
) -> Target | None:
    """Fungsi murni: target dari `--tag`/`--search`; None = pakai targets.yaml."""
    only_one_target_option(tag, search)
    if tag is not None:
        return single_tag_target(tag, sort, since)
    if search is not None:
        return single_search_target(search, sort, since)
    if sort is not None or since is not None:
        raise ConfigError(
            "--sort dan --since hanya bersama --tag atau --search; untuk targets.yaml isi "
            "'sort:'/'since:' di file itu."
        )
    return None


def export_choice(option: str | None, configured: ExportFormat | None) -> ExportFormat | None:
    """Fungsi murni: --export (sekali jalan) menang atas auto_export di settings.yaml."""
    if option is None:
        return configured
    return None if option == "none" else cast(ExportFormat, option)


def run_exports(
    result: MultiRunResult, jobs: Sequence[Job]
) -> tuple[tuple[Target, tuple[str, ...]], ...]:
    """Fungsi murni: (target, post_id yang terlihat di run ini) per target, urut sesuai run.

    Target yang sama dua kali (mis. Terbaru + Teratas) digabung jadi satu, tanpa post_id dobel.
    """
    target_by_name = {job.target.name: job.target for job in jobs}
    merged: dict[str, dict[str, None]] = {}
    for summary in result.summaries:
        ids = merged.setdefault(summary.target, {})
        ids.update(dict.fromkeys(summary.post_ids))
    return tuple((target_by_name[name], tuple(ids)) for name, ids in merged.items())


def plan_jobs(
    targets: Sequence[Target],
    settings: Settings,
    limit: int | None,
    rng: random.Random,
) -> tuple[tuple[Job, ...], tuple[str, ...]]:
    """Fungsi murni: urutan acak, paling banyak max_targets_per_run. -> (jobs, dilewati)."""
    chosen, skipped = plan_targets(targets, settings.safety.max_targets_per_run, rng)
    jobs = tuple(make_job(target, limits_for(target, settings), limit) for target in chosen)
    return jobs, tuple(target.name for target in skipped)


def run_label(jobs: Sequence[Job]) -> str:
    """Fungsi murni: isi kolom runs.target, mis. 'tag:foodthreads,search:salt bread'."""
    return ",".join(job.target.name for job in jobs)


def describe_result(result: MultiRunResult, skipped: Sequence[str]) -> str:
    """Fungsi murni: ringkasan semua target dalam satu run."""
    lines = [describe_run(summary) for summary in result.summaries]
    if len(result.summaries) > 1:
        lines.append(
            f"Total: {sum(s.unique_posts for s in result.summaries)} postingan dari "
            f"{len(result.summaries)} target, {sum(s.new_in_db for s in result.summaries)} baru."
        )
    if result.stopped_early:
        lines.append(
            f"⏸  Berhenti lebih awal ({result.stopped_early}). "
            f"Belum diproses: {', '.join(result.not_run)}"
        )
    if skipped:
        lines.append(
            f"ℹ️  Tidak diproses run ini (melebihi safety.max_targets_per_run): {', '.join(skipped)}"
        )
    return "\n".join(lines)


def result_message(result: MultiRunResult) -> str:
    """Fungsi murni: isi kolom runs.message untuk run yang selesai normal."""
    parts = [f"{summary.target}: {summary.stop_reason}" for summary in result.summaries]
    if result.stopped_early:
        parts.append(f"berhenti lebih awal: {result.stopped_early}")
    return "; ".join(parts)


def describe_run(summary: RunSummary) -> str:
    """Fungsi murni: ringkasan run untuk pengguna."""
    lines = [
        f"✅ Selesai {summary.target}: {summary.unique_posts} postingan unik dari "
        f"{summary.pages_saved} halaman, {summary.scrolls} scroll, {summary.minutes:g} menit.",
        f"   Database: {summary.new_in_db} postingan baru, {summary.updated_in_db} diperbarui.",
        f"   Berhenti karena: {summary.stop_reason}",
        f"   Data mentah: {summary.run_dir}",
    ]
    return "\n".join(lines)


def export_path(slug: str | None, fmt: ExportFormat, now: datetime, from_run: bool = False) -> Path:
    """Fungsi murni: data/exports/posts_foodthreads_2026-12-02T1300.csv.

    `slug` dari target (`foodthreads`, `search-salt_bread`); None = semua target.
    `from_run`: export otomatis berisi hasil satu run saja -> akhiran `_run`.
    """
    name = slug or "semua"
    suffix = "_run" if from_run else ""
    return EXPORTS_DIR / f"posts_{name}_{now.strftime('%Y-%m-%dT%H%M')}{suffix}.{fmt}"


def describe_import(folder: Path, result: ImportResult) -> str:
    """Fungsi murni: ringkasan impor satu folder."""
    line = (
        f"{folder.name}: {result.pages} halaman -> {result.inserted} baru, "
        f"{result.updated} sudah ada"
    )
    if result.unreadable_pages:
        line += f", {result.unreadable_pages} halaman tidak terbaca"
    return line


def run_import(folders: Sequence[Path]) -> int:
    targets = sorted(folders) if folders else sorted(p for p in RAW_DIR.glob("*_*") if p.is_dir())
    if not targets:
        print(f"Tidak ada folder run di {RAW_DIR}.")
        return 1
    with closing(connect()) as connection:
        for folder in targets:
            try:
                print(describe_import(folder, import_run_dir(connection, folder)))
            except ValueError as error:
                print(f"Dilewati {folder}: {error}")
        print(f"Total di database: {count_posts(connection)} postingan.")
    return 0


def export_target(fmt: ExportFormat, target: Target | None, output: Path | None = None) -> int:
    """Tulis isi database (satu target atau semua) ke file. -> jumlah baris (0 = tidak ditulis)."""
    name = target.name if target else None
    with closing(connect()) as connection:
        rows = fetch_for_export(connection, name)
    if not rows:
        print(f"Database kosong untuk {name or 'semua target'}; tidak ada yang di-export.")
        return 0
    slug = target.slug if target else None
    path = write_export(rows, output or export_path(slug, fmt, datetime.now()), fmt)
    print(f"✅ {len(rows)} postingan di-export ke {path}")
    return len(rows)


def run_export(
    fmt: ExportFormat, raw_tag: str | None, raw_search: str | None, output: Path | None
) -> int:
    only_one_target_option(raw_tag, raw_search)
    target: Target | None = None
    if raw_tag:
        target = TagTarget(normalize_tag(raw_tag))
    elif raw_search is not None:
        target = SearchTarget(validate_query(raw_search))
    return 0 if export_target(fmt, target, output) else 1


def export_run_target(fmt: ExportFormat, target: Target, post_ids: Sequence[str]) -> int:
    """Tulis postingan yang terlihat di run ini untuk satu target. -> jumlah baris."""
    with closing(connect()) as connection:
        rows = fetch_for_export(connection, post_ids=post_ids)
    if not rows:
        print(f"{target.name}: tidak ada postingan di run ini; tidak ada yang di-export.")
        return 0
    path = write_export(rows, export_path(target.slug, fmt, datetime.now(), from_run=True), fmt)
    print(f"✅ {target.name}: {len(rows)} postingan dari run ini di-export ke {path}")
    return len(rows)


def auto_export(fmt: ExportFormat, per_target: Sequence[tuple[Target, Sequence[str]]]) -> int:
    """Export otomatis setelah run: satu file per target, hanya hasil run ini.

    Gagal menulis -> 1, data tetap aman di database.
    """
    print(f"Export otomatis ({fmt}, hanya hasil run ini):")
    try:
        for target, post_ids in per_target:
            export_run_target(fmt, target, post_ids)
    except OSError as error:
        log.error("Export otomatis gagal: %s", error)
        print(
            f"⚠️  Export otomatis gagal: {error}\n"
            "   Data tetap aman di database; jalankan `uv run python -m scraper export` manual.",
            file=sys.stderr,
        )
        return 1
    return 0


def setup_logging(command: str) -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / f"{command}_{datetime.now().strftime('%Y-%m-%dT%H%M%S')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()],
    )
    return log_file


def describe_session(state: SessionState) -> str:
    """Fungsi murni: status sesi -> pesan untuk pengguna."""
    if state.logged_in:
        return "✅ Sedang login. Sesi tersimpan di browser_profile/ dan akan dipakai ulang."
    names = ", ".join(state.cookie_names) or "(tidak ada)"
    return (
        "❌ Belum login. Jalankan `uv run python -m scraper login`.\n"
        f"   Cookie Threads yang ada (nama saja): {names}"
    )


def run_check(browser: BrowserName, url: str) -> int:
    print(f"Membuka {url} di {browser} (profil sementara, tanpa login) ...", flush=True)
    title = read_page_title(browser, url)
    print(f"Berhasil. Judul halaman: {title!r}")
    return 0


def describe_cooldown(until: datetime) -> str:
    """Fungsi murni: pesan tambahan setelah tanda bahaya."""
    return (
        f"   Cooldown otomatis sampai {until:%Y-%m-%d %H:%M}; "
        "`run` menolak jalan sampai saat itu.\n"
        "   Kalau Threads meminta verifikasi (checkpoint), selesaikan sendiri lewat "
        "`uv run python -m scraper login`."
    )


def run_guarded(
    settings: Settings,
    browser: BrowserName,
    jobs: tuple[Job, ...],
    skipped: tuple[str, ...],
    incremental: bool,
    export: ExportFormat | None = None,
) -> int:
    """`run` di balik lapisan keamanan. Keputusan dari guard.py, tindakan di sini.

    Satu pemanggilan = satu baris di tabel `runs` = satu jatah kuota harian, berapa pun
    jumlah targetnya.
    """
    log_file = setup_logging("run")
    label = run_label(jobs)
    with closing(connect()) as connection:
        started = now_local()
        refusal = gate_reason(
            started, history_from_runs(recent_runs(connection), started), settings.safety
        )
        if refusal:
            log.warning("Run %s ditolak: %s", label, refusal)
            print(f"⛔ Run ditolak: {refusal}.", file=sys.stderr)
            return 1
        if skipped:
            log.info("Melebihi max_targets_per_run, tidak diproses: %s", ", ".join(skipped))
        log.info("Urutan target run ini: %s", label)
        run_id = start_run(connection, label, started)
        try:
            result = run_targets(settings, browser, jobs, incremental=incremental)
        except GuardTripped as error:
            until = pick_cooldown_until(now_local(), random.Random(), settings.safety)
            finish_run(connection, run_id, now_local(), "danger", str(error), cooldown_until=until)
            log.error("Cooldown dipasang sampai %s", until.isoformat(timespec="minutes"))
            notify(
                f"BAHAYA: run dihentikan. Cooldown sampai {until:%d/%m %H:%M}. Lihat log.",
                danger=True,
            )
            raise GuardTripped(f"{error}\n{describe_cooldown(until)}") from error
        except KeyboardInterrupt:
            finish_run(connection, run_id, now_local(), "interrupted", "dibatalkan pengguna")
            raise
        except Exception as error:
            finish_run(connection, run_id, now_local(), "error", f"{type(error).__name__}: {error}")
            notify(f"Run gagal: {error}")
            raise
        posts = sum(summary.unique_posts for summary in result.summaries)
        new = sum(summary.new_in_db for summary in result.summaries)
        finish_run(
            connection,
            run_id,
            now_local(),
            "ok",
            result_message(result),
            unique_posts=posts,
            new_posts=new,
        )
    notify(f"Selesai {len(result.summaries)} target: {posts} postingan, {new} baru.")
    print(describe_result(result, skipped))
    print(f"   Log: {log_file}")
    if export and result.summaries:
        return auto_export(export, run_exports(result, jobs))
    return 0


def run_status(shown: int, db_path: Path = DB_PATH) -> int:
    """`status`: hanya membaca database dan settings.yaml; tidak membuka browser.

    Database yang belum ada TIDAK dibuat (status hanya melihat, tidak mengubah apa pun).
    """
    shown = runs_option(shown)
    settings = load_settings()
    if not db_path.exists():
        print(
            f"Belum ada database ({db_path}): belum pernah ada run.\n"
            "Mulai dengan `uv run python -m scraper run --tag foodthreads --limit 10`."
        )
        return 0
    with closing(connect(db_path)) as connection:
        runs = recent_runs(connection, limit=MAX_SHOWN_RUNS)
        stats = target_stats(connection)
    print(status_report(now_local(), runs, stats, settings.safety, shown))
    return 0


def report_session(state: SessionState) -> int:
    print(describe_session(state))
    return 0 if state.logged_in else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "import-raw":
            return run_import(args.folders)
        if args.command == "export":
            return run_export(args.format, args.tag, args.search, args.output)
        if args.command == "status":
            return run_status(args.runs)
        settings = load_settings()
        browser: BrowserName = args.browser or settings.browser
        if args.command == "run":
            limit = limit_option(args.limit)
            target = option_target(args.tag, args.search, args.sort, args.since)
            if target is not None:
                jobs, skipped = (make_job(target, limits_for(target, settings), limit),), ()
            else:
                jobs, skipped = plan_jobs(load_targets(), settings, limit, random.Random())
            return run_guarded(
                settings,
                browser,
                jobs,
                skipped,
                incremental=not args.full,
                export=export_choice(args.export, settings.auto_export),
            )
        if args.command == "check" and args.session:
            print(f"Memeriksa sesi login di {browser} (profil scraper) ...", flush=True)
            return report_session(run_session_check(browser))
        if args.command == "check":
            return run_check(browser, args.url)
        if args.command == "login":
            print(f"Membuka halaman login di {browser} (profil scraper) ...", flush=True)
            return report_session(run_login(browser))
    except ScraperError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nDibatalkan.", file=sys.stderr)
        return 130
    return 2
