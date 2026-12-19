from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import yutto.__main__ as main_module
import yutto.validator as validator_module
from yutto.cli.cli import add_download_arguments, cli, handle_default_subcommand
from yutto.cli.request_adapter import (
    download_request_from_mapping,
    download_request_from_namespace,
    download_request_parser_from_settings,
)
from yutto.cli.settings import YuttoSettings, load_settings_file
from yutto.core.request import DownloadRequest

pytestmark = pytest.mark.processor


def parse_download_args(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    add_download_arguments(parser, YuttoSettings())
    return parser.parse_args(arguments)


def test_default_namespace_maps_to_grouped_core_request():
    request = download_request_from_namespace(parse_download_args(["BV1xx411c7mD"]))

    assert request.source.url == "BV1xx411c7mD"
    assert request.access.auth_profile == "default"
    assert request.scope.batch is False
    assert request.selection.episodes == "1~-1"
    assert request.selection.skip_preview is False
    assert request.resources.video is True
    assert request.resources.metadata is False
    assert request.stream.video_download_codec == "avc"
    assert request.stream.video_save_codec == "copy"
    assert request.output.directory == Path()
    assert request.network.block_size_bytes == 512 * 1024
    assert request.danmaku.format == "ass"


def test_namespace_adapter_preserves_download_semantics(tmp_path: Path):
    request = download_request_from_namespace(
        parse_download_args(
            [
                "BV1xx411c7mD",
                "--auth",
                "SESSDATA=token; bili_jct=csrf",
                "--auth-file",
                str(tmp_path / "auth.toml"),
                "--auth-profile",
                "secondary",
                "--login-strict",
                "--vip-strict",
                "--batch",
                "--episodes",
                "2,4~6",
                "--with-extra-episodes",
                "--skip-preview",
                "--batch-filter-start-time",
                "2026-01-01",
                "--batch-filter-end-time",
                "2026-02-01",
                "--video-only",
                "--no-danmaku",
                "--no-subtitle",
                "--subtitle-types",
                "cc,ai-asr",
                "--with-metadata",
                "--no-cover",
                "--no-chapter-info",
                "--ai-translation-language",
                "en",
                "--video-quality",
                "80",
                "--audio-quality",
                "30232",
                "--vcodec",
                "hevc:h264",
                "--acodec",
                "flac:aac",
                "--download-vcodec-priority",
                "hevc,avc,av1",
                "--dir",
                str(tmp_path / "output"),
                "--tmp-dir",
                str(tmp_path / "temporary"),
                "--output-format",
                "mkv",
                "--output-format-audio-only",
                "flac",
                "--overwrite",
                "--subpath-template",
                "{title}/{name}",
                "--metadata-format-premiered",
                "%Y",
                "--proxy",
                "no",
                "--fetch-workers",
                "3",
                "--num-workers",
                "4",
                "--block-size",
                "1.25",
                "--download-interval",
                "5",
                "--banned-mirrors-pattern",
                "example\\.com",
                "--danmaku-format",
                "protobuf",
                "--danmaku-font-size",
                "36",
                "--danmaku-font",
                "Sans",
                "--danmaku-opacity",
                "0.5",
                "--danmaku-display-region-ratio",
                "0.75",
                "--danmaku-speed",
                "1.5",
                "--danmaku-block-fixed",
                "--danmaku-block-scroll",
                "--danmaku-block-reverse",
                "--danmaku-block-special",
                "--danmaku-block-colorful",
                "--danmaku-block-keyword-patterns",
                "spoiler,广告",
            ]
        )
    )

    assert request.source.model_dump() == {"url": "BV1xx411c7mD"}
    assert request.access.model_dump() == {
        "auth_profile": "secondary",
        "login_strict": True,
        "vip_strict": True,
    }
    assert request.scope.model_dump() == {"batch": True, "with_extra_episodes": True}
    assert request.selection.model_dump() == {
        "episodes": "2,4~6",
        "skip_preview": True,
        "start_time": "2026-01-01",
        "end_time": "2026-02-01",
    }
    assert request.resources.model_dump() == {
        "video": True,
        "audio": False,
        "danmaku": False,
        "subtitle": False,
        "subtitle_languages": None,
        "subtitle_types": ("cc", "ai-asr"),
        "metadata": True,
        "cover": False,
        "chapter_info": False,
        "save_cover": False,
        "ai_translation_language": "en",
    }
    assert request.stream.model_dump() == {
        "video_quality": 80,
        "audio_quality": 30232,
        "video_download_codec": "hevc",
        "video_save_codec": "h264",
        "video_download_codec_priority": ["hevc", "avc", "av1"],
        "audio_download_codec": "flac",
        "audio_save_codec": "aac",
    }
    assert request.output.model_dump() == {
        "directory": tmp_path / "output",
        "temporary_directory": tmp_path / "temporary",
        "format": "mkv",
        "audio_only_format": "flac",
        "overwrite": True,
        "subpath_template": "{title}/{name}",
        "metadata_format_premiered": "%Y",
    }
    assert request.network.model_dump() == {
        "proxy": "no",
        "fetch_workers": 3,
        "download_workers": 4,
        "block_size_bytes": 1_310_720,
        "download_interval": 5,
        "banned_mirrors_pattern": r"example\.com",
    }
    assert request.danmaku.model_dump() == {
        "format": "protobuf",
        "font_size": 36,
        "font": "Sans",
        "opacity": 0.5,
        "display_region_ratio": 0.75,
        "speed": 1.5,
        "block_top": True,
        "block_bottom": True,
        "block_scroll": True,
        "block_reverse": True,
        "block_special": True,
        "block_colorful": True,
        "block_keyword_patterns": ["spoiler", "广告"],
    }


@pytest.mark.parametrize(
    ("arguments", "languages", "subtitle"),
    [
        ([], ["zh"], True),
        (["--subtitle-languages", "zh,en"], ["zh", "en"], True),
        (["--subtitle-languages", " zh-CN , en "], ["zh-CN", "en"], True),
        (["--subtitle-languages", "all"], None, True),
        (["--subtitle-only", "--subtitle-languages", "en"], ["en"], True),
        (["--no-subtitle", "--subtitle-languages", "zh,en"], ["zh", "en"], False),
        (["--subtitle-languages", "zh,en", "--no-subtitle"], ["zh", "en"], False),
    ],
)
def test_subtitle_language_cli_overrides_config(
    tmp_path: Path, arguments: list[str], languages: list[str] | None, subtitle: bool
):
    config = tmp_path / "yutto.toml"
    config.write_text('[resource]\nsubtitle_languages = ["zh"]\n', encoding="utf-8")
    settings = load_settings_file(config)
    parser = argparse.ArgumentParser()
    add_download_arguments(parser, settings)

    request = download_request_from_namespace(parser.parse_args(["BV1xx", *arguments]))

    assert request.resources.subtitle_languages == languages
    assert request.resources.subtitle is subtitle
    if "--subtitle-only" in arguments:
        assert request.resources.video is False
        assert request.resources.audio is False


@pytest.mark.parametrize("value", ["", " ", "zh,", ",en", "zh,,en"])
def test_subtitle_language_cli_rejects_empty_codes(value: str):
    with pytest.raises(SystemExit) as exc_info:
        parse_download_args(["BV1xx", "--subtitle-languages", value])

    assert exc_info.value.code == 2


def test_subtitle_language_defaults_and_rpc_overrides():
    assert DownloadRequest.model_validate({"source": {"url": "BV1xx"}}).resources.subtitle_languages is None
    assert download_request_from_namespace(parse_download_args(["BV1xx"])).resources.subtitle_languages is None
    settings = YuttoSettings.model_validate({"resource": {"subtitle_languages": ["zh", "en"]}})
    payload: dict[str, Any] = {"source": {"url": "BV1xx"}}
    assert download_request_from_mapping(payload, settings).resources.subtitle_languages == ["zh", "en"]
    payload["resources"] = {"subtitle_languages": None}
    assert download_request_from_mapping(payload, settings).resources.subtitle_languages is None
    payload["resources"] = {"subtitle_languages": []}
    assert download_request_from_mapping(payload, settings).resources.subtitle_languages == []
    payload["resources"] = {"subtitle_languages": ["ja"]}
    assert download_request_from_mapping(payload, settings).resources.subtitle_languages == ["ja"]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ([], ("cc", "ai-asr")),
        (["--subtitle-types", "all"], None),
        (["--subtitle-types", " ALL "], None),
        (["--subtitle-types", "cc"], ("cc",)),
        (["--subtitle-types", "ai"], ("ai",)),
        (["--subtitle-types", "ai-asr"], ("ai-asr",)),
        (["--subtitle-types", "ai-translate"], ("ai-translate",)),
        (["--subtitle-types", " AI-Translate , CC , ai-translate "], ("ai-translate", "cc")),
        (["--subtitle-types", "cc", "--subtitle-types", "ai-translate"], ("ai-translate",)),
        (["--subtitle-types", "cc", "--subtitle-types", "all"], None),
    ],
)
def test_subtitle_types_cli_overrides_config(tmp_path: Path, arguments: list[str], expected: tuple[str, ...] | None):
    config = tmp_path / "yutto.toml"
    config.write_text('[resource]\nsubtitle_types = ["cc", "ai-asr", "cc"]\n', encoding="utf-8")
    settings = load_settings_file(config)
    parser = argparse.ArgumentParser()
    add_download_arguments(parser, settings)

    request = download_request_from_namespace(parser.parse_args(["BV1xx", *arguments]))

    assert request.resources.subtitle_types == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        ",",
        "cc,",
        ",ai",
        "cc,,ai",
        "invalid",
        "manual",
        "ai-unknown",
        "all,cc",
        "cc,all",
        "all,all",
    ],
)
def test_subtitle_types_cli_rejects_invalid_values(value: str):
    with pytest.raises(SystemExit) as exc_info:
        parse_download_args(["BV1xx", "--subtitle-types", value])

    assert exc_info.value.code == 2


def test_subtitle_types_toml_empty_and_invalid(tmp_path: Path):
    empty_config = tmp_path / "empty.toml"
    empty_config.write_text("[resource]\nsubtitle_types = []\n", encoding="utf-8")
    empty_settings = load_settings_file(empty_config)
    assert empty_settings.resource.subtitle_types == []
    parser = argparse.ArgumentParser()
    add_download_arguments(parser, empty_settings)
    assert download_request_from_namespace(parser.parse_args(["BV1xx"])).resources.subtitle_types == ()
    assert (
        download_request_from_namespace(
            parser.parse_args(["BV1xx", "--subtitle-types", "all"])
        ).resources.subtitle_types
        is None
    )

    for bad_toml in [
        '[resource]\nsubtitle_types = ["invalid"]\n',
        '[resource]\nsubtitle_types = ["all"]\n',
        '[resource]\nsubtitle_types = ["manual"]\n',
        '[resource]\nsubtitle_types = "cc"\n',
    ]:
        bad_config = tmp_path / "bad.toml"
        bad_config.write_text(bad_toml, encoding="utf-8")
        with pytest.raises(ValueError):
            load_settings_file(bad_config)


def test_subtitle_types_defaults_and_rpc_overrides():
    assert DownloadRequest.model_validate({"source": {"url": "BV1xx"}}).resources.subtitle_types is None
    assert download_request_from_namespace(parse_download_args(["BV1xx"])).resources.subtitle_types is None
    settings = YuttoSettings.model_validate({"resource": {"subtitle_types": ["cc", "ai-asr", "cc"]}})
    payload: dict[str, Any] = {"source": {"url": "BV1xx"}}
    assert download_request_from_mapping(payload, settings).resources.subtitle_types == ("cc", "ai-asr")
    payload["resources"] = {"subtitle_types": None}
    assert download_request_from_mapping(payload, settings).resources.subtitle_types is None
    payload["resources"] = {"subtitle_types": []}
    assert download_request_from_mapping(payload, settings).resources.subtitle_types == ()
    payload["resources"] = {"subtitle_types": ["ai-translate", "cc", "ai-translate"]}
    assert download_request_from_mapping(payload, settings).resources.subtitle_types == ("ai-translate", "cc")
    for invalid_value in [["invalid"], ["all"], "cc"]:
        with pytest.raises(ValueError):
            DownloadRequest.model_validate({"source": {"url": "BV1xx"}, "resources": {"subtitle_types": invalid_value}})


def test_cli_and_secret_options_do_not_cross_core_boundary(tmp_path: Path):
    request = download_request_from_namespace(
        parse_download_args(
            [
                "BV1xx411c7mD",
                "--auth",
                "SESSDATA=secret; bili_jct=secret",
                "--auth-file",
                str(tmp_path / "auth.toml"),
                "--sessdata",
                "legacy-secret",
                "--no-color",
                "--no-progress",
                "--debug",
                "--no-inherit",
            ]
        )
    )

    payload: dict[str, Any] = request.model_dump()
    excluded = {
        "auth",
        "auth_file",
        "sessdata",
        "no_color",
        "no_progress",
        "debug",
        "no_inherit",
        "config",
        "aliases",
    }
    assert not excluded & _all_keys(payload)
    assert "secret" not in request.model_dump_json()


def test_adapter_rejects_unvalidated_codec_pair():
    args = parse_download_args(["BV1xx411c7mD"])
    args.vcodec = "avc"

    with pytest.raises(ValueError, match="vcodec must contain exactly one"):
        download_request_from_namespace(args)


def test_cover_only_request_keeps_existing_save_cover_semantics():
    request = download_request_from_namespace(
        parse_download_args(
            [
                "BV1xx",
                "--cover-only",
            ]
        )
    )

    assert request.resources.cover is True
    assert request.resources.save_cover is True
    assert not any(
        (
            request.resources.video,
            request.resources.audio,
            request.resources.danmaku,
            request.resources.subtitle,
            request.resources.metadata,
            request.resources.chapter_info,
        )
    )


def test_core_rejects_save_cover_when_cover_is_disabled():
    with pytest.raises(ValueError, match="save_cover requires cover"):
        DownloadRequest.model_validate(
            {
                "source": {"url": "BV1xx"},
                "resources": {"cover": False, "save_cover": True},
            }
        )


@pytest.mark.parametrize("priority", [[], ["hevc", "av1"]])
def test_core_rejects_video_codec_priority_without_selected_codec(priority: list[str]):
    with pytest.raises(ValueError, match="video_download_codec"):
        DownloadRequest.model_validate(
            {
                "source": {"url": "BV1xx"},
                "stream": {
                    "video_download_codec": "avc",
                    "video_download_codec_priority": priority,
                },
            }
        )


def test_rpc_mapping_inherits_local_settings_without_credentials():
    settings = YuttoSettings.model_validate(
        {
            "basic": {
                "video_quality": 80,
                "proxy": "no",
                "dir": "configured-downloads",
                "tmp_dir": "configured-temporary",
                "sessdata": "legacy-secret",
            },
            "resource": {"require_subtitle": False, "require_metadata": True},
            "auth": {
                "auth": "SESSDATA=inline-secret",
                "auth_profile": "work",
            },
            "danmaku": {"block_fixed": True},
        }
    )
    request = download_request_from_mapping(
        {
            "source": {"url": "BV1xx"},
            "stream": {"video_quality": 116},
        },
        settings,
    )

    assert request.access.auth_profile == "work"
    assert request.stream.video_quality == 116
    assert request.network.proxy == "no"
    assert request.resources.subtitle is False
    assert request.resources.metadata is True
    assert request.danmaku.block_top is True
    assert request.danmaku.block_bottom is True
    assert request.output.directory == Path()
    assert "inline-secret" not in request.model_dump_json()
    assert "legacy-secret" not in request.model_dump_json()


@pytest.mark.parametrize("command_prefix", ["", "download "], ids=["implicit-download", "explicit-download"])
def test_task_list_preserves_inheritance_and_per_item_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command_prefix: str,
):
    config = tmp_path / "yutto.toml"
    config.write_text('[basic]\ndir = "configured"\n[auth]\nauth_file = "configured-auth.toml"\n')
    monkeypatch.setattr(main_module.sys, "argv", ["yutto", "--config", str(config)])
    monkeypatch.setattr(validator_module, "FFmpeg", lambda: SimpleNamespace(video_encodecs=[], audio_encodecs=[]))
    nested = tmp_path / "nested.txt"
    nested.write_text(f"{command_prefix}BV1nested --auth-profile nested")
    task_list = tmp_path / "downloads.txt"
    task_list.write_text(
        "\n".join(
            [
                f"{command_prefix}BV1first --proxy no --fetch-workers 2 --num-workers 3 --auth-profile first",
                f"{command_prefix}BV1second --no-inherit --proxy auto --fetch-workers 5 --num-workers 7 --auth-profile second",
                f"{command_prefix}BV1third",
                f'{command_prefix}"{nested}" --proxy no',
            ]
        ),
        encoding="utf-8",
    )
    parser = cli()
    args = parser.parse_args(
        handle_default_subcommand(
            [
                str(task_list),
                "--proxy",
                "https://127.0.0.1:7890",
                "--fetch-workers",
                "4",
                "--num-workers",
                "6",
                "--auth-profile",
                "outer",
                "--auth-file",
                str(tmp_path / "outer-auth.toml"),
                "-d",
                str(tmp_path / "output"),
            ]
        )
    )
    items = main_module.flatten_args(args, parser)
    requests = [download_request_from_namespace(item) for item in items]

    assert [
        (
            request.source.url,
            request.network.proxy,
            request.network.fetch_workers,
            request.network.download_workers,
            request.access.auth_profile,
        )
        for request in requests
    ] == [
        ("BV1first", "no", 2, 3, "first"),
        ("BV1second", "auto", 5, 7, "second"),
        ("BV1third", "https://127.0.0.1:7890", 4, 6, "outer"),
        ("BV1nested", "no", 4, 6, "nested"),
    ]
    assert [request.output.directory for request in requests] == [
        tmp_path / "output",
        Path("configured"),
        tmp_path / "output",
        tmp_path / "output",
    ]
    assert [item.auth_file for item in items] == [
        tmp_path / "outer-auth.toml",
        Path("configured-auth.toml"),
        tmp_path / "outer-auth.toml",
        tmp_path / "outer-auth.toml",
    ]


def test_server_request_parser_validates_configured_defaults_eagerly():
    settings = YuttoSettings.model_validate({"basic": {"vcodec": "invalid-pair"}})

    with pytest.raises(ValueError, match="vcodec must contain exactly one"):
        download_request_parser_from_settings(settings)


def _all_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        keys: set[str] = set()
        for key, item in value.items():
            if isinstance(key, str):
                keys.add(key)
            keys.update(_all_keys(item))
        return keys
    if isinstance(value, list):
        keys = set()
        for item in value:
            keys.update(_all_keys(item))
        return keys
    return set()
