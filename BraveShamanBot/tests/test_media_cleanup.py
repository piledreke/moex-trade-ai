"""Verify that the temp media file is always deleted, even when Polza fails."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.clients.polza_client import PolzaClient
from app.telegram.media import MediaProcessor, temporary_media_path


def test_temporary_media_path_unlinks_on_exit(tmp_path, monkeypatch) -> None:
    from app import config

    monkeypatch.setattr(config.settings, "media_tmp_dir", tmp_path)
    with temporary_media_path(".jpg") as path:
        path.write_text("data")
        assert path.exists()
    assert not path.exists()


def test_temporary_media_path_unlinks_on_exception(tmp_path, monkeypatch) -> None:
    from app import config

    monkeypatch.setattr(config.settings, "media_tmp_dir", tmp_path)
    file_path = None
    with pytest.raises(RuntimeError):
        with temporary_media_path(".jpg") as path:
            file_path = path
            path.write_text("data")
            raise RuntimeError("boom")
    assert file_path is not None
    assert not file_path.exists()


@pytest.mark.asyncio
async def test_media_processor_unlinks_when_polza_fails(tmp_path, monkeypatch) -> None:
    from app import config

    monkeypatch.setattr(config.settings, "media_tmp_dir", tmp_path)

    polza = PolzaClient(mock=False)
    polza.analyze_image = AsyncMock(side_effect=RuntimeError("polza down"))
    polza.transcribe_audio = AsyncMock(side_effect=RuntimeError("polza down"))

    processor = MediaProcessor(polza=polza)

    downloaded_paths: list[Path] = []

    async def download(path: Path) -> str:
        path.write_bytes(b"fake-bytes")
        downloaded_paths.append(path)
        return str(path)

    stt, vision = await processor.process_message_media(download_cb=download, media_kind="photo")
    assert stt is None
    assert vision is None
    assert downloaded_paths
    assert not downloaded_paths[0].exists()
