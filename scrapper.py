#!/usr/bin/env python3
"""Pull media files from a mounted drive into ~/Downloads/OurData, sorted by date and type."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.prompt import Confirm, Prompt
from rich.table import Table

try:
    from PIL import ExifTags, Image

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from mutagen import File as MutagenFile

    HAS_MUTAGEN = True
except ImportError:
    HAS_MUTAGEN = False

HAS_FFPROBE = shutil.which("ffprobe") is not None

console = Console()

CATEGORIES: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp",
               ".tiff", ".tif", ".bmp", ".raw", ".cr2", ".nef", ".arw", ".dng"},
    "Videos": {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg",
               ".mpeg", ".wmv", ".flv"},
    "Audio":  {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma"},
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt"},
    "Other": set(),
}

DEFAULT_ON = {"Images", "Videos", "Audio"}

SKIP_DIRS = {".Spotlight-V100", ".Trashes", ".fseventsd",
             "System Volume Information", "$RECYCLE.BIN", ".TemporaryItems"}

DOCUMENT_SUBTYPES: dict[str, str] = {
    ".pdf": "PDF",
    ".doc": "Word",
    ".docx": "Word",
    ".xls": "Spreadsheets",
    ".xlsx": "Spreadsheets",
    ".ppt": "Presentations",
    ".pptx": "Presentations",
    ".txt": "Text",
}


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def sanitize_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if c in bad else c for c in name).strip(" .")
    return cleaned or "Unknown"


def read_audio_tags(path: Path) -> dict[str, str]:
    tags = {"artist": "", "albumartist": "", "album": "", "year": ""}
    if not HAS_MUTAGEN:
        return tags
    try:
        m = MutagenFile(path, easy=True)
        if not m:
            return tags
        for k in ("artist", "albumartist", "album"):
            v = m.get(k)
            if v:
                tags[k] = str(v[0]).strip()
        for k in ("date", "year", "originaldate"):
            v = m.get(k)
            if not v:
                continue
            raw = str(v[0]).strip()
            for token in raw.replace("-", " ").replace("/", " ").split():
                if len(token) == 4 and token.isdigit():
                    tags["year"] = token
                    break
            if tags["year"]:
                break
    except Exception:
        pass
    return tags


def document_subtype(path: Path) -> str:
    return DOCUMENT_SUBTYPES.get(path.suffix.lower(), "Other")


def list_drives() -> list[Path]:
    volumes = Path("/Volumes")
    if not volumes.exists():
        return []
    return sorted(
        v for v in volumes.iterdir()
        if v.is_dir() and not v.name.startswith(".")
    )


def drive_usage(p: Path) -> tuple[int, int]:
    try:
        u = shutil.disk_usage(p)
        return u.used, u.total
    except OSError:
        return 0, 0


def pick_drive() -> Path:
    drives = list_drives()
    if not drives:
        console.print("[red]No mounted drives found in /Volumes/.[/red]")
        sys.exit(1)
    table = Table(title="Connected drives", show_lines=False)
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Name")
    table.add_column("Used", justify="right")
    table.add_column("Total", justify="right")
    for i, d in enumerate(drives, 1):
        used, total = drive_usage(d)
        table.add_row(str(i), d.name, human_size(used), human_size(total))
    console.print(table)
    choice = Prompt.ask(
        "Pick a drive number",
        choices=[str(i) for i in range(1, len(drives) + 1)],
    )
    return drives[int(choice) - 1]


def pick_categories() -> dict[str, set[str]]:
    enabled = {k: (k in DEFAULT_ON) for k in CATEGORIES}
    keys = list(CATEGORIES.keys())
    while True:
        console.print("\n[bold]File types to import[/bold] (toggle to change):")
        for i, k in enumerate(keys, 1):
            mark = "[green]x[/green]" if enabled[k] else " "
            if k == "Other":
                desc = "anything not covered by the categories above"
            else:
                desc = ", ".join(sorted(CATEGORIES[k]))
            console.print(f"  [{mark}] {i}. [bold]{k}[/bold]  [dim]{desc}[/dim]")
        ans = Prompt.ask(
            "Numbers to toggle (space-separated), or Enter to continue",
            default="",
            show_default=False,
        )
        if not ans.strip():
            break
        for tok in ans.split():
            if tok.isdigit() and 1 <= int(tok) <= len(keys):
                k = keys[int(tok) - 1]
                enabled[k] = not enabled[k]
    chosen = {k: v for k, v in CATEGORIES.items() if enabled[k]}
    if not chosen:
        console.print("[red]Nothing selected, aborting.[/red]")
        sys.exit(1)
    return chosen


def categorize(path: Path, categories: dict[str, set[str]]) -> str | None:
    ext = path.suffix.lower()
    for name, exts in categories.items():
        if name == "Other":
            continue
        if ext in exts:
            return name
    for name, exts in CATEGORIES.items():
        if name == "Other":
            continue
        if ext in exts:
            return None
    if "Other" in categories:
        return "Other"
    return None


def exif_date(path: Path) -> datetime | None:
    if not HAS_PIL:
        return None
    try:
        with Image.open(path) as img:
            exif = img._getexif()
            if not exif:
                return None
            tags = {v: k for k, v in ExifTags.TAGS.items()}
            raw = exif.get(tags.get("DateTimeOriginal")) or exif.get(tags.get("DateTime"))
            if raw:
                return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
    except Exception:
        return None
    return None


def video_date(path: Path) -> datetime | None:
    if not HAS_FFPROBE:
        return None
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", str(path)],
            capture_output=True, text=True, timeout=10,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    tags = (data.get("format") or {}).get("tags") or {}
    for key in ("creation_time", "com.apple.quicktime.creationdate", "date"):
        v = tags.get(key)
        if not v:
            continue
        raw = str(v).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(raw).replace(tzinfo=None)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y:%m:%d %H:%M:%S"):
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                continue
    return None


def file_date(path: Path, category: str) -> datetime:
    if category == "Images":
        d = exif_date(path)
        if d:
            return d
    elif category == "Videos":
        d = video_date(path)
        if d:
            return d
    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return datetime.now()


def album_data(
    folder: Path,
    audio_files: list[Path],
    all_filenames: list[str],
) -> dict | None:
    """If `folder` looks like an album, return {artist, album, year} (any may
    be empty strings if unknown); otherwise return None.

    Tag-based detection: ≥2 tracks share an `album` tag.
    Folder heuristic fallback: ≥3 audio files making up the majority of media.
    """
    album_counts: dict[str, int] = {}
    artist_counts: dict[str, int] = {}
    year_counts: dict[str, int] = {}
    album_display: dict[str, str] = {}
    artist_display: dict[str, str] = {}

    for f in audio_files[:15]:
        tags = read_audio_tags(f)
        if tags["album"]:
            k = tags["album"].lower()
            album_counts[k] = album_counts.get(k, 0) + 1
            album_display.setdefault(k, tags["album"])
        artist = tags["albumartist"] or tags["artist"]
        if artist:
            k = artist.lower()
            artist_counts[k] = artist_counts.get(k, 0) + 1
            artist_display.setdefault(k, artist)
        if tags["year"]:
            year_counts[tags["year"]] = year_counts.get(tags["year"], 0) + 1

    def _best(counts: dict[str, int], display: dict[str, str] | None = None) -> str:
        if not counts:
            return ""
        key = max(counts, key=lambda k: counts[k])
        return display[key] if display else key

    if any(c >= 2 for c in album_counts.values()):
        return {
            "album": _best(album_counts, album_display),
            "artist": _best(artist_counts, artist_display),
            "year": _best(year_counts),
        }

    if len(audio_files) < 3:
        return None
    all_media_exts: set[str] = set()
    for exts in CATEGORIES.values():
        all_media_exts |= exts
    media_count = sum(
        1 for fn in all_filenames
        if not fn.startswith(".") and Path(fn).suffix.lower() in all_media_exts
    )
    if len(audio_files) * 2 > media_count:
        return {
            "album": "",
            "artist": _best(artist_counts, artist_display),
            "year": _best(year_counts),
        }
    return None


def album_folder_path(source_folder: Path, info: dict) -> Path:
    album = info.get("album", "").strip()
    artist = info.get("artist", "").strip()
    year = info.get("year", "").strip()
    album_part = sanitize_name(album) if album else sanitize_name(source_folder.name)
    if year:
        album_part = f"{album_part} ({year})"
    if artist:
        return Path(sanitize_name(artist)) / album_part
    return Path(album_part)


def walk_entries(root: Path):
    """Iteratively walk `root` via `os.scandir`, yielding
    `(folder_path, subdirs, files)` per directory. `subdirs` / `files` are
    lists of `os.DirEntry` (stat is cached on the entry). Caller may clear
    `subdirs` in-place to prune further descent. Dotfiles and SKIP_DIRS are
    filtered out."""
    stack: list[Path] = [root]
    while stack:
        folder = stack.pop()
        subdirs: list[os.DirEntry] = []
        files: list[os.DirEntry] = []
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if name in SKIP_DIRS:
                                continue
                            subdirs.append(entry)
                        elif entry.is_file(follow_symlinks=False):
                            files.append(entry)
                    except OSError:
                        continue
        except OSError:
            continue
        yield folder, subdirs, files
        for sub in reversed(subdirs):
            stack.append(Path(sub.path))


def collect_folder_files(folder: Path) -> tuple[list[tuple[Path, int]], int]:
    files: list[tuple[Path, int]] = []
    total = 0
    for _f, _subdirs, entries in walk_entries(folder):
        for entry in entries:
            try:
                sz = entry.stat().st_size
            except OSError:
                continue
            files.append((Path(entry.path), sz))
            total += sz
    return files, total


SCAN_PROGRESS_EVERY = 500


def scan(
    root: Path,
    categories: dict[str, set[str]],
) -> tuple[list[tuple[Path, str, int]], list[tuple[Path, list[tuple[Path, int]], int, dict]]]:
    found: list[tuple[Path, str, int]] = []
    albums: list[tuple[Path, list[tuple[Path, int]], int, dict]] = []
    skip_roots: list[Path] = []
    audio_exts = categories.get("Audio", set())
    check_albums = bool(audio_exts)
    total = 0
    scanned_since_update = 0

    def _desc() -> str:
        return (
            f"Scanning… {len(found)} files, "
            f"{len(albums)} albums, {human_size(total)}"
        )

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as prog:
        task = prog.add_task("Scanning…", total=None)
        for folder, subdirs, files in walk_entries(root):
            if any(folder == s or s in folder.parents for s in skip_roots):
                continue

            if check_albums:
                audio_here = [
                    Path(e.path) for e in files
                    if Path(e.name).suffix.lower() in audio_exts
                ]
                if len(audio_here) >= 2:
                    filenames_here = [e.name for e in files]
                    info = album_data(folder, audio_here, filenames_here)
                    if info is not None:
                        album_files, album_bytes = collect_folder_files(folder)
                        albums.append((folder, album_files, album_bytes, info))
                        skip_roots.append(folder)
                        subdirs.clear()
                        total += album_bytes
                        prog.update(task, description=_desc())
                        continue

            for entry in files:
                p = Path(entry.path)
                cat = categorize(p, categories)
                if not cat:
                    continue
                try:
                    sz = entry.stat().st_size
                except OSError:
                    continue
                found.append((p, cat, sz))
                total += sz
                scanned_since_update += 1
                if scanned_since_update >= SCAN_PROGRESS_EVERY:
                    prog.update(task, description=_desc())
                    scanned_since_update = 0
        prog.update(task, description=_desc())
    return found, albums


def unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    i = 1
    while True:
        candidate = dest.with_name(f"{stem}_{i}{suffix}")
        if not candidate.exists():
            return candidate
        i += 1


def copy_files(
    files: list[tuple[Path, str, int]],
    albums: list[tuple[Path, list[tuple[Path, int]], int, dict]],
    out_root: Path,
) -> dict:
    stats: dict = {
        "copied": 0,
        "bytes": 0,
        "errors": [],
        "by_category": {},
        "renamed": 0,
        "albums_copied": 0,
    }
    total_bytes = sum(sz for _, _, sz in files) + sum(b for _, _, b, _ in albums)
    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as prog:
        task = prog.add_task("Copying", total=total_bytes)
        for src, category, size in files:
            if category == "Audio":
                tags = read_audio_tags(src)
                artist = tags.get("artist", "").strip()
                sub = out_root / "Audio" / "Singles" / sanitize_name(artist or "Unknown Artist")
            elif category == "Other":
                ext = src.suffix.lower().lstrip(".") or "no_extension"
                sub = out_root / "Other" / sanitize_name(ext)
            else:
                date = file_date(src, category)
                if category == "Documents":
                    sub = (
                        out_root / f"{date.year:04d}" / f"{date.month:02d}"
                        / "Documents" / document_subtype(src)
                    )
                else:
                    sub = out_root / f"{date.year:04d}" / f"{date.month:02d}" / category
            try:
                sub.mkdir(parents=True, exist_ok=True)
                target = sub / src.name
                dest = unique_dest(target)
                if dest != target:
                    stats["renamed"] += 1
                shutil.copy2(src, dest)
                stats["copied"] += 1
                stats["bytes"] += size
                stats["by_category"][category] = stats["by_category"].get(category, 0) + 1
            except Exception as e:
                stats["errors"].append((str(src), str(e)))
            prog.advance(task, size)

        if albums:
            albums_root = out_root / "Audio" / "Albums"
            albums_root.mkdir(parents=True, exist_ok=True)
        for folder, file_list, _bytes, info in albums:
            base = albums_root / album_folder_path(folder, info)
            target = base
            i = 1
            while target.exists():
                target = base.parent / f"{base.name}_{i}"
                i += 1
            if target != base:
                stats["renamed"] += 1
            try:
                target.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                stats["errors"].append((str(folder), str(e)))
                for _src, sz in file_list:
                    prog.advance(task, sz)
                continue
            for src_file, sz in file_list:
                try:
                    rel = src_file.relative_to(folder)
                    dest_file = target / rel
                    dest_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dest_file)
                    stats["copied"] += 1
                    stats["bytes"] += sz
                except Exception as e:
                    stats["errors"].append((str(src_file), str(e)))
                prog.advance(task, sz)
            stats["albums_copied"] += 1
            stats["by_category"]["Albums"] = stats["by_category"].get("Albums", 0) + 1
    return stats


def print_summary(stats: dict, source: Path, dest: Path, elapsed: float) -> None:
    console.rule("[bold green]Summary")
    t = Table(show_header=False, box=None)
    t.add_column(style="bold")
    t.add_column()
    t.add_row("Source", str(source))
    t.add_row("Destination", str(dest))
    t.add_row("Files copied", str(stats["copied"]))
    t.add_row("Album folders copied", str(stats.get("albums_copied", 0)))
    t.add_row("Total size", human_size(stats["bytes"]))
    t.add_row("Renamed (duplicates)", str(stats["renamed"]))
    t.add_row("Errors", str(len(stats["errors"])))
    t.add_row("Elapsed", f"{elapsed:.1f}s")
    if elapsed > 0:
        t.add_row("Avg speed", f"{human_size(stats['bytes'] / elapsed)}/s")
    console.print(t)

    if stats["by_category"]:
        c = Table(title="By category")
        c.add_column("Category")
        c.add_column("Files", justify="right")
        for k in sorted(stats["by_category"]):
            c.add_row(k, str(stats["by_category"][k]))
        console.print(c)

    if stats["errors"]:
        console.print(f"\n[yellow]First {min(5, len(stats['errors']))} errors:[/yellow]")
        for src, err in stats["errors"][:5]:
            console.print(f"  [dim]{src}[/dim] → {err}")


def main() -> None:
    console.rule("[bold cyan]data-scrapper")
    if not HAS_PIL:
        console.print(
            "[yellow]Tip:[/yellow] install Pillow for EXIF-based photo dates "
            "(falls back to modification time)."
        )
    if not HAS_MUTAGEN:
        console.print(
            "[yellow]Tip:[/yellow] install mutagen for tag-based album detection "
            "(falls back to folder heuristics)."
        )
    if not HAS_FFPROBE:
        console.print(
            "[yellow]Tip:[/yellow] install ffmpeg (provides ffprobe) for recording-date "
            "detection on videos (falls back to modification time)."
        )
    source = pick_drive()
    categories = pick_categories()

    console.print(f"\nScanning [bold]{source}[/bold]…")
    files, albums = scan(source, categories)
    if not files and not albums:
        console.print("[yellow]No matching files found.[/yellow]")
        return
    total_size = sum(sz for _, _, sz in files) + sum(b for _, _, b, _ in albums)
    album_msg = f" and [bold]{len(albums)}[/bold] album folder(s)" if albums else ""
    console.print(
        f"Found [bold]{len(files)}[/bold] files{album_msg}, "
        f"[bold]{human_size(total_size)}[/bold] total."
    )

    dest = Path.home() / "Downloads" / "OurData"
    if not Confirm.ask(f"Copy to [bold]{dest}[/bold]?", default=True):
        console.print("Aborted.")
        return
    dest.mkdir(parents=True, exist_ok=True)

    start = datetime.now()
    stats = copy_files(files, albums, dest)
    elapsed = (datetime.now() - start).total_seconds()
    console.print()
    print_summary(stats, source, dest, elapsed)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("\n[red]Interrupted.[/red]")
        sys.exit(130)
