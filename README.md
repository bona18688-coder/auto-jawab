# Kunci Mouse AI — Auto Jawab di Browser (Tanpa Popup)

Asisten berbasis terminal (tanpa jendela popup) untuk browser web (Chrome, Edge, Google Forms, Moodle, Web CBT). Saat dipicu dengan kunci mouse/keyboard, aplikasi langsung membaca soal di layar menggunakan **Google Gemini Vision**, mencegah klik pemicu memicu auto-scroll/back di browser, lalu **langsung memilih opsi pilihan ganda** atau **mengetikkan jawaban esai** di dalam tampilan simulasi Anda.

> **Penting — Isi API Key Terlebih Dahulu:**  
> Repositori ini **tidak menyertakan API Key** demi keamanan. Anda wajib menyiapkan **Gemini API Key** sendiri sebelum menjalankan aplikasi.

## Persiapan Awal (Wajib)
1. Pasang dependensi Python (Windows, Python 3.10+):
   ```powershell
   pip install -r requirements.txt
   ```
2. Siapkan **Gemini API Key** gratis dari Google AI Studio: https://aistudio.google.com/apikey
3. Isi API Key Anda dengan salah satu cara berikut:
   - **Cara 1 (`.env`):** Salin file `.env.example` menjadi `.env`, lalu ganti nilainya:
     ```env
     GEMINI_API_KEY=isi_api_key_gemini_anda_di_sini
     GEMINI_MODEL=gemini-3.5-flash-lite
     ```
   - **Cara 2 (Langsung lewat terminal):** Jalankan `python main.py` lalu tempel API Key saat diminta di terminal dan pilih simpan ke `.env`.  
   *(File `.env` otomatis diabaikan oleh `.gitignore` agar API Key Anda tidak ikut terunggah).*

## Kombinasi Kunci
| Kombinasi | Fungsi |
|---|---|
| `Middle-Click` *(1-Klik)* | Tangkap area sekitar kursor (`1020x660 px`) -> langsung klik opsi / ketik esai |
| `Middle-Click` *(Tahan & Drag)* | Tangkap area kotak sesuai drag -> langsung klik opsi / ketik esai |
| `Ctrl + Alt + Q` | Tangkap area sekitar kursor *(alternatif keyboard)* |
| `Ctrl + Alt + W` | Tangkap jendela browser di bawah kursor |
| `F8` | Toggle Auto-Klik/Isi (`ON` / `OFF`) |
| `F9` | Jeda / Aktifkan ulang listener |
| `F10` / `Ctrl + C` | Keluar |

## Cara Menjalankan
```powershell
python main.py
```

Opsi tambahan:
- `python main.py --mouse mouse4` — pakai tombol samping Mouse4 sebagai kunci
- `python main.py --mouse alt_left` — pakai `Alt + Klik Kiri` (cocok untuk laptop/touchpad)
- `python main.py --mode window` — 1-klik menangkap seluruh jendela browser di bawah kursor
- `python main.py --drag-only` — hanya memproses saat tombol mouse ditahan & di-drag
- `python main.py --show-answer` — tampilkan juga teks jawaban di terminal selain mengklik/mengisi di browser
- `python main.py --no-auto` — tampilkan jawaban singkat di terminal saja tanpa klik/ketik otomatis
