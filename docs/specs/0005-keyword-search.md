# 0005. Target pencarian kata kunci (`type: search`)

**Date**: 2026-12-03
**Status**: Accepted

## Summary

Spec ini menambah jenis target baru: pencarian **kata kunci** biasa di Threads
(misalnya "salt bread"), selain pencarian tag yang sudah ada. Datanya berbentuk sama
dengan pencarian tag, jadi parser, database, dan export dipakai ulang. Bedanya,
halaman pertama (4 postingan teratas) tidak datang lewat respons `query`, melainkan
tertanam di HTML halaman, sehingga scraper perlu membaca satu blok data dari halaman
itu (tanpa pernah menyimpan HTML-nya). Tidak ada perubahan struktur database.

## Context

Scraper saat ini hanya mengenal target `tag` (spec 0001, 0004). Pengguna ingin
mengumpulkan hasil pencarian kata kunci seperti
`https://www.threads.com/search?q=salt%20bread&serp_type=default`. Nilai `--tag`
tidak bisa dipakai: tag hanya boleh huruf, angka, dan garis bawah, dan halaman tag
(`serp_type=tags`) berbeda isinya dari pencarian kata kunci.

Eksplorasi manual 2026-12-03 (fixture `tests/fixtures/keyword_*.json`) menemukan:

- Halaman 2 dan seterusnya datang lewat `BarcelonaSearchResultsRefetchableQuery`,
  bentuk `data.searchResults` sama dengan tag, **10 hasil per halaman** (tag: 20).
  `variables` berisi `query` (kata kunci), `search_surface: "default"`, `tagID: null`,
  dan `recent` 1 (Recent) atau 0 (Top), sama seperti tag.
- **Halaman 1 tidak pernah diminta lewat `query`** (tidak ada `after: null`). Ia
  tertanam di HTML, di blok `<script type="application/json">` berisi panggilan
  `RelayPrefetchedStreamCache` → `next` dengan id
  `adp_BarcelonaSearchResultsQueryRelayPreloader_<angka>`, hasilnya di
  `__bbox.result` = `{data: {searchResults}, extensions}`. Isinya hanya **4 postingan**,
  `end_cursor` = `streaming:<a>:<b>:1`, persis cursor yang lalu dipakai `query`
  halaman 2.
- Blok preloader itu bersih dari token. Blok `<script>` lain di HTML yang sama berisi
  token login (`DTSGInitialData`, `LSD`, `jazoest`, data akun), jadi HTML utuh tidak
  boleh dibaca ke file mana pun.
- `&filter=recent` di URL membuka tab Recent. Tanpa itu tab Top yang terbuka.
- Hasil tidak selalu menyebut kata kuncinya di teks (6 dari 9 di satu contoh).
- Urutan Recent tidak mutlak (halaman 1 diawali postingan 1 Desember sebelum
  postingan 2 Desember), sama dengan temuan tag.

Tanpa keputusan ini, kata kunci tidak bisa di-scrape sama sekali. Bila halaman 1
diabaikan, 4 postingan terbaru di setiap run selalu hilang.

## Requirements

**User stories**:
- Sebagai pengguna, aku ingin menjalankan `run --search "salt bread"` supaya hasil
  pencarian kata kunci tersimpan di database seperti hasil tag.
- Sebagai pengguna, aku ingin mencampur target tag dan kata kunci di
  `config/targets.yaml` supaya satu run memproses keduanya.
- Sebagai pengguna, aku ingin hasil kata kunci ikut export otomatis per target.

**Acceptance criteria**:
- **AC-1**: `run --search "salt bread"` membuka
  `https://www.threads.com/search?q=salt%20bread&serp_type=default&filter=recent`,
  melewati gerbang yang sama (cooldown, jam operasi, kuota; spec 0003), dan mencatat
  satu baris `runs` dengan target `search:salt bread`.
- **AC-2**: Halaman 1 dari blok preloader HTML disimpan: postingannya masuk database
  dengan `source_target = search:salt bread`, dan `page_001.json` hanya berisi
  `{data, extensions}` dari blok itu plus metadata. HTML utuh dan token tidak pernah
  ditulis ke disk atau log.
- **AC-3**: Halaman berikutnya dari `BarcelonaSearchResultsRefetchableQuery` disimpan;
  respons yang `variables.recent`-nya tidak cocok dengan `sort` target dilewati.
- **AC-4**: Bila blok preloader tidak ditemukan atau tidak terbaca, run tetap lanjut
  dengan respons `query`, mencatat peringatan di log, dan **tidak** dianggap tanda
  bahaya (tanpa cooldown).
- **AC-5**: `targets.yaml` menerima `type: search` dengan `query` (wajib), `sort`,
  `max_posts`, `since`, `enabled`. Kolom tidak dikenal ditolak; pasangan
  `(query, sort)` ganda ditolak; `query` disimpan **persis seperti diketik**;
  `query` kosong, hanya spasi, lebih dari 100 karakter, atau berisi karakter kontrol
  (mis. baris baru) ditolak dengan `ConfigError` yang menyebut posisinya.
- **AC-6**: Target tag dan kata kunci bisa dicampur dalam satu run: satu sesi browser,
  satu jatah kuota, `runs.target` mis. `tag:foodthreads,search:salt bread`.
- **AC-7**: Batas target kata kunci diambil dari `limits.search` di `settings.yaml`
  (bila tidak ada: sama dengan bawaan tag). `--limit` dan `max_posts` target tetap
  menimpa seperti pada tag.
- **AC-8**: Semua postingan yang Threads tampilkan disimpan, termasuk yang teksnya
  tidak memuat kata kunci.
- **AC-9**: Mode incremental hanya berhenti bila satu halaman `query` penuh sudah
  ada di database; halaman 1 dari HTML (4 postingan) tidak pernah memicunya. Aturan
  `since` sama dengan tag.
- **AC-10**: Export otomatis menulis `posts_search-salt_bread_<waktu>_run.csv` berisi
  hanya postingan run itu untuk target itu. `export --search "salt bread"` menulis
  semua postingan target itu. `--tag` bersama `--search` ditolak, di `run` maupun
  `export`.
- **AC-11**: `import-raw` membangun ulang folder run kata kunci ke target
  `search:salt bread` (dibaca dari rekaman halaman), dan folder tag lama tetap
  terimpor seperti sebelumnya.
- **AC-12**: `run --search "salt bread" --sort top` membuka URL tanpa `filter=recent`
  dan menyimpan hasil Top.
- **AC-13**: Perilaku target tag tidak berubah (semua tes yang ada tetap lulus).

## Options considered

### Option 1: Perluas jalur tag yang ada dengan jenis target

Satu jalur scrape untuk semua jenis target. Target membawa URL, nama, dan slug
sendiri; runner, parser, database, dan export dipakai bersama. Halaman 1 kata kunci
ditambahkan sebagai langkah khusus.

**Pros**: tidak ada kode ganda; gerbang, tanda bahaya, dan kuota otomatis berlaku
sama; sesuai aturan "satu sesi browser untuk semua target".
**Cons**: perlu mengganti nama beberapa tipe (`TagTarget`/`TagJob`) dan menyentuh
banyak modul sekaligus.

### Option 2: Jalur terpisah khusus kata kunci

Salin `_scrape_tag` menjadi `_scrape_search` dan modul target tersendiri.

**Pros**: kode tag tidak tersentuh, risiko regresi kecil.
**Cons**: dua salinan logika berhenti, tanda bahaya, dan penyimpanan yang akan
menyimpang seiring waktu; target campuran dalam satu run jadi rumit.

### Option 3: Ubah kata kunci menjadi tag

Petakan "salt bread" ke `#saltbread`.

**Pros**: nol kode baru.
**Cons**: halaman tag berbeda isinya dari pencarian kata kunci; data yang
dikumpulkan bukan yang diminta pengguna.

## Decision

**Chosen option**: Option 1: perluas jalur tag yang ada dengan jenis target.

Tambah target `search` di samping `tag`, dengan halaman 1 dibaca dari blok preloader
di DOM (struktur halaman) lewat `page.evaluate`, dan halaman berikutnya lewat
penangkapan respons `query` yang sudah ada.

Keputusan kecil yang aku ambil (pilihan, alasan, pilihan kedua):

- **Cara membaca halaman 1**: `page.evaluate` mengambil hanya teks
  `script[type="application/json"]` yang memuat `BarcelonaSearchResultsQueryRelayPreloader`,
  lalu fungsi murni di `parser.py` mencari `result` yang memuat `data.searchResults`.
  Alasan: sama persis dengan yang diverifikasi manual, dan HTML penuh berisi token
  tidak pernah masuk ke Python. Kedua: membaca isi respons dokumen
  (`response.text()`), ditolak karena seluruh HTML bertoken ikut terbaca.
- **Urutan halaman 1**: dianggap sesuai URL (`filter=recent` = Recent), tanpa
  penyaring `variables.recent` (blok preloader tidak membawa `variables`). Alasan:
  eksplorasi menunjukkan tab dan cursor lanjutan (`recent: 1`) cocok. Kedua: membuang
  halaman 1 bila respons `query` berikutnya beda urutan, ditolak karena rumit untuk
  manfaat kecil.
- **Halaman 1 dan incremental**: tidak memicu berhenti incremental (AC-9). Alasan: 4
  postingan terlalu sedikit untuk urutan Recent yang tidak mutlak. Kedua: disamakan
  dengan halaman lain, ditolak.
- **Slug untuk folder dan nama file**: `search-` + kata kunci dengan setiap karakter
  selain huruf, angka, dan garis bawah diganti `_` (berurutan digabung), paling
  panjang 60 karakter: `search-salt_bread`. Target asli disimpan di rekaman halaman
  supaya `import-raw` tidak bergantung pada slug. Kedua: memakai kata kunci mentah di
  nama folder, ditolak karena spasi dan karakter khusus.
- **Kata kunci persis**: tidak dikecilkan dan spasinya tidak dirapikan (pilihan
  pengguna). Hanya ditolak bila tidak valid (AC-5).
- **Exact match**: tidak didukung; URL tidak memuat `exact_match` (bawaan Threads
  `false`).
- **Pencarian tag**: tidak diubah; kemungkinan halaman 1 tag juga ada di HTML dicatat
  di Follow-up.

## Rationale

Bentuk `data.searchResults`, nama query halaman berikutnya, dan penanda `recent`
sama persis dengan tag, sehingga satu jalur cukup; dua jalur hanya menggandakan
logika keamanan yang paling penting untuk tidak menyimpang (spec 0003). Satu sesi
browser untuk semua target juga aturan proyek, yang jauh lebih mudah dipenuhi bila
runner tidak membedakan jenis kecuali di langkah halaman 1.

Membaca halaman 1 dari DOM lewat filter penanda menjaga aturan "jangan simpan token":
yang keluar dari browser hanya blok yang sudah terbukti bersih. Melewatkannya akan
membuang tepat postingan yang paling dicari di tab Recent.

## Feature design

**Data model sketch**: tidak ada perubahan skema SQLite (`PRAGMA user_version` tetap).

| Bentuk | Perubahan |
|---|---|
| `posts.source_target` | nilai baru `search:<kata kunci persis>` |
| `runs.target` | bisa memuat `search:<kata kunci>`, dipisah koma dengan target lain |
| Rekaman `data/raw/<waktu>_<slug>/page_NNN.json` | tambah `target` (mis. `search:salt bread`) dan `source` (`"html"` atau `"graphql"`). Halaman HTML: `friendly_name` = `BarcelonaSearchResultsQueryRelayPreloader`, `variables` = `null`, `body` = `{data, extensions}` |
| `settings.yaml` | bagian `limits.search` (kolom sama dengan `limits.tag`) |
| `targets.yaml` | item `type: search`, `query`, `sort`, `max_posts`, `since`, `enabled` |

Tipe di kode (frozen dataclass):
- `SearchTarget(query: str, sort, max_posts: int | None, since: date | None)`,
  `name` = `search:<query>`, `slug` = `search-<aman>`, `url` = URL pencarian.
- `TagTarget` mendapat `slug` (= tag, supaya nama file export lama tidak berubah) dan `url`.
- `Target = TagTarget | SearchTarget`; `TagJob` menjadi `Job(target: Target, limits)`.

**API surface** (perintah CLI):

| Perintah | Input | Hasil | Error |
|---|---|---|---|
| `run --search Q` | `Q` (wajib), `--sort`, `--since`, `--limit`, `--full`, `--export`, `--browser` | satu run, target `search:Q` | `--tag` bersama `--search` → `ConfigError`; `Q` tidak valid → `ConfigError` |
| `run` (tanpa `--tag`/`--search`) | `targets.yaml` berisi `tag` dan/atau `search` | satu run, target campuran | validasi `targets.yaml` |
| `export --search Q` | `Q`, `--format`, `--output` | semua postingan `search:Q` | `--tag` bersama `--search` → `ConfigError` |

**Value sourcing**:

| Aksi | Nilai | Sumber |
|---|---|---|
| buka halaman | URL | `https://www.threads.com/search?q=` + `quote(query)` + `&serp_type=default` + (`&filter=recent` bila `sort = recent`) |
| buka halaman | `query` | `--search` atau `targets.yaml` `query`, persis |
| halaman 1 | postingan | teks `<script type="application/json">` yang memuat penanda preloader, lewat `page.evaluate` |
| halaman 1 | urutan | `sort` target (URL), bukan `variables` |
| halaman 2+ | postingan, cursor, `has_next_page` | respons `BarcelonaSearchResultsRefetchableQuery` (`data.searchResults`) |
| halaman 2+ | cocok urutan | `variables.recent` (`parser.search_sort_matches`) |
| batas | `max_posts` dst. | `--limit` > `max_posts` target > `limits.search` > bawaan tag |
| simpan | `source_target` | `target.name` |
| simpan | folder run, nama file export | `target.slug` |
| `import-raw` | target | `record["target"]`; bila tidak ada, dari nama folder (folder tag lama) |

**Key invariants**:
- Teks HTML utuh tidak pernah masuk ke Python, file, atau log; hanya blok preloader.
- Satu run = satu baris `runs` = satu jatah kuota, berapa pun jenis targetnya.
- Gerbang dan tanda bahaya (spec 0003) berlaku sama untuk `search`.
- `post_id` tetap satu satunya identitas; postingan yang muncul di tag dan kata kunci
  tetap satu baris dengan `source_target` dari penemuan pertama (spec 0002).

**Security model**: tidak ada akun atau peran baru. Hanya blok preloader yang keluar
dari browser; blok `<script>` lain (berisi token) tidak dibaca. Fixture uji sudah
dicek bebas token.

**Configuration required**: tidak ada env var baru. `limits.search` opsional di
`config/settings.yaml`.

**Critical test scenarios**:
- Happy path: blok preloader dari `keyword_recent_page_1.html_script.json` diubah
  jadi 4 postingan; `keyword_recent_page_2.json` jadi 10 postingan; keduanya
  `source_target = search:salt bread`, verifies **AC-2**, **AC-3**, **AC-8**.
- Daftar teks script tanpa penanda atau JSON rusak → `None`, run lanjut dengan
  peringatan, tanpa cooldown, verifies **AC-4**.
- Respons Top (`keyword_top_page_2.json`, `recent: 0`) dilewati untuk target Recent,
  verifies **AC-3**.
- `targets.yaml`: query kosong, hanya spasi, 101 karakter, berisi baris baru, kolom
  tidak dikenal, pasangan ganda → `ConfigError` dengan posisi, verifies **AC-5**.
- Run campuran tag + kata kunci lewat `run_targets` palsu: satu baris `runs`, label
  gabungan, export `_run` per target, verifies **AC-6**, **AC-10**.
- `import-raw` folder `..._search-salt_bread` dengan `target` di rekaman → target
  benar; folder tag lama tanpa `target` → tetap benar, verifies **AC-11**.
- Halaman HTML yang semua postingannya sudah ada tidak menghentikan run, verifies **AC-9**.

## Build plan

Pendekatan: tidak tercatat di proyek, jadi diasumsikan Tracer Bullet (satu jalur
ujung ke ujung dulu, lalu ditebalkan).

1. Fungsi murni URL dan validasi kata kunci, `SearchTarget`, `Target`, `Job`,
   `slug`/`url` di `targets.py`, plus tes, satisfies **AC-1**, **AC-5**.
2. `run --search Q` ujung ke ujung dengan halaman `query` saja: opsi CLI, label run,
   runner memakai `target.url`/`slug`/`name`, satisfies **AC-1**, **AC-3**, **AC-8**,
   **AC-12**.
3. Fungsi murni `parser.preloaded_search_page(script_texts)` plus tes dari fixture;
   runner membaca blok lewat `page.evaluate` setelah halaman dibuka, menyimpannya
   sebagai halaman pertama (`source: "html"`), dan mengabaikannya untuk incremental,
   satisfies **AC-2**, **AC-4**, **AC-9**.
4. `limits.search` di `settings.py`/`settings.yaml`, `make_job` memilih batas sesuai
   jenis, satisfies **AC-7**.
5. `type: search` di `targets.yaml` (parse, kolom, ganda) dan run campuran,
   satisfies **AC-5**, **AC-6**.
6. Rekaman halaman membawa `target` dan `source`; `import-raw` membacanya dulu,
   satisfies **AC-11**.
7. Export: nama file dari `slug`, `run_exports` per `target.name`,
   `export --search`, penolakan `--tag` + `--search`, satisfies **AC-10**.
8. Tes regresi tag dan tes alur keamanan campuran, satisfies **AC-13**, **AC-6**.
9. Uji coba langsung kecil oleh pengguna: `run --search "salt bread" --limit 10`;
   cek `page_001.json` berasal dari HTML dan jumlah postingan cocok dengan ringkasan,
   satisfies **AC-1**, **AC-2**.
10. Dokumen: spec 0004 (jenis `search`), README, PLAN bagian 4 dan 7, HANDOFF,
    satisfies **AC-5**, **AC-10**.

## Consequences

**Positive**:
- Kata kunci apa pun bisa di-scrape dengan pengaman yang sama dengan tag.
- Tidak ada migrasi database; data lama dan export lama tetap berlaku.

**Negative / tradeoffs**:
- Halaman 1 bergantung pada struktur blok preloader yang tidak resmi; bila Threads
  mengubahnya, 4 postingan terbaru hilang diam diam kecuali peringatan di log
  diperhatikan.
- 10 postingan per halaman berarti sekitar dua kali scroll per postingan dibanding
  tag; batas `limits.search` perlu disetel sendiri.
- Kata kunci persis: "Salt Bread", "salt bread", dan "salt bread " (spasi di akhir)
  menjadi tiga target terpisah di database dan export.
- Refactor `TagTarget`/`TagJob` menyentuh banyak modul dan tes sekaligus.

**Neutral**:
- Rekaman `page_NNN.json` mendapat dua kolom baru; rekaman lama tetap terbaca.
- Postingan yang sudah ditemukan lewat tag tetap ber`source_target` tag walau muncul
  di pencarian kata kunci (aturan spec 0002), tapi tetap masuk export `_run` kata
  kunci itu.

## Follow-up

- [ ] Eksplorasi manual `exact_match=true` sebelum menambah opsi pencarian frasa persis.
- [ ] Periksa apakah halaman 1 pencarian tag juga tertanam di HTML (blok preloader
      yang sama); bila ya, pakai langkah halaman 1 ini untuk tag juga.
- [ ] Setelah dibangun: `/sync` memperbarui aturan AGENTS.md "Only `type: tag` exists".
