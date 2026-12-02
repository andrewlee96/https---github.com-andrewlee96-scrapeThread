# 0001 — Struktur respons pencarian tag Threads

Status: **dipakai scraper sejak Fase 4** (tab Terbaru); tab Teratas hanya dilihat sekilas.
Sumber: [`tests/fixtures/tag_recent_scroll_1.json`](../../tests/fixtures/tag_recent_scroll_1.json)
(halaman 1) dan [`tag_recent_scroll_2.json`](../../tests/fixtures/tag_recent_scroll_2.json)
(halaman 2, diambil ±13 menit kemudian), halaman
`https://www.threads.com/search?q=foodthreads&serp_type=tags`, tab **Terbaru**, 2026-12-02.

## Cara mengenali respons yang benar

| Hal | Nilai |
|---|---|
| Alamat permintaan | `/graphql/query` (di DevTools tampil sebagai `query`) |
| `fb_api_req_friendly_name` (di payload permintaan) | `BarcelonaSearchResultsQuery` (halaman pertama saat halaman dibuka) dan `BarcelonaSearchResultsRefetchableQuery` (ganti tab & setiap scroll) |
| URL tab Terbaru | `https://www.threads.com/search?q=<tag>&serp_type=tags&filter=recent` |
| Penanda urutan | `variables.recent` di form permintaan: `1` = Terbaru, `0` = Teratas |
| Akar data di respons | `data.searchResults` |
| Format | JSON biasa (tanpa awalan `for (;;);`), UTF-8 |

Scraper mengenali respons lewat **friendly name** + keberadaan `data.searchResults`,
bukan lewat alamat URL (alamat `query` dan `graphql` sama-sama dipakai Threads).

## Bentuk respons

```
data.searchResults
├── tag_info            → info tag: display_name "FoodThreads", tag_cluster_name "Food Threads", id
├── edges[]             → 20 hasil per halaman
│   ├── cursor
│   └── node            (__typename = "XDTSearchThread")
│       └── thread
│           ├── thread_type = "thread"
│           └── thread_items[]   (selalu 1 item di contoh ini)
│               └── post         ← DATA POSTINGAN (53 kolom)
└── page_info           → { end_cursor, has_next_page, has_previous_page, start_cursor }
```

### Urutan Teratas vs Terbaru (temuan Fase 4)

Saat membuka URL `filter=recent`, Threads **kadang** memuat halaman Teratas dulu
(`BarcelonaSearchResultsQuery`, `recent: 0`, isinya postingan populer sejak
kemarin), lalu memuat ulang ke Terbaru (`...RefetchableQuery`, `recent: 1`).
Di run lain respons Teratas itu tidak muncul sama sekali. Karena itu scraper
**menyaring setiap respons lewat `variables.recent`** dan membuang yang tidak
cocok dengan urutan yang diminta (`parser.search_sort_matches`).

Field `variables` aman disimpan (kata kunci, `tagID`, cursor, `recent`, `first`,
`serp_session_id`); puluhan flag `__relay_internal__*` dibuang agar file ringkas.
Field form lainnya (`fb_dtsg`, `lsd`, `jazoest`, ...) adalah token sesi dan
tidak pernah dibaca.

### Paginasi & urutan (tab Terbaru)

- Halaman berikutnya (saat scroll) memakai friendly name yang **sama**
  (`BarcelonaSearchResultsRefetchableQuery`), dengan bentuk respons identik.
  Tiap halaman 20 hasil; `page_info.has_next_page = true`.
- `page_info.has_previous_page` selalu `false` dan `start_cursor` selalu `null`,
  jadi keduanya **tidak** dipakai untuk menentukan nomor halaman.
- Halaman 1 dan 2 **tidak tumpang tindih** (0 `pk` yang sama).
- Urutan **hampir** dari yang terbaru, tapi **tidak mutlak**: halaman 2 diawali
  3 postingan yang baru dibuat di antara dua permintaan (04:44, 04:43, 04:38),
  lalu lanjut dari tempat halaman 1 berhenti (03:48 → 03:34).

Akibatnya untuk scraper:

1. **Selalu buang duplikat lewat `post_id`** (kunci unik di database).
2. Mode incremental **tidak boleh berhenti pada postingan lama pertama** yang
   ditemui. Berhenti hanya jika **satu halaman penuh** isinya sudah ada di
   database, atau semua postingan di satu halaman lebih tua dari
   `newest_seen_at − 1 jam` (postingan terbaru dari run sebelumnya, dikurangi margin).
3. Tetap dibatasi `max_posts`, `max_scrolls`, `max_minutes`, dan `since`.

## Pemetaan ke model `Post` (PLAN.md bagian 4)

`post` = `edges[i].node.thread.thread_items[0].post`

| Kolom `Post` | Lokasi di JSON | Catatan |
|---|---|---|
| `post_id` | `post.pk` | string angka panjang — simpan sebagai **string**, jangan int |
| `code` | `post.code` | kode pendek di URL, mis. `Dgbs0_BE8pJ` |
| `url` | `post.permalink` | URL lengkap `https://www.threads.com/@user/post/<code>` |
| `author_username` | `post.user.username` | |
| `author_id` | `post.user.pk` | |
| `text` | `post.caption.text` | `caption` bisa `null` → teks kosong |
| `created_at` | `post.taken_at` | detik Unix (UTC) → ubah ke ISO 8601 |
| `like_count` | `post.like_count` | bisa disembunyikan: cek `like_and_view_counts_disabled` |
| `reply_count` | `post.text_post_app_info.direct_reply_count` | |
| `repost_count` | `post.text_post_app_info.repost_count` | |
| `quote_count` | `post.text_post_app_info.quote_count` | |
| `media_type` | `post.media_type` | 1 = foto, 2 = video, 8 = carousel, 19 = teks saja |
| `media_urls` | foto: `image_versions2.candidates[0].url`; carousel: tiap `carousel_media[].image_versions2.candidates[0].url`; video: `video_versions[0].url` | URL bertanda tangan & **kedaluwarsa** — hanya sebagai referensi |
| `is_reply` | `post.text_post_app_info.is_reply` | |
| `parent_post_id` | `post.text_post_app_info.reply_to_post_id` | |
| `source_target` | — (diisi scraper) | `tag:foodthreads` |
| `scraped_at` | — (diisi scraper) | |

Isi contoh (2 halaman, 40 postingan unik): 30 carousel, 4 video, 6 teks saja,
0 balasan, semua punya permalink, **1 postingan tanpa caption** (`caption = null`)
→ parser wajib menangani teks kosong.

## Kolom yang sengaja diabaikan

- Terkait akun yang login (bukan data postingan): `has_liked`, `has_viewer_saved`,
  `user.friendship_status`, `is_reposted_by_viewer`.
- Token pelacakan internal: `logging_info_token`, `organic_tracking_token`.

## Pertanyaan terbuka

1. ~~Apakah halaman berikutnya memakai friendly name yang sama?~~ **Ya** (lihat Paginasi).
2. Apakah tab **Teratas** memakai query yang sama dengan variabel berbeda?
   Belum diperiksa; hanya perlu jika target `sort: top` dipakai.
3. Bentuk `thread_items` saat satu hasil berisi lebih dari 1 item (utas berantai).
   Belum muncul di contoh; parser mengambil `thread_items[0]` dan mencatat jumlah
   item lain sebagai peringatan di log.
4. ~~Apakah postingan awal tertanam di HTML?~~ **Tidak**: di Fase 4 semua
   postingan Terbaru datang lewat GraphQL dan tertangkap.
5. Halaman Terbaru berikutnya baru dimuat saat mendekati dasar halaman. Satu
   halaman 20 postingan bergambar ±9.000–15.000 px, jadi "scroll kosong" hanya
   dihitung saat sudah dekat dasar (`guard.next_empty_scrolls`).

## Catatan teknis

- `pbpaste` di shell tanpa locale UTF-8 merusak emoji/huruf non-ASCII. Simpan
  clipboard dengan `LANG=en_US.UTF-8 pbpaste > file.json`.
