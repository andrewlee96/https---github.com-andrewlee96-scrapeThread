# 0002 — Database SQLite, mode incremental, dan export

Status: **dipakai sejak Fase 5** (2026-12-02).
Kode: `scraper/parser.py` (`Post`, `parse_search_page`), `scraper/storage.py`,
`scraper/guard.py` (`page_fully_known`), `scraper/runner.py`.

## Alur data

```
respons GraphQL ──parse_body──▶ JSON ──parse_search_page──▶ Post (frozen) ──upsert_posts──▶ data/threads.db
       │                                                                                         │
       └──save_raw_page──▶ data/raw/<waktu>_<target>/page_NNN.json            export ◀────────────┘
                              (bisa diimpor ulang: `import-raw`)              data/exports/*.csv|json
```

Data mentah **tetap disimpan**: kalau parser diperbaiki/ditambah kolom, cukup
`import-raw` ulang tanpa membuka Threads lagi.

## Tabel `posts` (dibuat di `PRAGMA user_version = 1`)

> Sejak Fase 6 database ada di **versi 2**: tabel tambahan `runs` (riwayat run,
> kuota harian, cooldown) — lihat [0003](0003-safety-layer.md). Tabel `posts` tidak berubah.

| Kolom | Tipe | Isi |
|---|---|---|
| `post_id` | TEXT **PRIMARY KEY** | `post.pk` (string, terlalu panjang untuk aman sebagai angka di Excel) |
| `code`, `url` | TEXT | kode pendek & permalink |
| `author_username`, `author_id` | TEXT | |
| `text` | TEXT | caption; `""` untuk quote tanpa teks |
| `created_at` | TEXT | ISO 8601 **UTC** (`...Z`) |
| `like_count` | INTEGER NULL | NULL jika disembunyikan pemilik |
| `reply_count`, `repost_count`, `quote_count` | INTEGER NULL | |
| `media_type` | INTEGER | 1 foto, 2 video, 8 carousel, 19 teks |
| `media_urls` | TEXT | JSON array; video diutamakan, lalu gambar terbesar; 1 URL per item carousel. **Kedaluwarsa** |
| `is_reply`, `parent_post_id` | INTEGER, TEXT | |
| `quoted_post_id` | TEXT NULL | `share_info.quoted_post.pk` |
| `source_target` | TEXT | target **pertama** yang menemukan postingan, mis. `tag:foodthreads` |
| `first_scraped_at`, `last_scraped_at` | TEXT | waktu lokal pertama/terakhir terlihat |

Indeks: `(source_target, created_at)`.

### Aturan upsert

- Postingan baru → `INSERT`.
- Sudah ada → perbarui `text`, `like_count`, `reply_count`, `repost_count`,
  `quote_count`, `media_urls`, `last_scraped_at`; `first_scraped_at` dan
  `source_target` **tidak** berubah.
- Duplikat di dalam satu batch digabung lebih dulu.
- Riwayat angka like dari waktu ke waktu **belum** disimpan (hanya nilai
  terbaru). Kalau nanti dibutuhkan: tabel `post_stats(post_id, scraped_at, like_count, ...)`.

## Mode incremental

- Sebelum upsert, scraper mengecek `post_id` mana yang **sudah ada sebelum run**.
- Jika **satu halaman penuh** (≥1 postingan) sudah ada semua → `caught_up`, run
  berhenti dengan alasan "satu halaman penuh sudah ada di database".
- Bukan "berhenti di postingan lama pertama", karena urutan Terbaru tidak mutlak
  (spec 0001).
- `run --full` mematikan aturan ini (mis. untuk memperbarui angka like).

## Export

- `uv run python -m scraper export [--format csv|json] [--tag X] [--output path]`
- Bawaan: `data/exports/posts_<tag|semua>_<YYYY-MM-DDTHHMM>.csv`, terbaru dulu.
- CSV memakai **UTF-8 dengan BOM** agar emoji & huruf non-ASCII tampil benar di
  Excel; `media_urls` digabung dengan ` | `; NULL → sel kosong; teks multi-baris
  tetap utuh di dalam satu sel.
- Kolom tambahan `created_at_local`: `created_at` dalam zona waktu laptop
  (format `YYYY-MM-DD HH:MM:SS`), hanya di export, tidak disimpan di database.

### Export otomatis setelah `run` (2026-12-02)

- `settings.yaml` → `auto_export: csv | json | false` (kosong = mati). Sekali jalan
  ditimpa dengan `run --export csv|json|none`.
- Hanya setelah run **selesai normal** (`outcome = ok`). Tidak dijalankan bila run
  ditolak gerbang, kena tanda bahaya, gagal, atau dibatalkan.
- Satu file per tag yang **sudah diproses** run itu, nama
  `posts_<tag>_<YYYY-MM-DDTHHMM>_run.<csv|json>`.
- Isinya **hanya postingan yang terlihat di run ini** untuk tag itu: `RunSummary.post_ids`
  → `fetch_for_export(post_ids=...)`, apa pun `source_target`-nya (postingan yang
  pertama kali ditemukan di tag lain tetap ikut; `source_target` tidak diubah). Tag yang
  sama dua kali dalam satu run (mis. Terbaru + Teratas) digabung jadi satu file.
  (2026-12-02, sebelumnya: semua postingan tag di database.)
- Export manual (`export --tag X`) tetap berisi semua postingan tag itu di database.
- Tag tanpa data dilaporkan, bukan error. Gagal menulis file (`OSError`) → pesan di
  stderr + log, exit code 1; baris `runs` tetap `ok` karena data sudah aman di database.

## Impor ulang (`import-raw`)

- `uv run python -m scraper import-raw [folder ...]` (kosong = semua folder di `data/raw/`).
- Target diambil dari nama folder (`..._tag-foodthreads` → `tag:foodthreads`),
  `scraped_at` dari `captured_at` di file.
- Aman diulang (idempoten). Halaman yang tidak terbaca dihitung, tidak menghentikan impor.
- Catatan: folder run Fase 4 `…T121503` berisi satu halaman urutan Teratas;
  postingannya tetap postingan tag foodthreads yang sah, jadi ikut diimpor.
