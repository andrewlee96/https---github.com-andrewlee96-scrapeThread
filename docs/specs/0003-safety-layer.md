# 0003 — Lapisan keamanan: cooldown, kuota harian, jam operasi, notifikasi

Status: **dipakai sejak Fase 6** (2026-12-02).
Kode: `scraper/guard.py` (keputusan murni), `scraper/storage.py` (tabel `runs`),
`scraper/notify.py`, `scraper/runner.py` (tanda bahaya selama run),
`scraper/main.py` (`run_guarded`: menjalankan keputusan).

## Pembagian tugas

| Bagian | Tugas |
|---|---|
| `guard.py` | **Hanya memutuskan**: `gate_reason` (boleh mulai?), `health_danger` (data tidak muncul?), `url_danger`/`status_danger`, `pick_cooldown_until`, `history_from_runs`. Tanpa file/browser/jam sistem |
| `storage.py` | Tabel `runs`: `start_run`, `finish_run`, `recent_runs` |
| `runner.py` | Selama run: tanda bahaya → screenshot `logs/danger_*.png` → `GuardTripped` |
| `main.py` | Sebelum run: cek gerbang. Sesudah: catat hasil, pasang cooldown, kirim notifikasi |
| `notify.py` | Notifikasi macOS lewat `osascript`; gagal → hanya peringatan di log |

## Gerbang sebelum `run` (`gate_reason`, urutan pengecekan)

1. **Cooldown**: ada `cooldown_until` di riwayat yang belum lewat → ditolak,
   pesan menyebut jam selesai & sisa waktu.
2. **Jam operasi**: jam laptop harus di `[mulai, selesai)` (`safety.active_hours`,
   bawaan 08.00–22.00; 22.00 tepat sudah ditolak).
3. **Kuota harian**: jumlah run yang **dimulai** pada tanggal laptop hari ini
   (apa pun hasilnya: ok, error, bahaya, dibatalkan, crash) < `safety.max_runs_per_day`
   (bawaan 3, batas atas 6).

**Mode manual (2026-12-02):** `active_hours: false` dan/atau `max_runs_per_day: false`
di `settings.yaml` mematikan pengecekan no. 2 dan/atau no. 3 (`Safety` berisi `None`).
Kosong/tidak ada tetap berarti nilai bawaan. Jam operasi yang mati juga tidak dicek lagi
antar target. **Cooldown (no. 1) dan tanda bahaya tidak bisa dimatikan.** Saat ini
`settings.yaml` proyek memakai mode manual karena pengguna menjalankan `run` sendiri.

Run yang ditolak **tidak** dicatat sebagai run (tidak memakan kuota), hanya ditulis
di log & stderr, kode keluar 1. Browser tidak dibuka sama sekali.
Tidak ada opsi untuk melewati gerbang (aturan proyek: jangan mengakali guard).

## Tanda bahaya (run berhenti + cooldown)

| Tanda | Diputuskan oleh |
|---|---|
| URL berisi `/login`, `/challenge`, `/checkpoint`, `/suspended`, `/accounts/disabled` | `url_danger` |
| Respons GraphQL HTTP 401 / 403 / 429 | `status_danger` |
| `max_consecutive_errors` (bawaan 3) respons pencarian berturut-turut **tidak terbaca** (`ParseError`) atau **tanpa postingan** | `health_danger` + `next_failed_in_row` |
| Run akan berhenti normal tetapi **belum ada satu pun** respons pencarian yang tertangkap | `health_danger(stopping=True)` |

Respons urutan lain (Teratas saat meminta Terbaru) dihitung sebagai "data datang"
untuk aturan terakhir: itu bukan tanda blokir.

Tindakan: log ERROR → screenshot → `GuardTripped` → `main.py` memilih
`cooldown_until = sekarang + acak(safety.cooldown_hours)` (bawaan 24–48 jam,
minimal 24, maksimal 168) → catat di `runs` → notifikasi dengan bunyi → pesan
ke pengguna. **Tidak pernah diulang otomatis.** Checkpoint diselesaikan pengguna
sendiri lewat `login` (perintah `login` dan `check` tidak dijaga gerbang).

Error biasa (mis. `NotLoggedInError`, Playwright gagal) → outcome `error`,
notifikasi tanpa bunyi, **tanpa** cooldown. Ctrl+C → outcome `interrupted`.

## Tabel `runs` (`PRAGMA user_version = 2`)

| Kolom | Tipe | Isi |
|---|---|---|
| `run_id` | INTEGER PK AUTOINCREMENT | |
| `target` | TEXT | mis. `tag:foodthreads`; banyak target: `tag:a,tag:b` (spec 0004) |
| `started_at` | TEXT | ISO 8601 **dengan offset** zona waktu laptop, mis. `2026-12-02T10:00:00+07:00` |
| `finished_at` | TEXT NULL | NULL selama berjalan / jika crash |
| `outcome` | TEXT | `running`, `ok`, `danger`, `error`, `interrupted` |
| `message` | TEXT NULL | alasan berhenti atau pesan error |
| `unique_posts`, `new_posts` | INTEGER NULL | hanya untuk `ok` |
| `cooldown_until` | TEXT NULL | hanya untuk `danger`; ISO 8601 dengan offset |

- Baris dibuat **sebelum** browser dibuka (`running`), jadi run yang crash tetap
  terhitung di kuota.
- Status cooldown = `cooldown_until` terbesar di 50 run terakhir (jauh lebih dari
  6 run/hari × 7 hari maksimal cooldown).
- Tabel ini juga sumber data perintah `status` (Fase 9).

### Migrasi

`storage.MIGRATIONS[i]` membawa database dari versi `i` ke `i + 1`; `connect()`
menjalankan yang belum. Versi 1 → 2 hanya `CREATE TABLE IF NOT EXISTS runs`
(postingan tidak berubah). Database dengan versi lebih tinggi dari kode → `DatabaseError`.

## Pengaturan (`config/settings.yaml`)

```yaml
delays:
  between_targets_seconds: [60, 180]   # Fase 7
safety:
  active_hours: [8, 22]       # jam bulat 0–24, mulai < selesai; false = mati
  max_runs_per_day: 3         # 1–6; false = mati
  cooldown_hours: [24, 48]    # 24–168
  max_consecutive_errors: 3   # 1–10
  max_targets_per_run: 5      # 1–10, Fase 7
```

## Diuji tanpa membuka Threads

`tests/test_safety_flow.py` mensimulasikan kriteria selesai Fase 6: halaman login
muncul (`FakePage` di `/login/`) → run berhenti, screenshot, cooldown, notifikasi
→ `run` ditolak 1 jam dan 23 jam 59 menit kemudian tanpa membuka browser →
setelah cooldown lewat, run berjalan lagi. Juga: kuota harian, jam operasi,
error tanpa cooldown, Ctrl+C, migrasi database versi 1.
