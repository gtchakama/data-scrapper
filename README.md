# data-scrapper

Interactive Python script that pulls media files (images, videos, audio, documents) from a mounted drive and copies them into `~/Downloads/OurData/`, sorted by date and file type.

## Features

- Auto-detects mounted drives under `/Volumes/` with used/total size
- Toggleable file-type categories (Images, Videos, Audio, Documents, Other)
- EXIF-based date detection for photos (falls back to file modification time)
- **ffprobe-based recording date for videos** (falls back to mtime if ffmpeg not installed)
- Photos/videos sorted by date: `OurData/YYYY/MM/<Category>/filename.ext`
- **Album folders kept intact and renamed from ID3 tags**: `Audio/Albums/<Artist>/<Album> (YYYY)/`
- **Loose MP3s grouped by artist**: `Audio/Singles/<Artist>/` (from ID3 tag, else `Unknown Artist`)
- **Documents sub-sorted by type**: `Documents/PDF/`, `Documents/Word/`, `Documents/Spreadsheets/`, `Documents/Presentations/`, `Documents/Text/`
- **Catch-all `Other/` bucket** (opt-in): collects unknown extensions grouped by extension, so nothing on the drive is left behind
- Duplicate-safe: appends `_1`, `_2`, … if a filename already exists
- Live progress bar with bytes, speed, and ETA
- Summary report at the end (files, size, renames, errors, per-category breakdown)
- Preserves original file metadata (uses `shutil.copy2`)
- Skips hidden files and macOS system directories

## Install

Homebrew Python does not expose `pip` on your PATH and blocks global installs (PEP 668). Use a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Run the script with the same interpreter (or activate the venv first):

```bash
.venv/bin/python scrapper.py
```

Dependencies:
- `rich` — progress bars, prompts, tables
- `Pillow` — EXIF date extraction for photos (optional; falls back to mtime if missing)
- `mutagen` — ID3 tag reading for album/artist detection (optional; falls back to folder heuristics)
- `ffmpeg`/`ffprobe` — recording-date extraction for videos (optional, system binary; `brew install ffmpeg` on macOS). Without it, videos fall back to mtime.

## Usage

```bash
.venv/bin/python scrapper.py
```

You'll be walked through:

1. **Pick a drive** — a table of mounted drives is shown; enter the number.
2. **Toggle file types** — Images, Videos, and Audio are on by default; Documents and Other are off. Type space-separated numbers to flip any, then press Enter. Enable **Other** to capture every unknown-extension file on the drive (useful for full-drive migrations).
3. **Review & confirm** — the script scans and shows total file count + size before asking to copy.
4. **Copy** — progress bar runs until done.
5. **Summary** — stats table is printed.

## Output layout

```
~/Downloads/OurData/
├── 2024/
│   ├── 06/
│   │   ├── Images/
│   │   ├── Videos/
│   │   └── Documents/
│   │       ├── PDF/
│   │       └── Word/
│   └── 12/
│       └── Images/
├── 2026/
│   └── 04/
│       └── Videos/
├── Audio/
│   ├── Albums/
│   │   ├── Pink Floyd/
│   │   │   └── The Wall (1979)/
│   │   └── Radiohead/
│   │       └── OK Computer (1997)/
│   └── Singles/
│       ├── Bob Marley/
│       └── Unknown Artist/
└── Other/
    ├── iso/
    ├── zip/
    └── no_extension/
```

Sort rules:
- **Images** — grouped by date using EXIF `DateTimeOriginal` when available, else file mtime.
- **Videos** — grouped by date using the embedded recording time from ffprobe (`creation_time` / QuickTime tags) when ffmpeg is installed, else file mtime.
- **Documents** — grouped by date, then by subtype (PDF / Word / Spreadsheets / Presentations / Text / Other).
- **Audio albums** — a folder is treated as an album when ≥2 tracks share an `album` ID3 tag (or, as a fallback, when ≥3 audio files form the majority of media in the folder). The folder is copied intact, renamed to `<Artist>/<Album> (YYYY)` when tags are available. Without tags the original folder name is kept.
- **Loose audio** (anything not in an album folder) — routed to `Audio/Singles/<Artist>/` based on ID3 artist, or `Unknown Artist` when missing.
- **Other** (opt-in) — any file with an extension not covered by the enabled categories goes to `Other/<ext>/` (e.g. `Other/iso/`, `Other/dmg/`). Files with no extension go to `Other/no_extension/`. Extensions that belong to a known-but-disabled category (e.g. a `.pdf` while Documents is off) are still skipped, not rerouted.

## File types

| Category   | Extensions |
|------------|-----------|
| Images     | jpg, jpeg, png, heic, heif, gif, webp, tiff, tif, bmp, raw, cr2, nef, arw, dng |
| Videos     | mp4, mov, avi, mkv, webm, m4v, mpg, mpeg, wmv, flv |
| Audio      | mp3, wav, flac, m4a, aac, ogg, wma |
| Documents  | pdf, doc, docx, xls, xlsx, ppt, pptx, txt |
| Other      | everything else (opt-in; grouped by extension) |

To add or remove extensions, edit the `CATEGORIES` dict at the top of `scrapper.py`.

## Troubleshooting

**"No mounted drives found in /Volumes/"**
Make sure your external drive is connected and mounted. Run `ls /Volumes/` to verify.

**Permission errors during scan**
These are silently skipped so one locked folder doesn't kill the run. On macOS you may need to grant your terminal Full Disk Access in **System Settings → Privacy & Security** to read some locations.

**EXIF dates not being used**
Install Pillow: `pip install Pillow`. Without it, photos fall back to modification time.

**Video dates look wrong**
By default videos use their `mtime`, which on files copied from old hard drives is often the copy date, not the recording date. Install ffmpeg (`brew install ffmpeg`) to let the script read the embedded `creation_time` from the container instead.

**Out of space**
The script copies (doesn't move), so both source and destination need the required space. Check destination free space before running large imports.

**Interrupting a run**
Press `Ctrl+C` at any time. Files already copied are kept; partial copies may remain at the destination — safe to re-run (duplicates get suffixed).

## Notes

- Copies only — source files are never modified or deleted.
- Files with no recognized extension are skipped unless the **Other** category is enabled.
- Hidden files (`.foo`) and macOS system directories (`.Spotlight-V100`, `.Trashes`, `.fseventsd`, etc.) are skipped.
