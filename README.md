# narrator-video

[![test](https://github.com/hvmhmk/narrator-video/actions/workflows/test.yml/badge.svg)](https://github.com/hvmhmk/narrator-video/actions/workflows/test.yml)

Narasi voice over otomatis dari video mentah. Tanpa subtitle, tanpa naskah manual.

Pipeline: deteksi potongan gambar → dengar isi video (atau tonton gambarnya) →
tulis naskah per potongan → render suara → tempel ke timeline dengan ducking.

## Kenapa

Video mentah punya dua sumber makna: yang kedengaran dan yang kelihatan.
Tool ini bisa pakai salah satu atau dua-duanya.

- **audio** — transkrip whisper, naskah ditulis ulang dari omongan.
- **vision** — frame dikirim ke model gambar, naskah ditulis dari aksi yang terlihat.
- **hybrid** — dua-duanya digabung per potongan.
- **auto** — pilih sendiri: ada audio + ada kredensial vision → hybrid; video bisu → vision.

Video bisu berisi burung menukik ke rawa tetap dapat narasi, karena yang dibaca
adalah gerakannya, bukan suaranya.

## Pasang

Butuh `ffmpeg` dan `ffprobe` di PATH.

```bash
sudo apt install ffmpeg        # atau brew install ffmpeg
pip install -r requirements.txt
pip install -e .
```

## Jalan

```bash
narrator inspect video.mp4
narrator run video.mp4
narrator run video.mp4 --mode vision --preset "Alam/Dokumenter"
narrator presets
narrator voices
```

Web GUI, lokal saja:

```bash
narrator-web
```

Buka `http://127.0.0.1:8777/` — unggah video, isi API key, klik Mulai.
Ada antrean, riwayat, dan unduhan hasil.

GUI desktop, tanpa browser:

```bash
narrator-gui
```

## Opsi penting

| Opsi | Arti |
| --- | --- |
| `--mode` | `auto`, `audio`, `vision`, `hybrid` |
| `--preset` | setelan siap pakai per jenis video |
| `--whisper` | `tiny` sampai `large-v3` |
| `--music` | musik latar, diulang otomatis, ducking ke narasi |
| `--reuse-script` | pakai naskah lama, cuma ganti suara |
| `--reuse-voice` | pakai take suara lama, cuma ganti musik |
| `--refresh-view` | abaikan cache deskripsi frame |

## Cara kerjanya

1. **Deteksi** — `ffmpeg` cari potongan gambar lewat skor scene. Tiap potongan
   dibelah lagi supaya tidak ada blok lebih panjang dari `max_block`.
2. **Dengar / Tonton** — whisper dengan timestamp kata, atau frame per blok
   dikirim ke model gambar. Hasil vision di-cache; video sama tidak dibayar dua kali.
3. **Naskah** — tiap blok punya jatah kata dari durasinya. Model bahasa menulis
   dalam batas itu, atau transkrip diringkas kalau tanpa API.
4. **Jeda** — blok tanpa omongan dan gambar diam dibiarkan hening. Narasi yang
   terus-menerus terdengar seperti mesin baca.
5. **Suara** — edge-tts render per baris. Kalau kepanjangan: percepat dulu,
   potong kata kemudian.
6. **Tempel** — tiap take ditaruh di detiknya sendiri lewat `adelay`, audio asli
   video dan musik diturunkan lewat `sidechaincompress` saat narator bicara.

## Konfigurasi

Salin `narrator.json.example` jadi `narrator.json`, atau pakai variabel lingkungan:

```text
NARRATOR_MODE, NARRATOR_LLM_BASE, NARRATOR_LLM_MODEL, NARRATOR_LLM_KEY
NARRATOR_VISION_BASE, NARRATOR_VISION_MODEL, NARRATOR_VISION_KEY
NARRATOR_VOICE, NARRATOR_WHISPER, NARRATOR_LANGUAGE, NARRATOR_SCENE_THRESHOLD
```

Preset tambahan: salin `presets.example.json` jadi `presets.json`.

## Provider

Semua yang bicara protokol `chat/completions` gaya OpenAI bisa dipakai —
Mistral, Gemini, OpenAI, OpenRouter, atau Ollama lokal. Gemini lewat endpoint
kompatibel mereka, jadi tidak perlu adapter terpisah.

## Struktur

```text
narrator/
  probe.py       ffprobe, deteksi scene, pembagian blok
  audio.py       ekstrak wav, audio senyap untuk video bisu
  transcribe.py  whisper, timestamp kata, pemetaan ke blok
  vision.py      ambil frame, deskripsi aksi, cache
  script.py      jatah kata, naskah lewat model bahasa
  pacing.py      deteksi gambar diam, blok jeda
  presets.py     preset jenis video
  tts.py         edge-tts, auto-fit durasi
  mux.py         filter graph, ducking, musik, export
  history.py     riwayat job
  jobs.py        antrean satu worker
  cli.py         orkestrasi
  gui.py         tkinter
  web.py         server lokal + halaman
```

## Lisensi

MIT
