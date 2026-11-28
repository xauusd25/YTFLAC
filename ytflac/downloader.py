import os
import re
import shutil

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.postprocessor import (
    FFmpegExtractAudioPP,
    EmbedThumbnailPP,
    FFmpegMetadataPP,
)
from PIL import Image
from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

console = Console()

# yt-dlp doesn't stream native FLAC from YouTube; the source streams are
# Opus/M4A. To deliver "FLAC Lossless" output, we grab the highest-fidelity
# audio available and losslessly transcode it into a FLAC container via ffmpeg.
# No audio data is discarded during the container transcode beyond what the
# source already provides.

# Regexes to tag an input as YouTube Music / YouTube / playlist / search.
YT_MUSIC_HOST = "music.youtube.com"
YT_HOST = ("youtube.com", "youtu.be")


class DownloadError(Exception):
    """Raised when a download fails for a recoverable reason."""


class CropThumbnailPP(PostProcessor):
    """Crops the downloaded thumbnail to a centered 1:1 square in place,
    before EmbedThumbnail picks it up."""

    def run(self, info):
        thumbnails = info.get("thumbnails") or []
        candidates = []
        if info.get("thumbnail_filepath"):
            candidates.append(info["thumbnail_filepath"])
        for t in thumbnails:
            fp = t.get("filepath")
            if fp:
                candidates.append(fp)

        seen = set()
        for path in candidates:
            if not path or path in seen or not os.path.exists(path):
                continue
            seen.add(path)
            try:
                self._crop_square(path)
                self.to_screen(f"Cropped thumbnail to 1:1: {os.path.basename(path)}")
            except Exception as exc:
                self.report_warning(f"Could not crop thumbnail {path}: {exc}")

        return [], info

    @staticmethod
    def _crop_square(path):
        img = Image.open(path)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        cropped = img.crop((left, top, left + side, top + side))
        cropped.save(path)


def _short_title(name, limit=34):
    """Trim a filename/title down to a fixed display width for the progress bar."""
    name = os.path.basename(name)
    stem, dot, _ext = name.rpartition(".")
    label = stem if dot else name
    label = label.strip() or name
    if len(label) > limit:
        label = label[: limit - 1].rstrip() + "\u2026"
    return label


def _build_progress():
    """A Rich progress bar showing: title, bar, percentage, downloaded/total
    size, speed and ETA. `transient=True` means it clears itself once a file
    finishes, so the CLI's own ✔ summary line is the only thing left behind."""
    return Progress(
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(bar_width=28, complete_style="magenta", finished_style="green"),
        TaskProgressColumn(),
        TextColumn("\u2022"),
        DownloadColumn(),
        TextColumn("\u2022"),
        TransferSpeedColumn(),
        TextColumn("\u2022"),
        TimeRemainingColumn(),
        console=console,
        transient=True,
    )


class _ProgressHook:
    """Bridges yt-dlp's progress_hooks callback into a Rich Progress bar.

    yt-dlp calls this many times a second with a dict describing the current
    download; this keeps one Rich task per file (keyed by its filename) and
    updates its completed/total byte counts as the download proceeds.
    """

    def __init__(self, progress):
        self._progress = progress
        self._tasks = {}   # filename -> task_id
        self._totals = {}  # filename -> last known total bytes (tracked
        #                      ourselves rather than read back off the task,
        #                      since Progress.tasks is a plain list and
        #                      indexing it by task_id is not guaranteed).

    def _task_for(self, d, filename, total):
        task_id = self._tasks.get(filename)
        if task_id is None:
            info = d.get("info_dict") or {}
            title = _short_title(info.get("title") or filename)
            task_id = self._progress.add_task(title, total=total, completed=0)
            self._tasks[filename] = task_id
            self._totals[filename] = total
        return task_id

    def __call__(self, d):
        status = d.get("status")
        filename = d.get("filename") or d.get("tmpfilename") or "download"
        total = d.get("total_bytes") or d.get("total_bytes_estimate")

        if status == "downloading":
            task_id = self._task_for(d, filename, total)
            if total and self._totals.get(filename) != total:
                self._progress.update(task_id, total=total)
                self._totals[filename] = total
            self._progress.update(task_id, completed=d.get("downloaded_bytes") or 0)

        elif status == "finished":
            task_id = self._task_for(d, filename, total)
            final_total = total or self._totals.get(filename) or d.get("downloaded_bytes")
            self._progress.update(task_id, total=final_total, completed=final_total)
            self._totals[filename] = final_total

        elif status == "error":
            task_id = self._tasks.get(filename)
            if task_id is not None:
                self._progress.update(task_id, description=f"[red]{_short_title(filename)} (failed)")


def _base_ydl_opts(output_dir):
    # NOTE: postprocessors are NOT listed via the "postprocessors" opts key
    # here. That key resolves "key" strings through yt-dlp's internal
    # plugin registry, which only recognizes yt-dlp's own built-in
    # postprocessor names (CropThumbnail is ours, so it can't be resolved
    # that way). Instead, download() below builds the YoutubeDL instance
    # from this dict (with no postprocessors) and then wires up every
    # postprocessor manually, in the exact order needed, via the public
    # `add_post_processor()` method.
    return {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(output_dir, "%(title)s.%(ext)s"),
        # yt-dlp's own console chatter (destination lines, its built-in
        # progress bar, postprocessor notices) is silenced here; our own
        # Rich progress bar (wired up via progress_hooks in download())
        # is the only thing shown while a file is downloading.
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": False,
        "writethumbnail": True,
        "ffmpeg_location": shutil.which("ffmpeg") or "ffmpeg",
        "postprocessor_args": {
            "FFmpegExtractAudio": ["-c:a", "flac", "-compression_level", "8"],
        },
    }


def _classify(url):
    """Return a short label describing the platform the URL belongs to."""
    if YT_MUSIC_HOST in url:
        return "YouTube Music"
    if any(host in url for host in YT_HOST):
        return "YouTube"
    return "URL"


def is_playlist(url):
    """Best-effort heuristic for playlist / album URLs."""
    return any(token in url for token in ("playlist", "list=", "album"))


def download(url, output_dir="."):
    """
    Download a single song, playlist, album, or search query into `output_dir`
    and post-process it to FLAC with embedded thumbnail + metadata.

    Returns a list of (filepath, info) tuples, one per downloaded entry.
    """
    os.makedirs(output_dir, exist_ok=True)
    platform = _classify(url)

    opts = _base_ydl_opts(output_dir)
    if not is_playlist(url):
        # Only the exact item, never a whole playlist, unless explicitly a
        # playlist/album URL.
        opts["noplaylist"] = True

    with _build_progress() as progress:
        opts["progress_hooks"] = [_ProgressHook(progress)]

        with yt_dlp.YoutubeDL(opts) as ydl:
            # Wire up postprocessors manually, in order, using yt-dlp's public
            # add_post_processor() API (rather than the opts-based "key"
            # string registry, which can't resolve our custom CropThumbnailPP).
            ydl.add_post_processor(
                FFmpegExtractAudioPP(ydl, preferredcodec="flac", preferredquality="0"),
                when="post_process",
            )
            ydl.add_post_processor(CropThumbnailPP(ydl), when="post_process")
            ydl.add_post_processor(EmbedThumbnailPP(ydl), when="post_process")
            ydl.add_post_processor(
                FFmpegMetadataPP(ydl, add_metadata=True), when="post_process"
            )

            try:
                info = ydl.extract_info(url, download=True)
            except Exception as exc:  # yt-dlp raises DownloadError subclasses
                raise DownloadError(f"Failed to download ({platform}): {exc}") from exc

            entries = info if isinstance(info, dict) and "entries" in info else [info]
            results = []
            for e in entries:
                if not e:
                    continue
                filepath = (e.get("requested_downloads") or [{}])[0].get("filepath")
                if not filepath:
                    filepath = ydl.prepare_filename(e)
                results.append((filepath, e))
            return results
