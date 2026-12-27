from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from returns.result import Success

from yutto.api.bangumi import get_bangumi_playurl
from yutto.api.cheese import get_cheese_playurl
from yutto.api.ugc_video import get_ugc_video_playurl
from yutto.core.execution import ExecutionScope
from yutto.types import AId, BvId, CId, EpisodeId
from yutto.utils.fetcher import Fetcher
from yutto.utils.functional import as_sync

if TYPE_CHECKING:
    import pytest


def _dummy_scope() -> ExecutionScope:
    return ExecutionScope(cast("Any", object()))


def _video_stream(codecid: int = 7) -> dict[str, Any]:
    return {
        "base_url": "https://example.com/video.m4s",
        "backup_url": ["https://backup.example.com/video.m4s"],
        "codecid": codecid,
        "width": 1920,
        "height": 1080,
        "id": 80,
    }


def _audio_stream(codecid: int = 0) -> dict[str, Any]:
    return {
        "base_url": "https://example.com/audio.m4s",
        "backup_url": None,
        "codecid": codecid,
        "id": 30280,
    }


@as_sync
async def test_get_ugc_video_playurl_handles_omitted_dolby_flac_and_null_audio(monkeypatch: pytest.MonkeyPatch):
    async def fake_fetch_json(scope: ExecutionScope, url: str, params: dict[str, Any] | None = None):
        return Success(
            {
                "code": 0,
                "data": {
                    "dash": {
                        "video": [_video_stream()],
                        "audio": None,
                    }
                },
            }
        )

    monkeypatch.setattr(Fetcher, "fetch_json", fake_fetch_json)

    videos, audios = await get_ugc_video_playurl(_dummy_scope(), BvId("BV1xx411c7mD"), CId("100"))
    assert len(videos) == 1
    assert audios == []


@as_sync
async def test_get_ugc_video_playurl_handles_dolby_without_audio_key(monkeypatch: pytest.MonkeyPatch):
    async def fake_fetch_json(scope: ExecutionScope, url: str, params: dict[str, Any] | None = None):
        return Success(
            {
                "code": 0,
                "data": {
                    "dash": {
                        "video": [_video_stream()],
                        "audio": [_audio_stream()],
                        "dolby": {"type": 1},
                        "flac": {"display": False},
                    }
                },
            }
        )

    monkeypatch.setattr(Fetcher, "fetch_json", fake_fetch_json)

    videos, audios = await get_ugc_video_playurl(_dummy_scope(), BvId("BV1xx411c7mD"), CId("100"))
    assert len(videos) == 1
    assert len(audios) == 1
    assert audios[0]["codec"] == "mp4a"


@as_sync
async def test_get_bangumi_playurl_handles_omitted_dolby_and_null_audio(monkeypatch: pytest.MonkeyPatch):
    async def fake_fetch_json(scope: ExecutionScope, url: str, params: dict[str, Any] | None = None):
        return Success(
            {
                "code": 0,
                "result": {
                    "video_info": {
                        "is_preview": 0,
                        "dash": {
                            "video": [_video_stream()],
                            "audio": None,
                        },
                    }
                },
            }
        )

    monkeypatch.setattr(Fetcher, "fetch_json", fake_fetch_json)

    videos, audios = await get_bangumi_playurl(_dummy_scope(), BvId("BV1xx411c7mD"), CId("100"))
    assert len(videos) == 1
    assert audios == []


@as_sync
async def test_get_cheese_playurl_handles_null_and_omitted_audio(monkeypatch: pytest.MonkeyPatch):
    async def fake_fetch_json(scope: ExecutionScope, url: str, params: dict[str, Any] | None = None):
        return Success(
            {
                "code": 0,
                "data": {
                    "is_preview": 0,
                    "dash": {
                        "video": [_video_stream()],
                        "audio": None,
                    },
                },
            }
        )

    monkeypatch.setattr(Fetcher, "fetch_json", fake_fetch_json)

    videos, audios = await get_cheese_playurl(_dummy_scope(), AId("123"), EpisodeId("456"), CId("100"))
    assert len(videos) == 1
    assert audios == []
