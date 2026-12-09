# Threads Scraper — Panduan Penggunaan

Scraper lokal yang membuka **Brave asli** di laptop ini dengan akun Threads cadangan,
membuka halaman **tag** Threads, scroll pelan-pelan, lalu menyimpan postingan ke
database SQLite (`data/threads.db`). Hasilnya bisa di-export ke CSV/JSON.

Prinsipnya: **pelan, volume kecil, berhenti saat ada tanda bahaya.**

> Dokumen lain: [PLAN.md](PLAN.md) (rencana lengkap), [HANDOFF.md](HANDOFF.md)
> (status proyek), [AGENTS.md](AGENTS.md) (aturan kode), [docs/specs/](docs/specs/)
> (detail teknis).

---

## Daftar isi

1. [Persiapan sekali saja](#1-persiapan-sekali-saja)
2. [Menjalankan scraping (manual run)](#2-menjalankan-scraping-manual-run)
3. [Mengatur jumlah postingan](#3-mengatur-jumlah-postingan)
4. [Menentukan halaman (tag) yang di-scrape](#4-menentukan-halaman-tag-yang-di-scrape)
5. [Membuka hasil scraping](#5-membuka-hasil-scraping)
6. [Mengganti akun Threads](#6-mengganti-akun-threads)
7. [Cek bahaya & cooldown](#7-cek-bahaya--cooldown)
8. [Apakah data lama tertimpa?](#8-apakah-data-lama-tertimpa)
9. [Ringkasan perintah](#9-ringkasan-perintah)

---

## 1. Persiapan sekali saja

Semua perintah dijalankan di Terminal, dari folder proyek:

```bash
cd "/Users/andrewclee/code-project/scraping threads"
```

Pasang dependensi (sekali, atau setelah `pyproject.toml` berubah):

```bash
uv sync
```

Pastikan browser bisa dibuka (tanpa login):

```bash
uv run python -m scraper check
```

Login **satu kali** dengan **akun cadangan** (bukan akun utama pribadimu):

```bash
uv run python -m scraper login
```

1. Jendela Brave terbuka di halaman login Threads.
2. Ketik sendiri username & password di jendela itu (skrip tidak pernah menyentuh password).
3. Selesaikan verifikasi bila diminta (kode email/SMS).
4. Tunggu sampai beranda Threads tampil. **Jangan tutup jendelanya.**
5. Kembali ke Terminal, tekan **Enter**.

Sesi login tersimpan di `browser_profile/`. Folder ini **setara password akun**:
jangan dibagikan atau disalin ke komputer lain.

Cek apakah masih login (lakukan sebelum run):

```bash
uv run python -m scraper check --session
```

- `✅ Sedang login` → siap.
- `❌ Belum login` → jalankan `login` lagi.

---

## 2. Menjalankan scraping (manual run)

```bash
uv run python -m scraper run --tag foodthreads
```

Yang terjadi:

1. Scraper mengecek dulu: **masih cooldown?** (lalu jam operasi & kuota harian,
   yang saat ini dimatikan di `settings.yaml` karena run manual).
2. Brave terbuka dan scroll sendiri pelan-pelan dengan jeda acak.
   **Jangan klik atau scroll di jendela itu**, biarkan saja.
3. Terminal menampilkan progres, mis. `Halaman 1: 20 postingan ...`.
4. Selesai: Brave menutup, ringkasan dicetak, notifikasi macOS muncul.

Satu run biasanya beberapa menit (paling lama 8 menit per tag, bawaan).
Batalkan dengan **Ctrl+C** di Terminal.

Setelah run selesai normal, **CSV otomatis dibuat** di `data/exports/` (lihat
[bagian 5](#5-membuka-hasil-scraping)).

> Jaga agar run **sedikit per hari** (beberapa saja): ini akun cadangan yang asli.

---

## 3. Mengatur jumlah postingan

Ada tiga tempat. Jika diisi di beberapa tempat, urutan yang menang:
**`--limit` > `max_posts` di `targets.yaml` > `max_posts` di `settings.yaml`**.

**a. Sekali jalan saja** — opsi `--limit`:

```bash
uv run python -m scraper run --tag foodthreads --limit 50
```

**b. Bawaan untuk semua tag** — [config/settings.yaml](config/settings.yaml):

```yaml
limits:
  tag:
    max_posts: 30                 # bebas, asal > 0
    max_scrolls: 40               # batas atas 100; 1 halaman (20 postingan) ≈ 12 scroll
    max_minutes: 8                # bebas, asal > 0
    stop_after_empty_scrolls: 3
```

**c. Khusus satu tag** — `max_posts:` di [config/targets.yaml](config/targets.yaml)
(lihat bagian 4b).

### Kenapa hasilnya tidak selalu pas dengan angka yang diminta?

`max_posts` dan `max_minutes` tidak punya batas atas: angkanya kamu tentukan sendiri.
`max_scrolls` tetap dibatasi 100 (≈160 postingan), jadi untuk angka besar naikkan juga
`max_scrolls`.

`max_posts` adalah **batas atas**, bukan jaminan. Scraper juga berhenti bila salah satu
ini tercapai lebih dulu:

| Penyebab berhenti lebih awal | Solusi |
|---|---|
| Batas scroll (`max_scrolls: 40` ≈ 60 postingan) | Naikkan `max_scrolls` |
| Batas waktu (`max_minutes: 8`) | Naikkan `max_minutes` |
| **Mode incremental**: di run berikutnya, berhenti saat satu halaman penuh sudah ada di database | Tambah `--full` |
| Tag memang hanya punya sedikit postingan | — |

Hasil juga bisa **sedikit lebih** dari batas, karena Threads mengirim 20 postingan per
halaman (mis. `--limit 30` bisa menghasilkan 40).

Contoh untuk mendapat ±100 postingan, termasuk yang sudah pernah diambil:

```yaml
# config/settings.yaml
limits:
  tag:
    max_posts: 100
    max_scrolls: 80
    max_minutes: 15
```

```bash
uv run python -m scraper run --tag foodthreads --full
```

---

## 4. Menentukan halaman (tag atau kata kunci) yang di-scrape

Kamu **tidak memasukkan URL langsung**. Yang didukung: **halaman tag** dan
**pencarian kata kunci** (docs/specs/0005). URL dibuat otomatis:

```
--tag kuliner           →  https://www.threads.com/search?q=kuliner&serp_type=tags&filter=recent
--search "salt bread"   →  https://www.threads.com/search?q=salt%20bread&serp_type=default&filter=recent
```

Halaman profil dan halaman satu postingan **belum didukung** (menunggu eksplorasi
manual dulu, lihat PLAN.md Fase 2).

### a. Satu tag, lewat opsi perintah

```bash
uv run python -m scraper run --tag kuliner
uv run python -m scraper run --tag kuliner --sort top
uv run python -m scraper run --tag kuliner --since 2026-11-01
```

| Opsi | Arti |
|---|---|
| `--tag kuliner` | Nama tag. `#Kuliner` juga boleh (jadi `kuliner`). Hanya huruf, angka, garis bawah |
| `--sort recent` | Tab **Terbaru** (bawaan) |
| `--sort top` | Tab **Teratas** |
| `--since YYYY-MM-DD` | Berhenti saat satu halaman penuh berisi postingan sebelum tanggal itu |

### a2. Satu kata kunci, lewat opsi perintah

```bash
uv run python -m scraper run --search "salt bread"
uv run python -m scraper run --search "salt bread" --sort top --limit 20
```

- Kata kunci dipakai **persis seperti diketik**: "Salt Bread" dan "salt bread" jadi dua
  target berbeda di database dan export. Paling panjang 100 karakter, tanpa baris baru.
- Pakai tanda kutip bila ada spasi. `--tag` dan `--search` tidak boleh dipakai bersamaan.
- Satu halaman kata kunci hanya 10 postingan (tag: 20). Batasnya diatur di
  `limits.search` di `config/settings.yaml`.
- 4 postingan teratas tidak datang lewat GraphQL tetapi tertanam di halaman. Scraper
  membaca **hanya** blok data itu (blok lain berisi token login dan tidak pernah dibaca).
  Kalau blok itu tidak ditemukan, run tetap lanjut dan log mencatat peringatan.
- Threads juga menampilkan postingan yang teksnya tidak memuat kata kunci; semuanya disimpan.

### b. Beberapa target sekaligus, lewat `config/targets.yaml`

Edit [config/targets.yaml](config/targets.yaml):

```yaml
targets:
  - type: tag
    tag: foodthreads
    sort: recent

  - type: tag
    tag: kuliner
    sort: recent
    max_posts: 50          # khusus tag ini

  - type: tag
    tag: resepmasakan
    since: 2026-11-01

  - type: tag
    tag: jajanan
    enabled: false         # dimatikan sementara tanpa dihapus

  - type: search           # pencarian kata kunci
    query: "salt bread"    # persis seperti diketik
    sort: recent
```

Lalu jalankan **tanpa** `--tag`/`--search`:

```bash
uv run python -m scraper run
```

- Target diproses dalam **urutan acak**, paling banyak 5 per run
  (`safety.max_targets_per_run`).
- Antar target ada jeda acak 1–3 menit; semuanya dalam **satu** jendela Brave.
- Satu run = satu jatah kuota harian, berapa pun jumlah targetnya.
- `--limit` dan `--full` tetap bisa dipakai. `--sort` dan `--since` hanya bersama
  `--tag` atau `--search`; untuk `targets.yaml` isi `sort:`/`since:` di file itu.
- Tag dan kata kunci boleh dicampur; kolom `runs.target` jadi mis.
  `tag:foodthreads,search:salt bread`.

---

## 5. Membuka hasil scraping

Data masuk ke `data/threads.db` dan, selama run, juga disimpan mentah di `data/raw/`.

### a. Otomatis setiap selesai run

Diatur di [config/settings.yaml](config/settings.yaml):

```yaml
auto_export: csv     # csv, json, atau false (mati)
```

- Setelah run **selesai normal**, scraper membuat **satu file per tag** yang diproses,
  dengan akhiran `_run`, mis. `data/exports/posts_foodthreads_2026-12-02T1300_run.csv`
  dan `data/exports/posts_momthreads_2026-12-02T1300_run.csv`.
- Isinya **hanya postingan yang terlihat di run barusan** untuk tag itu, bukan data
  dari run-run sebelumnya.
- Postingan yang dulu ditemukan di tag lain tapi muncul lagi di tag ini pada run
  barusan tetap masuk file tag ini; kolom `source_target` menunjukkan tag tempat ia
  **pertama kali** ditemukan.
- Ingin semua data satu tag (gabungan semua run)? Pakai export manual di bawah.
- Tidak dibuat bila run ditolak (cooldown), kena tanda bahaya, gagal, atau dibatalkan.
- Timpa untuk sekali jalan:

  ```bash
  uv run python -m scraper run --tag foodthreads --export json   # JSON kali ini
  uv run python -m scraper run --tag foodthreads --export none   # tanpa export kali ini
  ```

### b. Manual kapan saja


```bash
uv run python -m scraper export --format csv
```

| Perintah | Hasil |
|---|---|
| `export --format csv` | Semua tag dalam satu CSV |
| `export --format csv --tag kuliner` | Hanya tag `kuliner` |
| `export --format csv --search "salt bread"` | Hanya kata kunci itu (`posts_search-salt_bread_...csv`) |
| `export --format json` | JSON, untuk diolah program lain |
| `export --output hasil.csv` | Simpan ke lokasi pilihanmu |

File muncul di `data/exports/`, mis. `posts_semua_2026-12-02T1300.csv` (lokasinya juga
dicetak di Terminal). Buka foldernya:

```bash
open data/exports
```

Klik dua kali file CSV → terbuka di Numbers/Excel. Emoji tampil benar (CSV ditulis
UTF-8 dengan BOM).

Kolom penting:

| Kolom | Isi |
|---|---|
| `url` | Tautan postingan |
| `author_username` | Penulis |
| `text` | Isi postingan |
| `created_at_local` | Waktu posting (jam laptop) |
| `like_count`, `reply_count`, `repost_count`, `quote_count` | Interaksi (kosong jika disembunyikan pemilik) |
| `media_type` | 1 foto, 2 video, 8 carousel, 19 teks saja |
| `media_urls` | Tautan gambar/video, dipisah ` \| ` |
| `source_target` | Tag asal, mis. `tag:kuliner` |
| `first_scraped_at`, `last_scraped_at` | Kapan pertama & terakhir diambil |

Lokasi lain:

- `data/raw/<waktu>_tag-<nama>/` — JSON mentah per halaman + screenshot `tag_page.png`.
- `logs/` — log tiap run dan screenshot tanda bahaya.

Membangun ulang database dari data mentah (tanpa browser):

```bash
uv run python -m scraper import-raw
```

---

## 6. Mengganti akun Threads

Akun yang dipakai scraper = login yang tersimpan di folder `browser_profile/`.
Mengganti akun = mengganti folder itu.

### Cara A (disarankan): simpan profil lama, buat profil baru

1. Pastikan **tidak ada jendela Brave milik scraper** yang terbuka
   (Brave pribadimu boleh tetap terbuka).
2. Pindahkan profil lama **ke luar** folder proyek sebagai cadangan:

   ```bash
   mv "/Users/andrewclee/code-project/scraping threads/browser_profile" ~/threads-profile-akun-lama
   ```

   Pindahkan ke luar proyek, jangan sekadar ganti nama di dalamnya: `.gitignore` hanya
   melindungi nama `browser_profile/`, sedangkan isinya cookie login.
3. Login dengan akun baru (folder `browser_profile/` baru dibuat otomatis):

   ```bash
   uv run python -m scraper login
   ```

4. Pastikan berhasil:

   ```bash
   uv run python -m scraper check --session
   ```

**Kembali ke akun lama:** tutup jendela scraper, lalu tukar foldernya:

```bash
mv "/Users/andrewclee/code-project/scraping threads/browser_profile" ~/threads-profile-akun-baru
mv ~/threads-profile-akun-lama "/Users/andrewclee/code-project/scraping threads/browser_profile"
```

### Cara B: logout lalu login ulang di profil yang sama

Lebih singkat, tapi sesi akun lama hilang.

1. `uv run python -m scraper login`
2. Jika Threads langsung menampilkan beranda (masih akun lama), **logout lewat menu
   Threads** di jendela itu.
3. Login dengan akun baru, lalu tekan Enter di Terminal.
4. `uv run python -m scraper check --session`

### Perlu diketahui

- **Data lama tetap aman.** Database, `data/raw/`, dan export tidak terikat akun;
  duplikat tetap tersaring lewat `post_id`.
- **Cooldown tidak ikut reset.** Status cooldown ada di database (tabel `runs`), bukan
  di profil. Kalau akun lama baru kena tanda bahaya, `run` tetap menolak sampai cooldown
  selesai. Ini disengaja.
- **Pakai akun cadangan**, bukan akun utama.
- **Ganti akun untuk pindah, bukan untuk bergiliran.** Bergantian beberapa akun supaya
  bisa scraping lebih banyak termasuk trik penghindaran yang dilarang aturan proyek,
  dan justru menambah risiko semua akun ditandai.
- **Akun yang baru dibuat lebih mudah dicurigai**: mulai dengan run kecil
  (`--limit 20`) dan jarang selama beberapa hari pertama.

---

## 7. Cek bahaya & cooldown

Selama run, scraper terus mencari tanda bahwa Threads curiga. Satu tanda saja →
**langsung berhenti**:

| Tanda | Contoh |
|---|---|
| Dialihkan ke halaman yang tidak seharusnya | `/login`, `/challenge`, `/checkpoint`, `/suspended`, `/accounts/disabled` |
| Status HTTP buruk | 401 (sesi ditolak), 403 (akses ditolak), 429 (terlalu banyak permintaan) |
| Data tidak datang | 3 respons berturut-turut kosong/tak terbaca, atau tidak ada data sama sekali setelah scroll |

Jika terjadi:

1. Screenshot disimpan ke `logs/danger_<waktu>.png`.
2. Run berhenti (target sisanya tidak dijalankan).
3. **Cooldown acak 24–48 jam** dipasang; `run` menolak jalan sampai saat itu.
4. Notifikasi macOS berbunyi.
5. **Tidak pernah diulang otomatis.** Jika Threads meminta verifikasi (checkpoint),
   selesaikan sendiri lewat `uv run python -m scraper login`.

Pesan `⛔ Run ditolak: masih cooldown ...` berarti tunggu sampai waktu yang tertera.
Jangan mengakalinya. Cooldown tidak bisa dimatikan di pengaturan.

### Cek keadaan kapan saja: `status`

```bash
uv run python -m scraper status            # tanpa membuka browser, aman kapan saja
uv run python -m scraper status --runs 10  # tampilkan 10 run terakhir (bawaan 5)
```

Isinya:

1. **Boleh run sekarang?** `✅ Ya` atau `⛔ Tidak: <alasan>` (cooldown, jam operasi,
   kuota). Ini pengecekan yang sama persis dengan `run`.
2. **Run terakhir**: waktu mulai, hasil (`✅ ok`, `🛑 bahaya`, `❌ error`,
   `⏹ dibatalkan`, `⏳ belum selesai`), jumlah postingan, lama, alasan berhenti.
3. **Database**: jumlah postingan per tag/kata kunci, postingan terbaru, kapan
   terakhir diambil.
4. **Perlu diperhatikan**: muncul hanya bila ada masalah, mis. run terakhir kena
   tanda bahaya, run selesai tanpa satu pun postingan (tanda Threads mengubah
   struktur datanya), atau run yang tidak pernah selesai (laptop sleep/terminal ditutup).

Berhenti **normal** (batas postingan/scroll/waktu tercapai, data habis) bukan tanda
bahaya dan tidak memicu cooldown.

---

## 8. Apakah data lama tertimpa?

Tidak. Setiap run baru:

| Tempat | Yang terjadi |
|---|---|
| `data/raw/` | Folder **baru** per run (nama = waktu mulai); folder lama tidak disentuh |
| `data/threads.db` → `posts` | Postingan baru **ditambahkan**; yang sudah ada tidak diduplikasi |
| `data/threads.db` → `runs` | Satu baris baru per run (riwayat lengkap) |
| `logs/` | File log baru per run |

Untuk postingan yang **sudah ada**, angka like/balasan/repost/quote, teks, dan
`media_urls` **diperbarui ke nilai terbaru**. `first_scraped_at` dan `source_target`
tidak pernah diubah. Angka lama tetap ada di JSON mentah run sebelumnya di `data/raw/`.

Catatan: nama file export memuat waktu sampai **menit**; export pilihan yang sama dua
kali dalam menit yang sama akan menimpa file pertama.

---

## 9. Ringkasan perintah

```bash
uv run python -m scraper status                   # boleh run? run terakhir, isi database
uv run python -m scraper check --session          # masih login?
uv run python -m scraper login                    # login manual (sekali / ganti akun)
uv run python -m scraper run --tag foodthreads --limit 30   # scrape satu tag
uv run python -m scraper run --search "salt bread" --limit 30   # scrape satu kata kunci
uv run python -m scraper run                      # scrape semua target di targets.yaml
uv run python -m scraper run --tag foodthreads --full       # abaikan berhenti incremental
uv run python -m scraper run --tag foodthreads --export none   # run tanpa export otomatis
uv run python -m scraper export --format csv      # database -> data/exports/
open data/exports                                 # buka folder hasil
uv run python -m scraper import-raw               # bangun ulang database dari data/raw/
```

Alur harian: `status` → `check --session` → `run` (CSV otomatis dibuat) → `open data/exports`.
