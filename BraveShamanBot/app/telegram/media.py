"""Temporary media handling.

Rules from the spec:
- Save to /tmp/news_media (configurable) ONLY for the duration of processing.
- Delete the file in ``finally`` no matter what.
- Never store media in the DB.
- Honor MAX_MEDIA_SIZE_MB.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.config import settings
from app.clients.polza_client import PolzaClient

logger = logging.getLogger(__name__)


@dataclass
class MediaArtifacts:
    transcribed_audio_text: str | None = None
    vision_analysis_text: str | None = None
    has_audio: bool = False
    has_video: bool = False
    has_photo: bool = False


def _ensure_tmp_dir() -> Path:
    path = Path(settings.media_tmp_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean_tmp_dir() -> int:
    """Remove anything lingering in the media tmp dir. Called on startup."""

    path = Path(settings.media_tmp_dir)
    if not path.exists():
        return 0
    removed = 0
    for child in path.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
            removed += 1
        except OSError as exc:
            logger.warning("media_tmp_cleanup_failed", extra={"path": str(child), "error": str(exc)})
    return removed


@contextlib.contextmanager
def temporary_media_path(suffix: str = ""):
    """Allocate a unique path under the tmp dir and unlink it on exit."""

    tmp_dir = _ensure_tmp_dir()
    file_path = tmp_dir / f"{int(time.time())}_{uuid.uuid4().hex}{suffix}"
    try:
        yield file_path
    finally:
        try:
            if file_path.exists():
                file_path.unlink()
        except OSError as exc:
            logger.warning("media_unlink_failed", extra={"path": str(file_path), "error": str(exc)})


class MediaProcessor:
    """Downloads media via Telethon, calls Polza, then deletes the file."""

    def __init__(self, polza: PolzaClient) -> None:
        self.polza = polza
        self.max_size_bytes = settings.max_media_size_mb * 1024 * 1024

    async def process_audio_or_video(self, file_path: Path) -> str:
        if not file_path.exists():
            return ""
        size = file_path.stat().st_size
        if size > self.max_size_bytes:
            logger.info(
                "media_skip_too_large",
                extra={"size_bytes": size, "limit_mb": settings.max_media_size_mb},
            )
            return ""

        if file_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
            extracted = await self._extract_audio(file_path)
            if extracted is not None:
                try:
                    return await self.polza.transcribe_audio(extracted)
                finally:
                    try:
                        extracted.unlink()
                    except OSError:
                        pass
        return await self.polza.transcribe_audio(file_path)

    async def process_photo(self, file_path: Path) -> str:
        if not file_path.exists():
            return ""
        size = file_path.stat().st_size
        if size > self.max_size_bytes:
            logger.info(
                "media_skip_too_large",
                extra={"size_bytes": size, "limit_mb": settings.max_media_size_mb},
            )
            return ""
        return await self.polza.analyze_image(file_path)

    async def _extract_audio(self, video_path: Path) -> Path | None:
        if not shutil.which("ffmpeg"):
            logger.warning("ffmpeg_unavailable_send_raw_video")
            return None
        out_path = video_path.with_suffix(".mp3")
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-acodec",
            "libmp3lame",
            "-q:a",
            "5",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), timeout=120)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            logger.warning("ffmpeg_extract_timeout", extra={"path": str(video_path)})
            return None
        if proc.returncode != 0 or not out_path.exists():
            return None
        return out_path

    async def process_message_media(
        self,
        download_cb: Callable[[Path], Awaitable[Any]],
        media_kind: str,
    ) -> tuple[str | None, str | None]:
        """Generic temp-download wrapper.

        ``download_cb(path)`` is expected to be ``event.download_media(file=path)``.
        Returns ``(transcribed_audio_text, vision_analysis_text)`` (one is always None).
        """

        suffix = {
            "audio": ".ogg",
            "voice": ".ogg",
            "video": ".mp4",
            "photo": ".jpg",
        }.get(media_kind, "")

        with temporary_media_path(suffix=suffix) as file_path:
            try:
                downloaded = await download_cb(file_path)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "media_download_failed",
                    extra={"kind": media_kind, "error": str(exc)},
                )
                return None, None

            # Telethon may return a different path than the one we requested.
            actual = Path(downloaded) if downloaded else file_path
            try:
                if media_kind == "photo":
                    text = await self.process_photo(actual)
                    return None, text or None
                if media_kind in {"audio", "voice", "video"}:
                    text = await self.process_audio_or_video(actual)
                    return text or None, None
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "media_process_failed",
                    extra={"kind": media_kind, "error": str(exc)},
                )
                return None, None
            finally:
                # Cover the case where Telethon redirected to another path.
                try:
                    if actual.exists() and actual != file_path:
                        actual.unlink()
                except OSError:
                    pass

        return None, None
