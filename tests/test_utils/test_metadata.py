from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import pytest
from returns.result import Success

import yutto.api.ugc_video as ugc_video_module
import yutto.download_manager as download_manager_module
import yutto.downloader.executor as executor_module
from tests.test_processor.test_download_result import make_audio, make_resource_only_episode
from yutto.cli.cli import add_download_arguments
from yutto.cli.request_adapter import download_request_from_mapping, download_request_from_namespace
from yutto.cli.settings import load_settings_file
from yutto.core.execution import ExecutionScope
from yutto.core.request import DownloadRequest
from yutto.core.result import ArtifactKind
from yutto.download_manager import DownloadManager
from yutto.downloader.downloader import process_download
from yutto.downloader.media_muxer import MediaMuxer
from yutto.downloader.planner import DownloadPlanner
from yutto.extractor.outcome import ResolveOutcome
from yutto.types import AId, BvId, CId, EpisodeId
from yutto.utils.fetcher import Fetcher
from yutto.utils.functional import as_sync
from yutto.utils.metadata import (
    MetaData,
    build_embedded_metadata_tags,
    escape_ffmetadata_value,
    write_embedded_metadata,
)
from yutto.utils.time import get_time_str_by_stamp

if TYPE_CHECKING:
    from yutto.downloader.planner import DownloadPlan
    from yutto.types import EpisodeData, ExtractorOptions, ResolvableEpisode

pytestmark = pytest.mark.processor


def make_sample_metadata(**overrides: Any) -> MetaData:
    base: MetaData = {
        "title": "测试标题=带;特殊#字符\\斜杠",
        "show_title": "合集名称",
        "plot": "第一行简介\r\n第二行简介=测试",
        "thumb": "https://example.test/cover.jpg",
        "premiered": 1742000000,
        "dateadded": 1742000100,
        "actor": [
            {"name": "UP主A", "role": "UP主", "thumb": "", "profile": "", "order": 0},
            {"name": "UP主B", "role": "剪辑", "thumb": "", "profile": "", "order": 1},
        ],
        "genre": ["科技", "教程"],
        "tag": ["标签A", "标签B"],
        "source": "",
        "original_filename": "episode",
        "website": "https://www.bilibili.com/video/BV1xx411c7mD",
        "chapter_info_data": [],
    }
    return {**base, **overrides}


def test_escape_ffmetadata_value_handles_special_chars_and_newlines():
    assert escape_ffmetadata_value("a=b;c#d\\e\r\nf\rg\0h") == "a\\=b\\;c\\#d\\\\e\\\nf\\\ngh"


def test_build_embedded_metadata_tags_matches_ytdlp_mapping():
    metadata = make_sample_metadata()
    expected_date = get_time_str_by_stamp(metadata["premiered"], "%Y%m%d")

    assert build_embedded_metadata_tags(metadata) == {
        "title": "测试标题=带;特殊#字符\\斜杠",
        "artist": "UP主A, UP主B",
        "date": expected_date,
        "description": "第一行简介\r\n第二行简介=测试",
        "synopsis": "第一行简介\r\n第二行简介=测试",
        "purl": "https://www.bilibili.com/video/BV1xx411c7mD",
        "comment": "https://www.bilibili.com/video/BV1xx411c7mD",
        "genre": "标签A, 标签B",
        "show": "合集名称",
        "album": "合集名称",
    }


def test_build_embedded_metadata_tags_handles_fallbacks_and_empty_fields():
    metadata = make_sample_metadata(
        title="单集标题",
        show_title="单集标题",
        plot="   ",
        premiered=0,
        actor=[],
        genre=["科技", "教程"],
        tag=[],
        website="",
    )

    assert build_embedded_metadata_tags(metadata) == {
        "title": "单集标题",
        "genre": "科技, 教程",
    }


def test_write_embedded_metadata_combines_tags_and_chapters(tmp_path: Path):
    metadata = make_sample_metadata(title="", show_title="", actor=[], genre=[], tag=[], plot="简介", website="")
    target = tmp_path / "episode_metadata.ini"

    write_embedded_metadata(
        metadata,
        "回退标题",
        [{"start": 0, "end": 10, "content": "开场=介绍"}],
        target,
    )

    content = target.read_text(encoding="utf-8")
    assert content.startswith(";FFMETADATA1\n")
    assert "title=回退标题\n" in content
    assert "description=简介\n" in content
    assert "[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=10\ntitle=开场\\=介绍\n" in content


def test_embed_metadata_config_and_rpc_defaults(tmp_path: Path):
    config = tmp_path / "yutto.toml"
    config.write_text("[resource]\nembed_metadata = true\n", encoding="utf-8")
    settings = load_settings_file(config)

    parser = argparse.ArgumentParser()
    add_download_arguments(parser, settings)
    cli_request = download_request_from_namespace(parser.parse_args(["BV1xx"]))
    assert cli_request.resources.embed_metadata is True
    assert cli_request.resources.metadata is False

    rpc_request = download_request_from_mapping({"source": {"url": "BV1xx"}}, settings)
    assert rpc_request.resources.embed_metadata is True
    rpc_override = download_request_from_mapping(
        {"source": {"url": "BV1xx"}, "resources": {"embed_metadata": False}},
        settings,
    )
    assert rpc_override.resources.embed_metadata is False


@as_sync
async def test_download_manager_requests_metadata_when_embed_metadata_is_enabled(monkeypatch: pytest.MonkeyPatch):
    captured: dict[str, Any] = {}

    class FakeExtractor:
        def resolve_shortcut(self, url: str) -> tuple[bool, str]:
            return True, f"https://example.com/{url}"

        def match(self, url: str) -> bool:
            return url == "https://example.com/BV1embed"

        async def __call__(
            self,
            scope: ExecutionScope,
            options: ExtractorOptions,
        ) -> ResolveOutcome[ResolvableEpisode, Any]:
            captured.update(options)
            return ResolveOutcome(items=())

    async def fake_validate_user_info(scope: ExecutionScope, requirements: dict[str, bool]) -> bool:
        return True

    async def fake_get_redirected_url(scope: ExecutionScope, url: str):
        return Success(url)

    monkeypatch.setattr(download_manager_module, "UgcVideoExtractor", FakeExtractor)
    monkeypatch.setattr(download_manager_module, "validate_user_info", fake_validate_user_info)
    monkeypatch.setattr(Fetcher, "get_redirected_url", fake_get_redirected_url)

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {"metadata": False, "embed_metadata": True},
        }
    )
    await DownloadManager().resolve_request(ExecutionScope(cast("Any", object())), request)

    assert captured["require_metadata"] is True


def test_write_embedded_metadata_uses_lf_line_endings(tmp_path: Path):
    metadata = make_sample_metadata(plot="第一行\r\n第二行")
    target = tmp_path / "episode_metadata.ini"

    write_embedded_metadata(metadata, "回退标题", (), target)

    raw = target.read_bytes()
    assert b"\r" not in raw
    assert "description=第一行\\\n第二行\n".encode() in raw


@as_sync
async def test_ugc_metadata_uses_video_title_for_single_page_and_part_for_multi_page(
    monkeypatch: pytest.MonkeyPatch,
):
    async def fake_single_page_info(_scope: ExecutionScope, _avid: Any) -> dict[str, Any]:
        return {
            "avid": BvId("BV1single0001"),
            "aid": AId("1"),
            "bvid": BvId("BV1single0001"),
            "episode_id": EpisodeId(""),
            "is_bangumi": False,
            "picture": "",
            "title": "相机评测",
            "pubdate": 1742000000,
            "description": "简介",
            "pages": [{"cid": CId("101"), "part": "正片"}],
            "actor": [],
            "tag": ["相机"],
            "genre": ["数码"],
        }

    monkeypatch.setattr(ugc_video_module, "get_ugc_video_info", fake_single_page_info)
    single_list = await ugc_video_module.get_ugc_video_list(
        ExecutionScope(cast("Any", object())),
        BvId("BV1single0001"),
    )
    assert single_list["pages"][0]["metadata"]["title"] == "相机评测"
    assert single_list["pages"][0]["metadata"]["show_title"] == "相机评测"

    async def fake_multi_page_info(_scope: ExecutionScope, _avid: Any) -> dict[str, Any]:
        return {
            "avid": BvId("BV1multi00001"),
            "aid": AId("2"),
            "bvid": BvId("BV1multi00001"),
            "episode_id": EpisodeId(""),
            "is_bangumi": False,
            "picture": "",
            "title": "相机评测",
            "pubdate": 1742000000,
            "description": "简介",
            "pages": [
                {"cid": CId("201"), "part": "开箱"},
                {"cid": CId("202"), "part": "夜拍"},
            ],
            "actor": [],
            "tag": ["相机"],
            "genre": ["数码"],
        }

    monkeypatch.setattr(ugc_video_module, "get_ugc_video_info", fake_multi_page_info)
    multi_list = await ugc_video_module.get_ugc_video_list(
        ExecutionScope(cast("Any", object())),
        BvId("BV1multi00001"),
    )
    assert multi_list["pages"][0]["metadata"]["title"] == "开箱"
    assert multi_list["pages"][1]["metadata"]["title"] == "夜拍"


def test_planner_separates_nfo_metadata_and_embedded_metadata(tmp_path: Path):
    episode = make_resource_only_episode()
    episode["metadata"] = make_sample_metadata()
    episode["audios"] = [make_audio("mp4a")]

    embed_only_request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {"video": False, "audio": True, "metadata": False, "embed_metadata": True, "cover": False},
            "output": {"directory": tmp_path / "out", "temporary_directory": tmp_path / "tmp"},
        }
    )
    embed_only_plan = DownloadPlanner().plan(episode, embed_only_request)
    assert embed_only_plan.resources.has_metadata is False
    assert embed_only_plan.resources.embed_metadata is True
    assert embed_only_plan.resources.embedded_metadata is not None

    both_request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {"video": False, "audio": True, "metadata": True, "embed_metadata": True, "cover": False},
            "output": {"directory": tmp_path / "out", "temporary_directory": tmp_path / "tmp"},
        }
    )
    both_plan = DownloadPlanner().plan(episode, both_request)
    assert both_plan.resources.has_metadata is True
    assert both_plan.resources.embed_metadata is True
    assert both_plan.resources.embedded_metadata is not None

    metadata_only_request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {"video": False, "audio": False, "metadata": True, "embed_metadata": True, "cover": False},
            "output": {"directory": tmp_path / "out", "temporary_directory": tmp_path / "tmp"},
        }
    )
    metadata_only_plan = DownloadPlanner().plan(episode, metadata_only_request)
    assert metadata_only_plan.resources.has_metadata is True
    assert metadata_only_plan.resources.embed_metadata is False
    assert metadata_only_plan.resources.embedded_metadata is None


@as_sync
async def test_metadata_only_with_embed_metadata_preserves_existing_metadata_ini(tmp_path: Path):
    episode = make_resource_only_episode()
    episode["subtitles"] = []
    episode["danmaku"] = {"source_type": None, "save_type": None, "data": []}
    episode["cover_data"] = None
    episode["metadata"] = make_sample_metadata()

    output_dir = tmp_path / "output/series"
    output_dir.mkdir(parents=True)
    existing_ini = output_dir / "episode_metadata.ini"
    existing_ini.write_text("user-owned-file", encoding="utf-8")

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {
                "video": False,
                "audio": False,
                "danmaku": False,
                "subtitle": False,
                "cover": False,
                "chapter_info": False,
                "metadata": True,
                "embed_metadata": True,
            },
            "output": {
                "directory": tmp_path / "output",
                "temporary_directory": None,
            },
        }
    )

    result = await process_download(ExecutionScope(cast("Any", object())), episode, request)

    assert (output_dir / "episode.nfo").exists()
    assert any(a.kind is ArtifactKind.METADATA for a in result.artifacts)
    assert existing_ini.read_text(encoding="utf-8") == "user-owned-file"


async def _write_synthetic_video_and_audio(_scope: ExecutionScope, plan: DownloadPlan) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:d=3",
            "-c:v",
            "libx264",
            "-t",
            "3",
            "-f",
            "mp4",
            str(plan.paths.video),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-c:a",
            "aac",
            "-t",
            "3",
            "-f",
            "mp4",
            str(plan.paths.audio),
        ],
        check=True,
        capture_output=True,
    )


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe required for container metadata integration test",
)
@pytest.mark.parametrize(
    ("output_format", "with_chapters", "with_nfo"),
    [
        ("mp4", True, False),
        ("mp4", False, True),
        ("mkv", True, False),
        ("mkv", False, False),
    ],
)
@as_sync
async def test_ffmpeg_embeds_metadata_into_video_containers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    output_format: Literal["mp4", "mkv"],
    with_chapters: bool,
    with_nfo: bool,
):
    metadata = make_sample_metadata()
    episode = make_resource_only_episode()
    episode["subtitles"] = []
    episode["danmaku"] = {"source_type": None, "save_type": None, "data": []}
    episode["cover_data"] = None
    episode["metadata"] = metadata
    episode["videos"] = [
        {
            "url": "https://example.test/video",
            "mirrors": [],
            "codec": "avc",
            "width": 64,
            "height": 64,
            "quality": 80,
        }
    ]
    episode["audios"] = [make_audio("mp4a")]
    episode["chapter_info_data"] = [{"start": 0, "end": 2, "content": "片头=开场"}] if with_chapters else []

    monkeypatch.setattr(executor_module, "download_video_and_audio", _write_synthetic_video_and_audio)

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {
                "video": True,
                "audio": True,
                "danmaku": False,
                "subtitle": False,
                "cover": False,
                "chapter_info": with_chapters,
                "metadata": with_nfo,
                "embed_metadata": True,
            },
            "stream": {
                "video_quality": 80,
                "video_download_codec": "avc",
                "video_save_codec": "copy",
                "audio_quality": 30280,
                "audio_download_codec": "mp4a",
                "audio_save_codec": "copy",
            },
            "output": {
                "directory": tmp_path / "output",
                "temporary_directory": tmp_path / "temporary",
                "format": output_format,
            },
        }
    )

    result = await process_download(ExecutionScope(cast("Any", object())), episode, request)

    output_file = tmp_path / f"output/series/episode.{output_format}"
    assert output_file.exists()
    assert not (tmp_path / "temporary/series/episode_metadata.ini").exists()
    assert not (tmp_path / "temporary/series/episode_chapter_info.ini").exists()
    assert (tmp_path / "output/series/episode.nfo").exists() is with_nfo
    assert any(a.kind is ArtifactKind.METADATA for a in result.artifacts) is with_nfo

    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_chapters", str(output_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    probed = json.loads(probe.stdout)
    tags = {k.lower(): v for k, v in probed["format"].get("tags", {}).items()}
    expected_date = get_time_str_by_stamp(metadata["premiered"], "%Y%m%d")

    assert tags["title"] == "测试标题=带;特殊#字符\\斜杠"
    assert tags["artist"] == "UP主A, UP主B"
    assert tags["date"] == expected_date
    assert tags["description"] == "第一行简介\n第二行简介=测试"
    assert tags["synopsis"] == "第一行简介\n第二行简介=测试"
    assert tags["comment"] == "https://www.bilibili.com/video/BV1xx411c7mD"
    assert tags["genre"] == "标签A, 标签B"
    assert tags["show"] == "合集名称"
    assert tags["album"] == "合集名称"
    if output_format == "mkv":
        assert tags["purl"] == "https://www.bilibili.com/video/BV1xx411c7mD"

    chapters = probed.get("chapters", [])
    if with_chapters:
        assert len(chapters) == 1
        assert chapters[0]["tags"]["title"] == "片头=开场"
    else:
        assert chapters == []


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe required for audio metadata integration test",
)
@as_sync
async def test_ffmpeg_embeds_metadata_into_audio_only_m4a(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    metadata = make_sample_metadata()
    episode: EpisodeData = make_resource_only_episode()
    episode["subtitles"] = []
    episode["danmaku"] = {"source_type": None, "save_type": None, "data": []}
    episode["cover_data"] = None
    episode["metadata"] = metadata
    episode["audios"] = [make_audio("mp4a")]

    async def write_synthetic_audio(_scope: ExecutionScope, plan: DownloadPlan) -> None:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=44100:cl=stereo",
                "-c:a",
                "aac",
                "-t",
                "2",
                "-f",
                "mp4",
                str(plan.paths.audio),
            ],
            check=True,
            capture_output=True,
        )

    monkeypatch.setattr(executor_module, "download_video_and_audio", write_synthetic_audio)

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {
                "video": False,
                "audio": True,
                "danmaku": False,
                "subtitle": False,
                "cover": False,
                "chapter_info": False,
                "metadata": False,
                "embed_metadata": True,
            },
            "stream": {
                "audio_quality": 30280,
                "audio_download_codec": "mp4a",
                "audio_save_codec": "copy",
            },
            "output": {
                "directory": tmp_path / "output",
                "temporary_directory": tmp_path / "temporary",
            },
        }
    )

    temp_dir = tmp_path / "temporary/series"
    temp_dir.mkdir(parents=True)
    existing_ini = temp_dir / "episode_metadata.ini"
    existing_ini.write_text("do-not-delete", encoding="utf-8")

    await process_download(ExecutionScope(cast("Any", object())), episode, request)

    output_file = tmp_path / "output/series/episode.m4a"
    assert output_file.exists()
    assert existing_ini.read_text(encoding="utf-8") == "do-not-delete"
    assert list(temp_dir.glob(".*_metadata_*.ini")) == []

    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(output_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    tags = {k.lower(): v for k, v in json.loads(probe.stdout)["format"].get("tags", {}).items()}
    assert tags["title"] == "测试标题=带;特殊#字符\\斜杠"
    assert tags["artist"] == "UP主A, UP主B"
    assert tags["description"] == "第一行简介\n第二行简介=测试"
    assert tags["comment"] == "https://www.bilibili.com/video/BV1xx411c7mD"


@as_sync
async def test_media_muxer_uses_short_temp_metadata_filename_for_long_chinese_stem(tmp_path: Path):
    long_stem = "汉" * 79
    episode = make_resource_only_episode()
    episode["info"]["path"] = Path("series") / long_stem
    episode["metadata"] = make_sample_metadata()
    episode["audios"] = [make_audio("mp4a")]

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {
                "video": False,
                "audio": True,
                "danmaku": False,
                "subtitle": False,
                "cover": False,
                "chapter_info": False,
                "metadata": False,
                "embed_metadata": True,
            },
            "output": {
                "directory": tmp_path / "output",
                "temporary_directory": tmp_path / "temporary",
            },
        }
    )
    plan = DownloadPlanner().plan(episode, request)
    plan.paths.output_dir.mkdir(parents=True, exist_ok=True)
    plan.paths.temporary_dir.mkdir(parents=True, exist_ok=True)
    plan.paths.audio.write_bytes(b"audio")

    observed_metadata_paths: list[Path] = []

    class RecordingFFmpeg:
        async def exec_async(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
            metadata_idx = args.index("-i", args.index("-i") + 1) + 1
            metadata_path = Path(args[metadata_idx])
            observed_metadata_paths.append(metadata_path)
            assert metadata_path.exists()
            assert metadata_path.read_text(encoding="utf-8").startswith(";FFMETADATA1\n")
            plan.paths.output.write_bytes(b"muxed")
            return subprocess.CompletedProcess(args=["ffmpeg", *args], returncode=0, stdout=b"", stderr=b"")

    await MediaMuxer(ffmpeg=RecordingFFmpeg()).mux(plan)

    assert len(observed_metadata_paths) == 1
    temp_metadata_path = observed_metadata_paths[0]
    assert temp_metadata_path.parent == plan.paths.temporary_dir
    assert temp_metadata_path.name.startswith(".yutto_metadata_")
    assert temp_metadata_path.name.endswith(".ini")
    assert long_stem not in temp_metadata_path.name
    assert len(temp_metadata_path.name.encode("utf-8")) <= 255
    assert not temp_metadata_path.exists()


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe required for long filename metadata integration test",
)
@pytest.mark.parametrize("output_format", ["mp4", "mkv"])
@as_sync
async def test_ffmpeg_embeds_metadata_with_long_chinese_filename(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    output_format: Literal["mp4", "mkv"],
):
    long_stem = "汉" * 79
    metadata = make_sample_metadata()
    episode = make_resource_only_episode()
    episode["info"]["path"] = Path("series") / long_stem
    episode["subtitles"] = []
    episode["danmaku"] = {"source_type": None, "save_type": None, "data": []}
    episode["cover_data"] = None
    episode["metadata"] = metadata
    episode["videos"] = [
        {
            "url": "https://example.test/video",
            "mirrors": [],
            "codec": "avc",
            "width": 64,
            "height": 64,
            "quality": 80,
        }
    ]
    episode["audios"] = [make_audio("mp4a")]
    episode["chapter_info_data"] = [{"start": 0, "end": 2, "content": "片头=开场"}]

    monkeypatch.setattr(executor_module, "download_video_and_audio", _write_synthetic_video_and_audio)

    request = DownloadRequest.model_validate(
        {
            "source": {"url": "BV1embed"},
            "resources": {
                "video": True,
                "audio": True,
                "danmaku": False,
                "subtitle": False,
                "cover": False,
                "chapter_info": True,
                "metadata": False,
                "embed_metadata": True,
            },
            "stream": {
                "video_quality": 80,
                "video_download_codec": "avc",
                "video_save_codec": "copy",
                "audio_quality": 30280,
                "audio_download_codec": "mp4a",
                "audio_save_codec": "copy",
            },
            "output": {
                "directory": tmp_path / "output",
                "temporary_directory": tmp_path / "temporary",
                "format": output_format,
            },
        }
    )

    await process_download(ExecutionScope(cast("Any", object())), episode, request)

    output_file = tmp_path / "output" / "series" / f"{long_stem}.{output_format}"
    assert output_file.exists()
    assert list((tmp_path / "temporary/series").glob(".*_metadata_*.ini")) == []

    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_chapters", str(output_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    probed = json.loads(probe.stdout)
    tags = {k.lower(): v for k, v in probed["format"].get("tags", {}).items()}
    assert tags["title"] == "测试标题=带;特殊#字符\\斜杠"
    assert len(probed.get("chapters", [])) == 1
    assert probed["chapters"][0]["tags"]["title"] == "片头=开场"
