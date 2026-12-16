import os
import re
import shutil
import sys

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.postprocessor import (
    FFmpegExtractAudioPP,
    EmbedThumbnailPP,
    FFmpegMetadataPP,
)
from PIL import Image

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


class _ProgressHook:
    """Show one plain hash progress bar while each audio stream downloads."""

    def __init__(self):
        self._started = set()
        self._last_width = 0

    def __call__(self, d):
        status = d.get("status")
        filename = d.get("filename") or d.get("tmpfilename") or "download"
        info = d.get("info_dict") or {}
        title = _short_title(info.get("title") or filename, limit=26)
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        done = d.get("downloaded_bytes") or 0

        if not sys.stdout.isatty():
            if status == "downloading" and filename not in self._started:
                print(f"Downloading: {title}", flush=True)
                self._started.add(filename)
            elif status == "finished":
                print(f"Downloaded: {title}", flush=True)
            return

        if status == "downloading":
            percent = min(100, int(done * 100 / total)) if total else 0
            width = 20
            filled = width * percent // 100
            bar = "#" * filled + "-" * (width - filled)
            line = f"{title} [{bar}] {percent:3d}%"
            if d.get("speed"):
                line += f"  {d['speed'] / 1024:.0f} KB/s"
            padding = " " * max(0, self._last_width - len(line))
            sys.stdout.write("\r" + line + padding)
            sys.stdout.flush()
            self._last_width = len(line)
        elif status == "finished":
            line = f"{title} [{'#' * 20}] 100%"
            padding = " " * max(0, self._last_width - len(line))
            sys.stdout.write("\r" + line + padding + "\n")
            sys.stdout.flush()
            self._last_width = 0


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
        # Plain hash progress bar (wired up via progress_hooks) is the only
        # thing shown while a file is downloading.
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

    opts["progress_hooks"] = [_ProgressHook()]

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
