# 0004 — Banyak target lewat `config/targets.yaml`

Status: **dipakai sejak Fase 7** (2026-12-02), jenis target **tag** saja.
Kode: `scraper/targets.py` (baca & validasi, murni), `scraper/guard.py`
(`plan_targets`, `active_hours_reason`, `since_start`, `page_older_than`),
`scraper/runner.py` (`run_targets`), `scraper/main.py` (`plan_jobs`, `run_guarded`).

## Perintah

```bash
uv run python -m scraper run                      # semua target aktif di config/targets.yaml
uv run python -m scraper run --limit 10           # sama, max_posts 10 untuk SEMUA target
uv run python -m scraper run --tag foodthreads [--sort top] [--since 2026-11-01]   # satu tag
```

`--sort` dan `--since` hanya bersama `--tag` (untuk file, isi di file).

## Format file

```yaml
targets:
  - type: tag            # wajib; saat ini hanya 'tag'
    tag: foodthreads     # wajib; '#' dan huruf besar dinormalisasi
    sort: recent         # recent (bawaan) | top
    max_posts: 30        # opsional, angka > 0 (tanpa batas atas); kosong = limits.tag.max_posts
    since: 2026-11-01    # opsional, YYYY-MM-DD
    enabled: true        # opsional; false = dilewati tanpa dihapus
```

Validasi (`ConfigError` dengan posisi, mis. `targets[1].tag`): kolom tidak dikenal
ditolak (menangkap salah ketik seperti `max_post`), minimal satu target aktif,
pasangan `(tag, sort)` tidak boleh ganda. `type: profile` / `post` ditolak dengan
pesan "belum didukung": friendly name & bentuk respons GraphQL-nya belum
dieksplorasi (harus dilakukan manusia di Brave pribadi, seperti Fase 2; skrip/AI
tidak boleh membuka threads.com di luar scraper).

## Batas per target

`max_posts` = `--limit` (jika ada) > `max_posts` target > `limits.tag.max_posts`.
Batas lain (`max_scrolls`, `max_minutes`, `stop_after_empty_scrolls`) dari
`limits.tag` (`targets.make_job`). Bagian `limits.profile` ditambahkan bersama
jenis `profile`.

## Satu run

1. `main.plan_jobs`: target aktif diacak, diambil paling banyak
   `safety.max_targets_per_run` (bawaan 5); sisanya dicatat sebagai "tidak diproses".
2. Gerbang Fase 6 (spec 0003) **sekali** untuk seluruh run. Satu run = satu baris
   `runs` = satu jatah kuota harian. `runs.target` berisi daftar target dalam urutan
   jalan, dipisah koma (`tag:a,tag:b`); `unique_posts`/`new_posts` dijumlahkan;
   `message` = alasan berhenti tiap target.
3. `runner.run_targets`: browser dibuka **sekali**, login dicek sekali, lalu tiap
   target berurutan di tab yang sama. Mulai target kedua: jeda acak
   `delays.between_targets_seconds` (bawaan 60–180 detik, browser tetap terbuka)
   → cek jam operasi lagi; jika sudah di luar jam, run **berhenti normal** (bukan
   bahaya, tanpa cooldown) dan sisa target dilaporkan "belum diproses".
4. Sebelum target berikutnya dibuka, status HTTP yang datang selama jeda tetap
   diperiksa (tanda bahaya), lalu sisa respons target sebelumnya dibuang.
5. Tanda bahaya di target mana pun → seluruh run berhenti, cooldown (spec 0003).
   Error lain → seluruh run berhenti (`outcome = error`).

## Aturan berhenti `since`

- `since` = jam 00.00 tanggal itu pada zona waktu laptop.
- Berhenti jika **satu halaman penuh** (≥1 postingan) dibuat sebelum `since`
  (`guard.page_older_than`), bukan pada postingan lama pertama, karena urutan
  Terbaru tidak mutlak (spec 0001). Halaman itu tetap disimpan.
- Urutan pengecekan di `stop_reason`: batas postingan → incremental (`caught_up`)
  → `since` → `has_next_page` → scroll kosong → batas scroll → batas waktu.
- Untuk `sort: top` urutannya bukan kronologis, jadi `since` hanya perkiraan kasar.

## Diuji

`tests/test_targets.py` (format & validasi), `tests/test_guard_safety.py`
(`plan_targets`, `since`), `tests/test_safety_flow.py` (run tanpa `--tag`: satu
jatah kuota, `--limit` menimpa, batas target per run, jam operasi habis di tengah).
`run_targets` sendiri dicoba dengan browser palsu yang memutar ulang fixture (di
luar test suite, sesuai aturan "jangan mock Playwright dalam-dalam"): dua target
dalam satu sesi, jeda ≥60 detik, berhenti incremental & `since` benar.
