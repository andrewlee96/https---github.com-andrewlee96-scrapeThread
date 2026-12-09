# Rencana: Threads Scraper Mandiri (di laptop sendiri)

> Tujuan: sebuah alat yang membuka browser di laptop ini, masuk ke threads.com,
> mengambil data dari halaman yang kamu tentukan (profil, postingan, pencarian),
> menyimpannya rapi, dan bisa dijalankan berulang kali (manual atau terjadwal)
> dengan risiko akun diblokir serendah mungkin.

---

## 0. Hal yang perlu dipahami dulu (penting)

1. **Tidak ada scraper yang 100% "tidak terdeteksi".** Meta punya sistem deteksi
   yang terus berubah. Yang bisa kita lakukan adalah membuat scraper **berperilaku
   seperti manusia biasa yang membuka Threads**: pelan, volume kecil, pakai browser
   asli, dan **langsung berhenti** kalau ada tanda dicurigai. Pendekatan "pelan &
   wajar" jauh lebih aman daripada trik penyamaran agresif (rotasi proxy, spoof
   fingerprint, bypass CAPTCHA) — trik semacam itu justru sering memicu blokir,
   dan tidak akan dimasukkan ke proyek ini.
2. **Syarat & Ketentuan Meta melarang pengambilan data otomatis tanpa izin.**
   Konsekuensi paling realistis: akun dibatasi/diblokir. Karena itu:
   - Pakai **akun cadangan**, bukan akun Instagram/Threads utama kamu.
   - Ambil data **publik** saja, volume kecil, untuk keperluan pribadi/riset.
3. **Data pribadi.** Postingan berisi data orang lain. Mengacu pada UU PDP
   (UU No. 27/2022): simpan seperlunya, jangan disebarluaskan/dijual, hapus
   jika sudah tidak perlu.
4. **Alternatif resmi** (cek dulu, siapa tahu cukup):
   - **Threads API resmi dari Meta** — legal & stabil, tapi terbatas (utamanya
     data akun sendiri, plus pencarian kata kunci dengan kuota).
   - **Layanan berbayar seperti Apify** (ada aktor siap pakai untuk Threads) —
     tidak memakai akun & IP kamu sendiri.

Kalau tetap ingin versi mandiri (lebih fleksibel, gratis), lanjut ke rencana di bawah.

---

## 1. Gambaran alur kerja

```
 ┌───────────────┐     ┌──────────────────┐     ┌──────────────────────┐
 │ targets.yaml  │ ──▶ │  Runner (CLI)    │ ──▶ │ Browser asli (Brave) │
 │ (daftar URL / │     │  - cek jam & kuota│     │ (profil login tersim-│
 │  username)    │     │  - antre target   │     │  pan, mode terlihat) │
 └───────────────┘     └──────────────────┘     └──────────┬───────────┘
                                                            │ buka halaman,
                                                            │ scroll pelan
                                                            ▼
 ┌───────────────┐     ┌──────────────────┐     ┌──────────────────────┐
 │ Export CSV /  │ ◀── │ SQLite database  │ ◀── │ Penangkap respons    │
 │ JSON          │     │ (anti-duplikat)  │     │ jaringan (GraphQL)   │
 └───────────────┘     └──────────────────┘     │ + parser → data rapi │
                                                └──────────┬───────────┘
                                                           │
                              ┌────────────────────────────┘
                              ▼
                     ┌──────────────────┐
                     │ Guard / penjaga  │  ada login wall, captcha,
                     │ keamanan         │  "aktivitas mencurigakan"?
                     └──────────────────┘  → STOP, cooldown, kirim notifikasi
```

**Kenapa menangkap respons jaringan, bukan membaca HTML?** Saat kamu scroll,
Threads memuat data dalam bentuk JSON (lewat `/api/graphql`). JSON ini sudah
berisi teks, jumlah like, waktu posting, dll. secara terstruktur. Cara ini
jauh lebih stabil daripada membaca tampilan HTML yang nama class-nya acak dan
sering berubah. Browser tetap melakukan semuanya secara normal — kita hanya
"ikut membaca" apa yang sudah diterima browser.

---

## 2. Pilihan teknologi

| Komponen | Pilihan | Alasan |
|---|---|---|
| Bahasa | **Python 3.12** | Paling ramah pemula, banyak contoh |
| Pengatur Python & paket | **uv** (sudah terpasang) | Python bawaan Mac kamu masih 3.9.6, terlalu lama. Semua perintah dijalankan lewat `uv run ...` agar selalu memakai Python 3.12 proyek |
| Otomasi browser | **Playwright** + **Brave** (bisa diganti **Google Chrome** lewat `browser:` di `config/settings.yaml`) | Browser sungguhan yang sudah terpasang, bukan Chromium "polos" bawaan Playwright. Catatan: Brave tidak didukung resmi oleh Playwright — biasanya jalan, tapi kalau rusak setelah update, ganti ke `chrome` |
| Sesi login | **Persistent profile** (folder profil browser sendiri) | Login sekali secara manual, sesi dipakai ulang → tidak login berulang-ulang (login berulang = mencurigakan) |
| Konfigurasi | **YAML** | Mudah diedit tanpa menyentuh kode |
| Penyimpanan | **SQLite** + export **CSV/JSON** | Satu file, tanpa server, gampang dibuka di Excel/Sheets |
| Penjadwalan | **launchd** (bawaan macOS) | Lebih andal daripada cron di Mac, jalan walau terminal ditutup |
| Log | Modul `logging` Python → `logs/` | Untuk melacak apa yang terjadi tiap sesi |
| Pengujian | **pytest** + contoh JSON di `tests/fixtures/` | Tes tidak pernah membuka threads.com sungguhan |
| Gaya & kerapian kode | **Ruff** (lint + format), diatur di `pyproject.toml` | Menjaga kode tetap rapi dan konsisten |
| Pemeriksa tipe | **pyright** (mode basic) | Menangkap kesalahan tipe data sebelum dijalankan |

Aturan penulisan kode yang lebih rinci (dataclass `frozen`, fungsi murni,
penanganan error, dll.) ada di [AGENTS.md](AGENTS.md).

---

## 3. Struktur folder proyek

```
scraping threads/
├── PLAN.md                  ← dokumen ini
├── AGENTS.md                ← aturan proyek untuk semua asisten AI (dibuat /audit)
├── CLAUDE.md                ← penunjuk ke AGENTS.md untuk Claude Code
├── README.md                ← cara pakai singkat
├── pyproject.toml           ← dependency + konfigurasi Ruff & pyright
├── uv.lock                  ← versi paket terkunci (dibuat uv otomatis)
├── skills-lock.json         ← daftar skill AI yang terpasang
├── .gitignore               ← WAJIB mengecualikan browser_profile/, data/, logs/
├── .agents/skills/          ← skill AI: uv, ruff, playwright-cli, pytest-coverage
├── .claude/skills/          ← symlink ke .agents/skills/
├── docs/
│   └── specs/               ← spesifikasi fitur: NNNN-judul.md
├── config/
│   ├── settings.yaml        ← batas aman: delay, kuota, jam operasi
│   └── targets.yaml         ← halaman yang mau di-scrape
├── scraper/
│   ├── __init__.py
│   ├── main.py              ← CLI: `check`, `login`, `run`, `export`, `status`;
│   │                          menjalankan keputusan guard (stop, screenshot, notifikasi)
│   ├── browser.py           ← membuka Brave/Chrome dengan profil tersimpan
│   ├── login.py             ← login manual SATU KALI (kamu yang mengetik) + cek sesi
│   ├── paths.py             ← lokasi folder proyek (config/, data/, logs/, browser_profile/)
│   ├── runner.py            ← menjalankan satu target dari awal sampai berhenti
│   ├── human.py             ← perilaku manusiawi: jeda acak, scroll bertahap
│   ├── collector.py         ← menangkap respons GraphQL saat scroll
│   ├── parser.py            ← JSON mentah → objek Post yang rapi (fungsi murni)
│   ├── settings.py          ← membaca config/settings.yaml → objek Settings
│   ├── targets.py           ← membaca config/targets.yaml → daftar TagTarget
│   ├── guard.py             ← HANYA memutuskan: kuota habis? tanda bahaya? masih
│   │                          cooldown? (fungsi murni, tanpa membuka file/browser)
│   ├── status.py            ← teks ringkasan perintah `status` (fungsi murni)
│   ├── errors.py            ← semua exception proyek (GuardTripped, ParseError, ConfigError)
│   ├── storage.py           ← simpan ke SQLite, cegah duplikat, export,
│   │                          riwayat run (kuota harian & cooldown)
│   └── notify.py            ← notifikasi macOS kalau ada masalah
├── data/
│   ├── threads.db
│   ├── raw/                 ← simpan JSON mentah (berguna saat debugging)
│   └── exports/
├── logs/
├── browser_profile/         ← RAHASIA: berisi cookie login. Jangan dibagikan.
└── tests/
    ├── fixtures/            ← contoh JSON asli untuk pengujian
    └── test_parser.py
```

---

## 4. Data yang akan disimpan (model `Post`)

| Kolom | Contoh | Keterangan |
|---|---|---|
| `post_id` | `3512...` | ID unik → kunci anti-duplikat |
| `url` | `https://www.threads.com/@user/post/ABC` | |
| `author_username` | `user` | |
| `text` | `isi postingan` | |
| `created_at` | `2026-12-01T09:30:00Z` | |
| `like_count`, `reply_count`, `repost_count`, `quote_count` | angka | |
| `media_urls` | daftar URL gambar/video | Opsional |
| `is_reply`, `parent_post_id` | | Untuk balasan |
| `quoted_post_id` | | Postingan yang dikutip (quote) |
| `source_target` | `tag:foodthreads`, `search:salt bread` (kata kunci persis, spec 0005), nanti `profile:@user` | Dari target mana data ini pertama diambil |
| `first_scraped_at`, `last_scraped_at` | waktu pengambilan | Kapan pertama & terakhir terlihat; angka like ikut diperbarui |

Skema database lengkap: [`docs/specs/0002-database-and-export.md`](docs/specs/0002-database-and-export.md).

Jenis target yang direncanakan (urutan prioritas, sesuai kebutuhanmu):
1. **Halaman tag/topik** — **target utama**, contoh:
   `https://www.threads.com/search?q=foodthreads&serp_type=tags`
   (postingan dengan tag "foodthreads"). Disimpan sebagai `source_target = tag:foodthreads`.
2. **Profil** — postingan terbaru dari `@username` (opsional)
3. **Postingan tunggal + balasannya** (opsional)

Catatan khusus halaman tag/pencarian:
- Hampir selalu **wajib login** — tanpa login Threads mengarahkan ke halaman login.
- Ini jenis halaman yang **paling diawasi** Meta, jadi batas bawaannya dibuat lebih
  kecil daripada profil (lihat 5b-2).
- Ada urutan **Teratas (Top)** dan **Terbaru (Recent)**. Mode incremental
  ("berhenti saat satu halaman penuh sudah pernah diambil") hanya akurat untuk urutan **Terbaru**;
  untuk Teratas, scraper mengandalkan `max_posts`, `max_scrolls`, dan `since`.

---

## 5. Lapisan keamanan (anti-blokir)

### 5a. Berperilaku wajar
- **Browser terlihat (headed), browser asli (Brave/Chrome), profil tetap & terpisah
  dari profil Brave pribadimu.** Hindari mode headless
  di awal — headless lebih mudah dikenali.
- **Login manual sekali** lewat jendela browser; skrip tidak pernah menyimpan
  atau mengetik password kamu.
- **Jeda acak** di setiap aksi (bukan angka tetap), scroll bertahap dengan
  jarak berbeda-beda, sesekali "diam" seperti sedang membaca.
- **Ukuran jendela, zona waktu, dan bahasa** dibiarkan sesuai laptop kamu
  (konsisten = wajar).
- **Pakai koneksi internet biasa kamu**, jangan ganti-ganti IP/VPN di tengah sesi.

### 5b. Batas volume (default awal, bisa diatur di `settings.yaml`)

| Pengaturan | Nilai awal yang disarankan |
|---|---|
| Jeda antar aksi | acak 3–8 detik |
| Jeda antar scroll | acak 2–6 detik |
| Maks. postingan per target per sesi | 50 |
| Maks. target per sesi | 5 |
| Jeda antar target | acak 1–3 menit |
| Maks. sesi per hari | 2–3 |
| Jam operasi | 08.00–22.00 (bukan dini hari) |
| Mode incremental | berhenti scroll saat satu halaman penuh berisi postingan yang sudah ada di database (lihat `docs/specs/0001`) |

Mulai dari angka kecil, naikkan perlahan setelah 1–2 minggu tanpa masalah.

### 5b-2. Kondisi berhenti per target (karena halaman Threads tidak ada ujungnya)

Halaman profil/pencarian Threads terus memuat data saat di-scroll. Karena itu
setiap target punya beberapa batas; **mana pun yang tercapai lebih dulu**,
scraper berhenti untuk target itu lalu lanjut ke target berikutnya.

| Pengaturan di `settings.yaml` (`limits.tag`) | Nilai awal | Batas atas | Artinya |
|---|---|---|---|
| `max_posts` | 30 | — (bebas, keputusan pengguna) | berhenti setelah 30 postingan unik |
| `max_scrolls` | 40 | 100 | atau setelah 40 kali scroll (1 halaman 20 postingan ≈ 5–12 scroll) |
| `max_minutes` | 8 | — (bebas, keputusan pengguna) | atau setelah 8 menit |
| `stop_after_empty_scrolls` | 3 | 20 | atau jika 3x scroll **di dasar halaman** tanpa postingan baru |
| — | — | — | atau saat Threads bilang tidak ada halaman berikutnya (`has_next_page`) |
| `since` (Fase 7, opsional) | kosong | — | atau saat bertemu postingan lebih lama dari tanggal ini |
| mode incremental (Fase 5) | aktif | — | atau saat satu halaman penuh berisi postingan yang sudah ada di database (lihat `docs/specs/0001`) |

"Batas atas" adalah pengaman: angka di atasnya ditolak saat membaca pengaturan.
`max_posts` dan `max_minutes` sengaja **tanpa batas atas** (keputusan pengguna,
2026-12-02): angkanya diisi manual, cukup lebih dari 0. `max_scrolls` tetap dibatasi 100,
jadi dalam praktik satu tag tetap berhenti di sekitar 160 postingan per run.
Jeda acak juga punya batas bawah 1 detik. Profil (Fase 7) akan punya bagian
`limits.profile` sendiri. Satu kali jalan bisa menimpa `max_posts` dengan `--limit`.

```yaml
# config/settings.yaml
browser: brave
delays:
  action_seconds: [3, 8]
  scroll_seconds: [2, 6]
limits:
  tag:
    max_posts: 30
    max_scrolls: 40
    max_minutes: 8
    stop_after_empty_scrolls: 3
safety:                      # Fase 6, lihat docs/specs/0003
  active_hours: [8, 22]
  max_runs_per_day: 3
  cooldown_hours: [24, 48]
  max_consecutive_errors: 3
  max_targets_per_run: 5
```

Logika "sudah waktunya berhenti?" adalah fungsi murni di `guard.py`, jadi bisa
dites lengkap tanpa membuka browser.

### 5c. Rem darurat (`guard.py` memutuskan, `main.py` menjalankan)
`guard.py` hanya berisi logika keputusan (mudah dites tanpa browser). Tindakan
nyatanya — screenshot, menulis status cooldown, notifikasi — dijalankan oleh
`main.py` lewat `storage.py` dan `notify.py`.

Scraper **langsung berhenti** (tidak mencoba melewati) jika mendeteksi:
- halaman login/“log in to continue” muncul padahal sudah login,
- CAPTCHA / checkpoint / "kami mendeteksi aktivitas tidak biasa",
- respons HTTP 429 (terlalu banyak permintaan) atau error berulang,
- halaman kosong/data tidak muncul beberapa kali berturut-turut.

Lalu: tulis ke log → simpan screenshot → kirim notifikasi macOS →
**cooldown otomatis 24–48 jam** (dicatat di tabel `runs` database, run berikutnya
menolak jalan sampai cooldown selesai; lihat `docs/specs/0003`). Kalau ada checkpoint, **kamu sendiri**
yang membuka browser dan menyelesaikannya secara manual.

### 5d. Keamanan data kamu sendiri
- `browser_profile/` berisi cookie login = setara password. Masukkan ke
  `.gitignore`, jangan di-upload ke GitHub/cloud.
- Jangan menaruh password di file konfigurasi mana pun.

---

## 6. Tahapan pengerjaan (urutan yang disarankan untuk pemula)

### Fase 1 — Persiapan lingkungan (±30 menit) ✅ selesai 2026-12-02
- `uv` sudah terpasang → `uv python install 3.12` → `uv init` → `pyproject.toml`.
- **Buat `.gitignore` lebih dulu** (berisi `browser_profile/`, `data/`, `logs/`,
  `.venv/`) — sebelum folder profil login sempat terbentuk.
- `uv add playwright pyyaml` dan `uv add --dev pytest pytest-cov ruff pyright`,
  (tidak perlu `playwright install`, karena memakai Brave yang sudah terpasang).
- Konfigurasi Ruff & pyright (mode basic) di `pyproject.toml`.
- Buat `config/settings.yaml` dengan `browser: brave` (Brave sudah terpasang di
  laptop ini; Chrome hanya perlu dipasang kalau nanti ingin pindah).
- **Selesai bila:** `uv run python -m scraper check` membuka threads.com di
  Brave dan menampilkan judul halamannya, dan `uv run ruff check .`,
  `uv run pyright`, `uv run pytest` berjalan tanpa error.

### Fase 2 — Eksplorasi manual (±1 jam, tanpa kode) ✅ selesai 2026-12-02
> Hasil: `tests/fixtures/tag_recent_scroll_1.json` & `_2.json` (tag foodthreads,
> tab Terbaru), friendly name `BarcelonaSearchResultsRefetchableQuery`, pemetaan
> kolom di [`docs/specs/0001-tag-search-response.md`](docs/specs/0001-tag-search-response.md).
- Buka threads.com di Brave pribadimu → DevTools (⌥⌘I) → tab **Network** → filter `graphql`.
- Scroll sebuah profil dan lihat respons JSON apa yang muncul; catat di mana
  letak teks, like, waktu, dll.
- Eksplorasi ini dilakukan **oleh kamu sendiri** di Brave biasa (cukup dibuka manual, tanpa skrip). Skill
  `playwright-cli` tidak dipakai untuk membuka threads.com, karena ia berjalan
  di luar pengaman scraper (tanpa kuota, jeda, dan rem darurat).
- **Selesai bila:** punya 2–3 contoh JSON yang disimpan ke `tests/fixtures/`.

### Fase 3 — Login & sesi (±1 jam) ✅ selesai 2026-12-02
> Hasil: akun cadangan login di `browser_profile/`; `check --session` menampilkan
> ✅ setelah browser ditutup dan dibuka ulang.
- `uv run python -m scraper login` → membuka Brave dengan profil scraper
  (`browser_profile/`, izin folder 700) di halaman login Threads. Kamu login
  manual dengan **akun cadangan** (skrip tidak pernah menyentuh password), lalu
  kembali ke terminal dan tekan Enter. Skrip memeriksa cookie `sessionid`
  (hanya namanya, nilainya tidak pernah ditampilkan/disimpan).
- `uv run python -m scraper check --session` → buka ulang profil scraper dan
  laporkan apakah masih login. Dipakai juga nanti sebelum setiap run.
- **Selesai bila:** `check --session` menampilkan ✅ Sedang login.

### Fase 4 — MVP: scrape satu tag (±2–3 jam) ✅ selesai 2026-12-02
> Hasil: `uv run python -m scraper run --tag foodthreads` → 39 postingan unik
> (urutan Terbaru) dari 2 halaman, 6 scroll, ±1 menit, disimpan di
> `data/raw/<waktu>_tag-foodthreads/page_NNN.json`. Temuan teknis di `docs/specs/0001`.
- Buka halaman tag (tab Terbaru) dengan profil scraper → scroll pelan → tangkap
  respons `BarcelonaSearchResultsRefetchableQuery` → simpan mentah ke `data/raw/`.
- Cek juga pertanyaan terbuka no. 4 di `docs/specs/0001` (postingan awal yang
  tertanam di HTML).
- **Selesai bila:** dapat ~20–40 postingan mentah dari satu tag tanpa error.

### Fase 5 — Parser & database (±2 jam) ✅ selesai 2026-12-02
- Ubah JSON mentah menjadi objek `Post`, simpan ke SQLite, cegah duplikat.
- Tes parser memakai file di `tests/fixtures/`.
- Perintah `uv run python -m scraper export --format csv`.
- **Selesai bila:** CSV bisa dibuka di Excel/Sheets dengan kolom rapi.
> Hasil: `data/threads.db` (57 postingan foodthreads dari data Fase 4 lewat
> `import-raw`), export `data/exports/posts_foodthreads_<waktu>.csv` (18 kolom,
> UTF-8 BOM, kolom `created_at_local` dalam WIB). `run` kini langsung menyimpan
> ke database dan berhenti otomatis saat sudah mengejar data lama (incremental).
> Detail: `docs/specs/0002`.

### Fase 6 — Lapisan keamanan (±2 jam) ✅ selesai 2026-12-02
> Hasil: `run` dijaga gerbang (cooldown → jam operasi 08.00–22.00 → kuota 3 run/hari),
> riwayat run di tabel `runs` (database versi 2), tanda bahaya memasang cooldown
> acak 24–48 jam + notifikasi macOS (`notify.py`), berhenti juga saat 3 respons
> berturut-turut tanpa data atau data tidak muncul sama sekali. Pengaturan di
> bagian `safety:` `settings.yaml`. Kriteria selesai diuji tanpa membuka Threads
> (`tests/test_safety_flow.py`). Detail: [`docs/specs/0003`](docs/specs/0003-safety-layer.md).
> Jeda antar target & maks. target per run sudah ada di pengaturan, dipakai di Fase 7.
- Implementasi `human.py` (jeda/scroll acak) dan `guard.py` (keputusan murni:
  kuota, tanda bahaya, status cooldown).
- `main.py` menjalankan keputusan guard: berhenti, screenshot, tulis status
  cooldown lewat `storage.py`, kirim notifikasi lewat `notify.py`.
- Tes `guard.py` dengan cakupan 100% (karena fungsi murni, mudah dites).
- **Selesai bila:** simulasi "halaman login muncul" membuat scraper berhenti dan
  menolak jalan sampai cooldown selesai.

### Fase 7 — Banyak target via konfigurasi (±1 jam) ✅ selesai 2026-12-02 (jenis tag)
> Hasil: `config/targets.yaml` + `run` tanpa `--tag`: target aktif diacak, maks. 5 per
> run, satu sesi browser, jeda acak 1–3 menit antar target, jam operasi dicek lagi
> sebelum tiap target, satu run = satu jatah kuota. Opsi `since` (file & `--since`),
> `max_posts` per target, `enabled: false`. Detail: [`docs/specs/0004`](docs/specs/0004-multi-target.md).
> **Belum:** jenis `profile` dan `post` (+ `limits.profile`) — butuh eksplorasi
> manual respons GraphQL-nya dulu oleh kamu (seperti Fase 2).
- `targets.yaml` berisi daftar profil/postingan; runner memprosesnya bergiliran
  dalam urutan acak, mematuhi kuota.
- Mode incremental (berhenti saat satu halaman penuh sudah ada di database, bukan
  pada postingan lama pertama — urutan Terbaru tidak mutlak, lihat `docs/specs/0001`).

### Fase 8 — Otomatisasi terjadwal (±1 jam) ⏸ ditunda
> **Ditunda (2026-12-02):** pengguna menjalankan `run` secara manual dulu. Gate
> keamanan (cooldown, jam operasi, kuota harian) tetap menjaga run manual.

- File `launchd` (`~/Library/LaunchAgents/...plist`) menjalankan
  `uv run python -m scraper run` 1–3x sehari pada jam acak dalam jam operasi
  (pakai path lengkap ke `uv` dan folder proyek, karena launchd tidak membaca
  pengaturan terminal kamu).
- Laptop harus menyala & tidak sleep saat jadwal; log tiap run tersimpan.
- **Selesai bila:** berjalan sendiri 3 hari berturut-turut tanpa intervensi.

### Fase 9 — Perawatan rutin
> **`status` selesai 2026-12-09** ([`docs/specs/0006`](docs/specs/0006-status-command.md)):
> boleh run sekarang? (gerbang yang sama dengan `run`), run terakhir (`--runs N`),
> jumlah postingan per target, peringatan (bahaya/error terakhir, run `ok` tanpa
> postingan, run yang tidak pernah selesai). Tanpa browser. **Belum:** panduan perawatan
> saat Threads berubah.

- Threads akan mengubah struktur datanya sewaktu-waktu → gejalanya: parser
  menghasilkan 0 postingan. `uv run python -m scraper status` menampilkan ringkasan
  run terakhir (jumlah data, error, status cooldown).
- Perbaikan: ambil contoh JSON baru → perbarui parser → jalankan tes.
- Update Playwright & Brave berkala; setelah update Brave, jalankan `check` dulu (`uv lock --upgrade-package playwright`).

### Standar kualitas (berlaku di semua fase)
- Sebelum menganggap satu fase selesai: `uv run ruff check .`,
  `uv run ruff format .`, `uv run pyright`, `uv run pytest` semuanya lolos.
- Target cakupan tes **100% untuk modul logika murni** (`parser.py`, `guard.py`,
  perhitungan kuota). Modul yang membuka browser (`browser.py`,
  `collector.py`, `login.py`, `human.py`) tidak dikejar 100%, karena tes tidak
  boleh menyentuh threads.com sungguhan.
- Keputusan teknis penting dicatat sebagai spesifikasi di `docs/specs/NNNN-judul.md`.

---

## 7. Cara pakai sehari-hari (target akhir)

Selalu awali dengan `uv run` agar memakai Python 3.12 milik proyek, bukan
Python 3.9 bawaan Mac.

```bash
uv run python -m scraper check            # cek browser bisa dibuka (tanpa login)
uv run python -m scraper login            # sekali di awal (atau jika sesi kedaluwarsa)
uv run python -m scraper check --session  # cek profil scraper masih login
uv run python -m scraper run --tag foodthreads            # satu tag, tab Terbaru (sudah ada)
uv run python -m scraper run --tag foodthreads --limit 20 # batasi jumlah postingan sekali jalan
uv run python -m scraper run --tag foodthreads --sort top # tab Teratas
uv run python -m scraper run --search "salt bread"        # pencarian kata kunci (spec 0005)
uv run python -m scraper run              # semua target di targets.yaml (Fase 7)
uv run python -m scraper run --tag foodthreads --since 2026-11-01   # berhenti di data sebelum 1 Nov
uv run python -m scraper run --tag foodthreads --full     # abaikan incremental (perbarui angka like)
uv run python -m scraper import-raw                       # masukkan ulang data/raw/ ke database (tanpa browser)
uv run python -m scraper export --tag foodthreads         # CSV ke data/exports/ (tanpa browser)
uv run python -m scraper export --search "salt bread"     # CSV satu kata kunci
uv run python -m scraper export --format json             # semua target, format JSON
uv run python -m scraper status           # cek run terakhir & status cooldown
```

Contoh `config/targets.yaml` (jenis `profile` dan `post` belum didukung, lihat Fase 7):
```yaml
targets:
  - type: tag
    tag: foodthreads
    sort: recent          # recent (Terbaru) atau top (Teratas)
    max_posts: 30
    since: 2026-11-01     # opsional
    enabled: true         # opsional; false = dilewati
  - type: search          # pencarian kata kunci (spec 0005), kolom sama dengan tag
    query: "salt bread"   # persis seperti diketik, maks 100 karakter
  - type: profile
    username: contoh_akun
    max_posts: 50
  - type: post
    url: https://www.threads.com/@contoh_akun/post/ABC123
    include_replies: true
```

---

## 8. Keputusan yang perlu kamu tentukan

1. ~~Halaman apa yang paling penting?~~ **Sudah diputuskan:** halaman tag/topik
   (contoh: `foodthreads`), urutan **Terbaru** (bawaan scraper; `--sort top`
   tersedia). Profil dan postingan + balasan bersifat opsional.
2. **Data apa yang dibutuhkan** dan untuk apa? Sementara: semua kolom di bagian 4
   (belum ada kebutuhan khusus dari pengguna).
3. **Seberapa sering** data perlu diperbarui? **Sementara manual** (2026-12-02):
   pengguna menjalankan `run` sendiri; frekuensi terjadwal diputuskan bila Fase 8
   dilanjutkan (saran: 1–2x sehari).
4. ~~Akun cadangan sudah siap?~~ **Ya**, sudah login di `browser_profile/` (Fase 3).
5. **Format hasil**: sementara **CSV/JSON** lewat `export`. Google Sheets /
   dashboard belum diputuskan.
