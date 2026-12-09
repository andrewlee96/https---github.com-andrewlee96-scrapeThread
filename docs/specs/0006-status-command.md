# 0006. Perintah `status` (Fase 9)

**Date**: 2026-12-09
**Status**: Accepted

## Summary

`uv run python -m scraper status` meringkas keadaan scraper **tanpa membuka browser**
dan tanpa menyentuh threads.com: apakah `run` boleh jalan sekarang (dan kenapa tidak),
beberapa run terakhir, jumlah postingan per target di database, dan peringatan yang
perlu diperhatikan. Tidak ada perubahan struktur database.

## Context

PLAN.md Fase 9 meminta cara cepat melihat "run terakhir, jumlah data, error, status
cooldown". Sebelumnya pengguna harus membuka log atau database sendiri. Datanya sudah
ada: tabel `runs` (spec 0003) dan tabel `posts` (spec 0002).

## Keputusan

| Hal | Keputusan |
|---|---|
| Modul | `scraper/status.py` baru, **murni** (teks dari data), cakupan tes 100%. `main.run_status` yang membaca database & settings lalu mencetak |
| "Boleh run sekarang?" | Memakai `guard.history_from_runs` + `guard.gate_reason` **yang sama persis** dengan `run`, jadi jawabannya tidak pernah berbeda dari yang akan dilakukan `run` |
| Riwayat | `storage.recent_runs` (50 run terbaru); `RunRecord` kini juga membawa `finished_at`, `message`, `unique_posts`, `new_posts` (bawaan `None`, gerbang tidak memakainya) |
| Jumlah yang ditampilkan | `--runs N`, bawaan 5, batas 1–50 (di luar itu `ConfigError`, kode keluar 1) |
| Isi database | `storage.target_stats`: per `source_target` jumlah postingan, `created_at` terbaru (ditampilkan dalam jam laptop), `last_scraped_at` terbaru |
| Database belum ada | Cetak petunjuk, kode keluar 0, **tidak** membuat file database (status hanya melihat) |
| Database ada | Dibuka lewat `storage.connect` seperti perintah lain (database versi lama ikut dimigrasi) |
| Kode keluar | 0 selama ringkasan berhasil dibuat, juga saat cooldown aktif (status bukan gerbang) |
| Bahasa | Indonesia, sama dengan pesan CLI lainnya |

## Peringatan (`status.status_warnings`)

Hanya dihitung dari run yang **ditampilkan** (`--runs`), supaya run lama tidak diungkit
terus-menerus.

| Kondisi | Arti / saran |
|---|---|
| Run **selesai** terakhir berakhir `danger` | Tanda bahaya; kalau ada checkpoint, selesaikan sendiri lewat `login`. Cooldown tampil di bagian atas |
| Run **selesai** terakhir berakhir `error` | Cek log dan `check --session` |
| Run `ok` dengan `unique_posts = 0` | Gejala Threads mengubah struktur datanya (PLAN.md Fase 9) |
| Baris `running` yang **bukan** run terbaru | Run tidak pernah selesai (sleep, terminal ditutup, crash) |

Run terbaru yang masih `running` hanya diberi label "belum selesai", bukan peringatan:
bisa jadi memang sedang berjalan di terminal lain. Run `interrupted` (Ctrl+C) juga bukan
peringatan.

## Contoh keluaran

```
Status scraper — 2026-12-09 15:02

Boleh run sekarang? ✅ Ya
  Cooldown:     tidak pernah ada
  Jam operasi:  mati (run manual)
  Kuota harian: mati (run manual); 0 run hari ini

Run terakhir (5 dari 8 tercatat, terbaru dulu):
  #8   2026-12-08 00:31  ✅ ok             search:bakery
       51 postingan unik, 49 baru · 2 menit
       search:bakery: batas postingan tercapai (51/50)
  ...

Database: 370 postingan dari 6 target
  search:bakery       49  postingan terbaru 2026-12-07 21:50 · diambil terakhir 2026-12-08 00:33
  ...

Tidak ada peringatan.
```

## Catatan

- `last_scraped_at` diperbarui setiap kali postingan terlihat lagi, juga oleh run target
  lain (`source_target` tidak berubah, spec 0002). Jadi "diambil terakhir" sebuah target
  bisa lebih baru dari run terakhir target itu sendiri.
- Tes: `tests/test_status.py` (fungsi murni, storage, CLI) dan
  `tests/test_safety_flow.py::test_status_reports_the_cooldown_after_a_login_wall`
  (setelah login wall, `status` menampilkan cooldown aktif tanpa menjalankan apa pun).
