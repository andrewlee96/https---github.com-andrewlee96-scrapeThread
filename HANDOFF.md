# HANDOFF — Rangkuman Proyek Threads Scraper

> **Untuk sesi chat baru:** baca file ini dulu, lalu [AGENTS.md](AGENTS.md)
> (aturan kode) dan [PLAN.md](PLAN.md) (rencana lengkap, bahasa Indonesia).
> Terakhir diperbarui: **2026-12-09**, setelah perintah **`status`** (Fase 9,
> docs/specs/0006) dibangun. Cara tercepat melihat keadaan: `uv run python -m scraper status`.
> Pengguna: pemula, berbahasa Indonesia; jelaskan langkah demi langkah.

---

## 1. Ringkasan singkat

Scraper Threads **lokal** di MacBook pengguna (macOS, Apple Silicon). Ia membuka
**Brave asli** (jendela terlihat) dengan profil login **akun cadangan**, membuka
halaman **tag** Threads (target utama: `foodthreads`, tab **Terbaru**), scroll
pelan dengan jeda acak, menangkap respons **GraphQL** yang sudah diterima browser,
menyimpannya mentah ke `data/raw/`, memasukkan ke **SQLite** (`data/threads.db`)
tanpa duplikat, lalu bisa di-**export ke CSV/JSON**.

Prinsip keamanan: **pelan, volume kecil, berhenti saat ada tanda bahaya**.
Tidak ada trik penyamaran (proxy, spoof fingerprint, headless stealth, bypass
CAPTCHA) — ini aturan tetap proyek, bukan sesuatu yang "belum sempat".

## 2. Status fase (mengacu PLAN.md bagian 6)

| Fase | Isi | Status |
|---|---|---|
| 1 | Persiapan lingkungan (uv, Python 3.12, Playwright, Ruff, pyright, pytest, `.gitignore`) | ✅ selesai |
| 2 | Eksplorasi manual DevTools → contoh JSON | ✅ selesai |
| 3 | Login manual sekali + cek sesi | ✅ selesai |
| 4 | MVP scrape satu tag | ✅ selesai |
| 5 | Parser lengkap, SQLite, incremental, export CSV/JSON | ✅ selesai |
| 6 | Lapisan keamanan: cooldown, kuota harian, jam operasi, notifikasi | ✅ selesai |
| 7 | Banyak target via `targets.yaml`, opsi `since` | ✅ selesai untuk **tag** dan **kata kunci** (`search`); `profile`/`post` menunggu eksplorasi manual |
| 8 | Jadwal otomatis (launchd) | ⏸ ditunda: pengguna menjalankan `run` secara manual dulu (keputusan 2026-12-02) |
| 9 | Perawatan rutin + perintah `status` | 🟡 `status` ✅ (2026-12-09); panduan saat Threads berubah belum |

**Langkah berikutnya:** sisa Fase 9 (panduan perawatan saat Threads berubah, di README).
Fase 8 dilewati dulu:
pengguna memilih menjalankan `run` secara **manual** (2026-12-02). Karena itu jam operasi
dan kuota harian **dimatikan** di `settings.yaml` (`false`); cooldown setelah tanda bahaya
tetap berlaku dan tidak bisa dimatikan. Nyalakan lagi sebelum Fase 8 (jadwal otomatis).

## 3. Lingkungan & keputusan penting

| Hal | Keputusan |
|---|---|
| Python | 3.12.14 lewat **uv** (Python bawaan Mac 3.9.6 terlalu lama). Selalu `uv run ...` |
| Browser | **Brave** (`/Applications/Brave Browser.app`), lewat `executable_path`. Chrome **tidak terpasang**; `browser: chrome` di settings jadi cadangan. Brave tidak didukung resmi Playwright → setelah Brave update, jalankan `check` dulu |
| Profil login | `browser_profile/` (izin 700, di `.gitignore`) = **setara password akun cadangan** |
| Login | Pengguna mengetik sendiri; skrip tidak pernah menyentuh password. Status login = ada cookie `sessionid` di threads.com (yang dicetak hanya nama cookie, tidak pernah nilainya) |
| Target | Halaman tag `https://www.threads.com/search?q=<tag>&serp_type=tags&filter=recent` |
| Cara ambil data | Tangkap respons GraphQL berdasarkan `fb_api_req_friendly_name`, bukan membaca HTML |
| Git | Repo git dengan remote GitHub (`origin`). Cabang `main` (commit awal) dan `feat/keyword-search` (kata kunci, 2026-12-08). Commit/push hanya bila pengguna meminta. `browser_profile/`, `data/`, `logs/` di `.gitignore` |
| Skill AI terpasang | `uv`, `ruff`, `playwright-cli`, `pytest-coverage` (di `.agents/skills/`). **`playwright-cli` tidak boleh dipakai untuk membuka threads.com asli** (melewati semua pengaman) |

## 4. Fakta teknis Threads yang sudah ditemukan (detail: `docs/specs/0001`)

- Respons hasil tag: `BarcelonaSearchResultsQuery` (halaman pertama saat dibuka)
  dan `BarcelonaSearchResultsRefetchableQuery` (ganti tab & tiap scroll).
  Alamatnya `/graphql/query` atau `/api/graphql`. Akar data: `data.searchResults`.
- Postingan: `edges[i].node.thread.thread_items[0].post`; 20 per halaman.
- Pencarian kata kunci (`serp_type=default`, spec 0005): 10 per halaman; halaman 1
  TIDAK lewat `query`, tetapi tertanam di HTML (blok `BarcelonaSearchResultsQueryRelayPreloader`).
  Blok `<script>` lain di halaman itu berisi token login, jadi HTML utuh tidak pernah dibaca.
- **`variables.recent`** di form permintaan: `1` = Terbaru, `0` = Teratas. Threads
  **kadang memuat Teratas dulu** walau URL `filter=recent` → scraper menyaring
  setiap respons dengan `parser.search_sort_matches`.
- Urutan Terbaru **tidak mutlak** (postingan baru bisa muncul di awal halaman 2)
  → anti-duplikat lewat `post_id`, incremental berhenti hanya jika **satu halaman
  penuh** sudah ada di database.
- Halaman berikutnya baru dimuat saat dekat dasar halaman (satu halaman
  20 postingan bergambar ±9.000–15.000 px) → scroll "kosong" hanya dihitung saat
  dekat dasar (`guard.next_empty_scrolls`).
- Form permintaan berisi token sesi (`fb_dtsg`, `lsd`, `jazoest`, ...). **Hanya
  field `variables`** yang dibaca & disimpan (tanpa flag `__relay_internal__*`).
- `media_type`: 1 foto, 2 video, 8 carousel, 19 teks. Postingan tanpa caption
  bisa berupa **quote** → `quoted_post_id`.
- Ada query lain yang ikut muncul saat mouse melayang (hovercard, composer
  "ViewerQuery"). Itu hanya pembacaan data; scraper **tidak pernah klik/mengetik**.
- `pbpaste` di shell tanpa locale UTF-8 merusak emoji → `LANG=en_US.UTF-8 pbpaste`.

## 5. Perintah yang sudah berfungsi

```bash
uv run python -m scraper check                      # buka threads.com di Brave (profil sementara, tanpa login)
uv run python -m scraper check --session            # cek profil scraper masih login (✅/❌)
uv run python -m scraper login                      # login manual sekali; tekan Enter di terminal setelah selesai
uv run python -m scraper run --tag foodthreads      # scrape tag (Terbaru), simpan mentah + ke database
                                                    # ditolak saat cooldown (jam operasi & kuota harian sedang dimatikan)
uv run python -m scraper run --tag foodthreads --limit 20   # batasi postingan sekali jalan
uv run python -m scraper run --tag foodthreads --sort top   # tab Teratas
uv run python -m scraper run --tag foodthreads --full       # matikan berhenti-incremental
uv run python -m scraper run --tag foodthreads --since 2026-11-01   # berhenti di data sebelum 1 Nov
uv run python -m scraper run                        # semua target aktif di config/targets.yaml (acak, maks. 5,
                                                    # satu sesi browser, jeda 1–3 menit, SATU jatah kuota)
uv run python -m scraper run --limit 10             # sama, max_posts 10 untuk semua target
uv run python -m scraper import-raw [data/raw/<run>...]     # parse ulang data mentah ke database (tanpa browser)
uv run python -m scraper export [--format csv|json] [--tag foodthreads]   # ke data/exports/ (tanpa browser)
uv run python -m scraper run --tag foodthreads --export json|none   # timpa auto_export (settings: csv) sekali jalan
uv run python -m scraper run --search "salt bread" --limit 20      # pencarian kata kunci (spec 0005)
uv run python -m scraper status [--runs 10]                         # tanpa browser: boleh run? run terakhir,
                                                    # postingan per target, peringatan (spec 0006)
```

Opsi `--browser brave|chrome` tersedia di `check`, `login`, `run`.
Pemeriksaan kualitas (wajib lolos sebelum fase dianggap selesai):

```bash
uv run ruff format . && uv run ruff check . && uv run pyright && uv run pytest --cov=scraper
```

Status saat ini: **443 tes lolos**, ruff & pyright bersih. Cakupan 100% untuk
`parser.py`, `guard.py`, `targets.py`, `settings.py`, `status.py`, `storage.py`, `notify.py`, `paths.py`, `errors.py`.

## 6. Struktur kode (`scraper/`)

| Modul | Isi | Jenis |
|---|---|---|
| `main.py` | CLI: `check`, `login`, `run`, `import-raw`, `export`, `status` (`run_status`: tanpa browser, tidak membuat database bila belum ada); logging ke `logs/`. `plan_jobs` (acak + batas target), `run_guarded`: gerbang keamanan → catat run → cooldown/notifikasi → export otomatis (`auto_export` / `--export`, satu file `_run` per tag berisi hanya postingan run itu lewat `RunSummary.post_ids`, hanya run `ok`) | pinggir + murni |
| `runner.py` | `run_targets`: buka browser sekali, cek login, lalu tiap target [jeda antar target + cek jam (mulai target ke-2) → buka URL → loop: drain respons → saring urutan → simpan mentah + DB → cek bahaya & berhenti (incremental, `since`, ...) → scroll] | pinggir |
| `browser.py` | Buka Brave/Chrome: profil sementara (`read_page_title`) atau profil tetap (`open_profile_browser`), `no_viewport=True` | pinggir |
| `login.py` | `run_login`, `run_session_check`, `session_state` (murni) | pinggir + murni |
| `collector.py` | `tag_url`, listener respons GraphQL di level BrowserContext, `drain` | pinggir |
| `human.py` | Jeda acak, scroll 2–4 putaran roda 250–600 px, jeda baca ±15%, `is_near_bottom` | pinggir + murni |
| `guard.py` | `url_danger`, `status_danger`, `Progress`, `stop_reason`, `next_empty_scrolls`, `page_fully_known`, `health_danger`, `next_failed_in_row`; gerbang: `RunRecord`, `history_from_runs`, `gate_reason`, `pick_cooldown_until`, `active_hours_reason`; Fase 7: `plan_targets`, `since_start`, `page_older_than` | **murni** |
| `status.py` | Teks perintah `status`: `describe_gate` (memakai `gate_reason` yang sama dengan `run`), `describe_runs`, `describe_targets`, `status_warnings`, `status_report`; `TargetStats` | **murni** |
| `parser.py` | `friendly_name`, `request_variables`, `compact_variables`, `parse_body`, `search_sort_matches`, `Post`, `parse_post`, `parse_search_page` | **murni** |
| `storage.py` | Data mentah, SQLite (`connect` + `migrate`, `upsert_posts`, `known_post_ids`), riwayat run (`start_run`, `finish_run`, `recent_runs` → `RunRecord` lengkap dengan pesan & jumlah), `target_stats`, `import_run_dir`, export CSV/JSON | pinggir + murni |
| `notify.py` | Notifikasi macOS lewat `osascript` (teks sebagai argumen); gagal → peringatan di log saja | pinggir + murni |
| `settings.py` | Baca & validasi `config/settings.yaml` → `Settings` (frozen) | murni + baca file |
| `targets.py` | Baca & validasi `config/targets.yaml` → `TagTarget`; `normalize_tag`, `make_job` (batas final per target) | murni + baca file |
| `paths.py` | Lokasi folder proyek | konstanta |
| `errors.py` | `ScraperError`, `ConfigError`, `BrowserNotFoundError`, `BrowserLaunchError`, `SessionError`, `NotLoggedInError`, `DatabaseError`, `ParseError`, `GuardTripped` | — |

Tes di `tests/` memakai respons asli `tests/fixtures/tag_recent_scroll_{1,2}.json`
(40 postingan foodthreads). **Tidak ada tes yang menyentuh threads.com.**
`tests/test_safety_flow.py` mensimulasikan "halaman login muncul → cooldown →
run ditolak → boleh lagi setelah cooldown" dengan halaman palsu & jam palsu.

## 7. Pengaturan & data saat ini

`config/settings.yaml`:

```yaml
browser: brave
delays:
  action_seconds: [3, 8]
  scroll_seconds: [2, 6]
limits:
  tag:
    max_posts: 30                 # tanpa batas atas (keputusan pengguna 2026-12-02)
    max_scrolls: 40               # batas atas 100
    max_minutes: 8                # tanpa batas atas (keputusan pengguna 2026-12-02)
    stop_after_empty_scrolls: 3   # batas atas 20; jeda minimal 1 detik
safety:                           # Fase 6, docs/specs/0003
  active_hours: false             # MATI (run manual); nyala mis. [8, 22] = hanya 08.00–22.00
  max_runs_per_day: false         # MATI (run manual); nyala mis. 3 (batas atas 6)
  cooldown_hours: [24, 48]        # acak setelah tanda bahaya (minimal 24)
  max_consecutive_errors: 3       # respons tanpa data berturut-turut -> bahaya
  max_targets_per_run: 5          # target per run (Fase 7)
# delays.between_targets_seconds: [60, 180]  -> jeda antar target (Fase 7)
```

Kondisi berhenti per tag (mana yang lebih dulu): batas postingan, satu halaman
penuh sudah di database (incremental), `has_next_page = false`, 3 scroll kosong
di dasar halaman, batas scroll, batas waktu. Tanda bahaya (URL login/challenge/
checkpoint/suspended, HTTP 401/403/429, 3 respons berturut-turut tanpa data,
atau data tidak muncul sama sekali) → berhenti, screenshot ke `logs/danger_*.png`,
`GuardTripped`, **cooldown acak 24–48 jam** dicatat di tabel `runs`, notifikasi
macOS berbunyi, tidak diulang. Selama cooldown `run` langsung ditolak tanpa
membuka browser. Tidak ada opsi untuk melewati cooldown (sengaja).

Data (semua di `.gitignore`; angka terbaru selalu bisa dilihat lewat `status`):
- `data/threads.db` (versi 2) — **370 postingan** per 2026-12-09: `tag:foodthreads` 191,
  `tag:momthreads` 20, `search:bakery` 49, `search:salt bread` 41, `search:matcha` 38,
  `search:pistachio` 31. Tabel `runs` berisi 8 run, semuanya `ok`, tanpa cooldown.
- `data/exports/` — CSV per run (akhiran `_run`) dan export manual.
- `data/raw/` — satu folder per target per run (2–8 Des 2026).
- `logs/run_*.log` — log tiap run.

Riwayat akses ke Threads asli dengan akun cadangan: 4 run kecil pada 2026-12-02
12:11–12:17 WIB (sebelum tabel `runs`), lalu 8 run tercatat (2 Des: 2 run tag;
3 Des: 3 run kata kunci; 8 Des: 3 run kata kunci, ≤ 2 menit masing-masing),
ditambah beberapa `check`/`check --session`. Tidak ada tanda bahaya. Aturan: uji coba langsung harus sedikit & kecil
(`--limit`), paling banyak beberapa per hari. Run sebelum Fase 6 **tidak**
tercatat di tabel `runs` (kuota harian mulai dihitung dari run berikutnya).
Fase 6 dikerjakan **tanpa** membuka Threads sama sekali.

## 8. Yang BELUM dikerjakan (berdasarkan PLAN.md)

### Fase 6 — Lapisan keamanan ✅ (2026-12-02)
Selesai: gerbang `run` (cooldown → jam operasi → kuota), tabel `runs` (database
versi 2), cooldown acak 24–48 jam setelah tanda bahaya, `notify.py`, berhenti
setelah 3 respons berturut-turut tanpa data / data tidak muncul sama sekali.
Detail & alasan: [docs/specs/0003](docs/specs/0003-safety-layer.md).
Belum dicoba di run sungguhan (sengaja, untuk menghemat kuota akun cadangan):
cukup perhatikan pesan & notifikasi pada run langsung berikutnya.

### Fase 7 — Banyak target ✅ (2026-12-02, jenis tag)
Selesai: `config/targets.yaml` (isi awal: `foodthreads` saja), `run` tanpa `--tag`,
urutan acak, maks. 5 target, satu sesi browser, jeda 1–3 menit, jam operasi dicek
lagi sebelum tiap target, satu run = satu jatah kuota, `since` (file & `--since`),
`max_posts` per target, `enabled: false`. Detail: [docs/specs/0004](docs/specs/0004-multi-target.md).
`run_targets` sudah dicoba dengan browser palsu yang memutar ulang fixture (di luar
test suite); **belum** dicoba di Threads sungguhan dengan >1 target.
- [x] Jenis target `search` (kata kunci, 2026-12-03, [docs/specs/0005](docs/specs/0005-keyword-search.md)):
      `run --search "salt bread"`, `type: search` di targets.yaml, `limits.search`,
      `export --search`. Halaman 1 (4 postingan) dibaca dari blok preloader HTML lewat
      `collector.read_preloader_scripts` + `parser.preloaded_search_page`; halaman
      berikutnya dari `BarcelonaSearchResultsRefetchableQuery` (10 per halaman).
      Rekaman `page_NNN.json` kini membawa `target` dan `source` (`html`/`graphql`).
- [x] Uji langsung kecil (2026-12-03 02:24 WIB, run 3, `--limit 10`): `page_001.json`
      `"source": "html"` 4 postingan, halaman 2–3 dari `query` (`recent: 1`), 19 postingan unik,
      tanpa peringatan, tanpa token di data mentah, export CSV 19 baris. Halaman 2 `query`
      ternyata **mengulang 4 postingan halaman 1** (ditangani anti-duplikat `post_id`).
- [ ] Jenis target `profile` (`@username`) dan `post` (+ balasan) + `limits.profile`:
      **pengguna** perlu eksplorasi DevTools dulu di Brave pribadi (seperti Fase 2):
      friendly name, contoh JSON → `tests/fixtures/`. Saat ini ditolak dengan pesan jelas.

### Fase 8 — Jadwal otomatis (⏸ ditunda 2026-12-02, run manual dulu)
- [ ] `launchd` plist di `~/Library/LaunchAgents/` menjalankan run 1–3x sehari
      pada jam acak dalam jam operasi (path lengkap ke `uv` & folder proyek).
- [ ] Laptop tidak boleh sleep saat jadwal. Kriteria: jalan sendiri 3 hari berturut-turut.
- [ ] Butuh keputusan pengguna: **seberapa sering** (PLAN bagian 8 no. 3).

### Fase 9 — Perawatan
- [x] Perintah `status` (2026-12-09, [docs/specs/0006](docs/specs/0006-status-command.md)):
      boleh run sekarang? (gerbang yang sama dengan `run`), `--runs N` run terakhir,
      postingan per target, peringatan (bahaya/error terakhir, run `ok` tanpa postingan,
      run `running` yang tidak pernah selesai). Dicoba pada database asli: 370 postingan,
      8 run, tanpa peringatan. Tidak membuka browser.
- [ ] Panduan saat Threads berubah (parser 0 postingan → ambil contoh JSON baru → perbarui parser + tes).
- [x] `README.md` panduan penggunaan (manual run, jumlah postingan, target tag, export, ganti akun, cooldown). Dibuat 2026-12-02.

### Pertanyaan terbuka / opsional
- Urutan **Teratas**: query sudah dikenali (`recent: 0`) tapi belum diuji khusus.
- `thread_items` berisi >1 item (utas berantai) belum pernah muncul; parser
  hanya mengambil item pertama.
- Riwayat like dari waktu ke waktu belum disimpan (desain tabel `post_stats` ada di spec 0002).
- Keputusan pengguna yang masih terbuka (PLAN bagian 8): kebutuhan data khusus
  (no. 2), frekuensi terjadwal (no. 3, sementara manual), Google Sheets/dashboard (no. 5).

## 9. Hal yang perlu diingat sesi berikutnya

- Bahasa percakapan: dokumen & pesan CLI berbahasa **Indonesia**; pada sesi 2026-12-09
  pengguna menulis dalam bahasa Inggris, jadi ikuti bahasa yang dipakai pengguna.
  Pengguna pemula → instruksi langkah demi langkah.
- Awal sesi: jalankan `uv run python -m scraper status` untuk melihat keadaan terkini.
- Perintah interaktif (`login`) harus dijalankan **pengguna sendiri** di terminal.
- Jangan membuka threads.com dengan alat lain selain scraper ini; jangan
  menjalankan run langsung berkali-kali hanya untuk debugging — pakai data di
  `data/raw/` + `import-raw` dan fixtures.
- Jangan pernah menyimpan/menampilkan nilai cookie atau token; jangan menyalin
  `browser_profile/`.
- Setiap perubahan struktur: perbarui PLAN.md (bagian 3), AGENTS.md, spec terkait,
  dan **file ini**.

## 10. Peta dokumen

| File | Isi |
|---|---|
| [PLAN.md](PLAN.md) | Rencana lengkap: alur, teknologi, struktur, model data, keamanan, fase 1–9, keputusan |
| [AGENTS.md](AGENTS.md) | Aturan kode & perintah untuk asisten AI (dimuat otomatis lewat CLAUDE.md) |
| [docs/specs/0001-tag-search-response.md](docs/specs/0001-tag-search-response.md) | Struktur respons pencarian tag, urutan, paginasi |
| [docs/specs/0002-database-and-export.md](docs/specs/0002-database-and-export.md) | Skema SQLite, aturan upsert, incremental, export, import-raw |
| [docs/specs/0003-safety-layer.md](docs/specs/0003-safety-layer.md) | Gerbang run, tanda bahaya, cooldown, kuota, tabel `runs`, notifikasi |
| [docs/specs/0004-multi-target.md](docs/specs/0004-multi-target.md) | `targets.yaml`, satu run banyak target, aturan `since` |
| [docs/specs/0005-keyword-search.md](docs/specs/0005-keyword-search.md) | Target kata kunci (`search`): halaman 1 dari blok preloader HTML |
| [docs/specs/0006-status-command.md](docs/specs/0006-status-command.md) | Perintah `status`: isi, peringatan, aturan |
| `HANDOFF.md` (file ini) | Status terkini & daftar pekerjaan berikutnya |
