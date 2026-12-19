from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

import pytest
from returns.result import Failure, Success

from yutto._native import InvalidUrlError, UnsupportedProtocolError
from yutto.api.bangumi import get_bangumi_subtitles
from yutto.api.cheese import get_cheese_subtitles
from yutto.api.ugc_video import get_ugc_video_subtitles
from yutto.core.execution import ExecutionScope
from yutto.core.operation import ReportLevel, bind_download_report_sink
from yutto.types import AId, CId
from yutto.utils.fetcher import Fetcher
from yutto.utils.functional import as_sync
from yutto.utils.subtitle import (
    SubtitleTrackType,
    SubtitleTypeFilter,
    classify_subtitle_type,
    matches_subtitle_language,
    matches_subtitle_type,
    normalize_subtitle_url,
    resolve_subtitle_labels,
    select_subtitles,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from yutto.types import MultiLangSubtitle

pytestmark = pytest.mark.processor


def _track(
    lan: Any,
    *,
    type: Any = 0,
    subtitle_url: Any = "//subtitles.test/default",
    **extra: Any,
) -> dict[str, Any]:
    entry: dict[str, Any] = {"lan": lan, "type": type, "subtitle_url": subtitle_url}
    entry.update(extra)
    return entry


@pytest.mark.parametrize(
    ("code", "languages", "matches"),
    [
        ("zh-Hans", ["zh"], True),
        ("zh-Hant", ["zh"], True),
        ("ai-zh", ["zh"], True),
        ("ai-zh-CN", ["zh-CN"], True),
        ("en-US", ["zh", "en"], True),
        ("AI-EN", [" en "], True),
        (" AI-EN ", ["en"], True),
        ("pt-BR", ["PT"], True),
        ("zh-Hant", ["zh-Hans"], False),
        ("zh-Hans", ["ai-zh"], False),
        ("ai-zh", ["ai-zh"], True),
        ("zho", ["zh"], False),
        ("eng", ["en"], False),
        ("es", ["zh", "en"], False),
        ("   ", ["zh"], False),
        ("es", [""], False),
        ("es", [], False),
        ("es", None, True),
    ],
)
def test_language_code_matching(code: str, languages: list[str] | None, matches: bool):
    assert matches_subtitle_language(code, languages) is matches


@pytest.mark.parametrize(
    ("sub_info", "expected"),
    [
        pytest.param({"lan": "zh-CN"}, "cc", id="minimal-cc"),
        pytest.param({"lan": "en", "type": 0, "ai_type": 0, "ai_status": 0}, "cc", id="explicit-zero-flags"),
        pytest.param({"lan": "en", "type": None, "ai_type": None, "ai_status": None}, "cc", id="none-flags"),
        pytest.param({"lan": None}, "cc", id="none-lan"),
        pytest.param({"lan": 123}, "cc", id="non-str-lan"),
        pytest.param({"lan": "en", "type": True, "ai_type": True, "ai_status": True}, "cc", id="bool-true-ignored"),
        pytest.param({"lan": "en", "type": False, "ai_type": False, "ai_status": False}, "cc", id="bool-false"),
        pytest.param({"lan": "en", "ai_type": "0", "ai_status": "0"}, "cc", id="string-zero-ignored"),
        pytest.param({"lan": "en", "ai_type": "", "ai_status": {}}, "cc", id="non-int-types-ignored"),
        pytest.param({"lan": "en", "type": 0, "ai_type": 2}, "cc", id="unknown-positive-ai-type-ignored"),
        pytest.param({"lan": "en", "type": 0, "ai_status": 99}, "cc", id="unknown-positive-ai-status-ignored"),
        pytest.param({"lan": "en", "type": 0, "ai_type": -1, "ai_status": -1}, "cc", id="negative-enums-ignored"),
        pytest.param({"lan": "ai-zh"}, "ai-asr", id="ai-prefix-without-ai-type"),
        pytest.param({"lan": " AI-EN "}, "ai-asr", id="padded-uppercase-ai-prefix"),
        pytest.param({"lan": "zh-CN", "type": 1}, "ai-asr", id="type-ai-without-ai-type"),
        pytest.param({"lan": "zh-CN", "type": 1, "ai_type": 0}, "ai-asr", id="type-ai-normal"),
        pytest.param({"lan": "en", "type": 1, "ai_type": 2}, "ai-asr", id="type-ai-unknown-ai-type-defaults-asr"),
        pytest.param({"lan": "ai-en", "type": 0, "ai_type": 2}, "ai-asr", id="ai-prefix-unknown-ai-type-defaults-asr"),
        pytest.param({"lan": "zh-CN", "ai_status": 1}, "ai-asr", id="ai-status-exposure"),
        pytest.param({"lan": "zh-CN", "ai_status": 2}, "ai-asr", id="ai-status-assist"),
        pytest.param({"lan": "ai-zh", "type": 1, "ai_type": 0, "ai_status": 2}, "ai-asr", id="bilibili-ai-asr-payload"),
        pytest.param({"lan": "ai-en", "type": 1, "ai_type": True}, "ai-asr", id="ai-type-bool-true-ignored"),
        pytest.param({"lan": "ai-en", "type": 1, "ai_type": "1"}, "ai-asr", id="ai-type-str-ignored"),
        pytest.param({"lan": "zh-CN", "ai_type": 1}, "ai-translate", id="ai-type-translate-only"),
        pytest.param({"lan": "en", "type": 0, "ai_type": 1}, "ai-translate", id="cc-type-overridden-by-ai-translate"),
        pytest.param(
            {"lan": "ai-en", "type": 1, "ai_type": 1, "ai_status": 2},
            "ai-translate",
            id="bilibili-ai-translate-payload",
        ),
    ],
)
def test_classify_subtitle_type(sub_info: dict[str, Any], expected: SubtitleTrackType):
    assert classify_subtitle_type(sub_info) == expected


@pytest.mark.parametrize(
    ("sub_info", "types", "expected"),
    [
        pytest.param(_track("en", type=0), None, True, id="cc-all"),
        pytest.param(_track("en", type=0), [], False, id="cc-empty"),
        pytest.param(_track("en", type=0), ["cc"], True, id="cc-matches-cc"),
        pytest.param(_track("en", type=0), ["ai"], False, id="cc-not-ai"),
        pytest.param(_track("en", type=0), ["ai-asr"], False, id="cc-not-ai-asr"),
        pytest.param(_track("en", type=0), ["ai-translate"], False, id="cc-not-ai-translate"),
        pytest.param(_track("en", type=0), ["cc", "ai-asr"], True, id="cc-matches-cc-and-asr"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), None, True, id="asr-all"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), [], False, id="asr-empty"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), ["cc"], False, id="asr-not-cc"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), ["ai"], True, id="asr-matches-ai"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), ["ai-asr"], True, id="asr-matches-ai-asr"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), ["ai-translate"], False, id="asr-not-ai-translate"),
        pytest.param(_track("ai-zh", type=1, ai_type=0), ["cc", "ai-asr"], True, id="asr-matches-cc-and-asr"),
        pytest.param(_track("ai-en", type=1, ai_type=1), None, True, id="translate-all"),
        pytest.param(_track("ai-en", type=1, ai_type=1), [], False, id="translate-empty"),
        pytest.param(_track("ai-en", type=1, ai_type=1), ["cc"], False, id="translate-not-cc"),
        pytest.param(_track("ai-en", type=1, ai_type=1), ["ai"], True, id="translate-matches-ai"),
        pytest.param(_track("ai-en", type=1, ai_type=1), ["ai-asr"], False, id="translate-not-ai-asr"),
        pytest.param(_track("ai-en", type=1, ai_type=1), ["ai-translate"], True, id="translate-matches-ai-translate"),
        pytest.param(
            _track("ai-en", type=1, ai_type=1), ["cc", "ai-translate"], True, id="translate-matches-cc-and-translate"
        ),
    ],
)
def test_matches_subtitle_type(sub_info: dict[str, Any], types: list[SubtitleTypeFilter] | None, expected: bool):
    assert matches_subtitle_type(sub_info, types) is expected


@pytest.mark.parametrize(
    ("sub_info", "expected"),
    [
        pytest.param({"subtitle_url": "//subtitles.test/en"}, "https://subtitles.test/en", id="protocol-relative"),
        pytest.param(
            {"subtitle_url": "  //subtitles.test/en  "}, "https://subtitles.test/en", id="padded-protocol-relative"
        ),
        pytest.param({"subtitle_url": "https://subtitles.test/en"}, "https://subtitles.test/en", id="absolute-https"),
        pytest.param(
            {"subtitle_url": "HTTPS://example.test/sub.json"},
            "https://example.test/sub.json",
            id="uppercase-https-scheme",
        ),
        pytest.param({"subtitle_url": "http://subtitles.test/en"}, "http://subtitles.test/en", id="absolute-http"),
        pytest.param({}, None, id="missing-key"),
        pytest.param({"subtitle_url": None}, None, id="none"),
        pytest.param({"subtitle_url": ""}, None, id="empty"),
        pytest.param({"subtitle_url": "   "}, None, id="whitespace-only"),
        pytest.param({"subtitle_url": 123}, None, id="non-string"),
        pytest.param({"subtitle_url": "not-a-url"}, None, id="missing-scheme"),
        pytest.param({"subtitle_url": "//"}, None, id="empty-netloc-protocol-relative"),
        pytest.param({"subtitle_url": "https://"}, None, id="empty-netloc-https"),
        pytest.param({"subtitle_url": "https://[bad"}, None, id="malformed-ipv6-bracket"),
        pytest.param({"subtitle_url": "https://:443/sub"}, None, id="missing-hostname-with-port"),
        pytest.param({"subtitle_url": "https://host:bad/sub"}, None, id="invalid-port"),
        pytest.param({"subtitle_url": "https://foo bar/a"}, None, id="embedded-whitespace"),
        pytest.param({"subtitle_url": "https://subtitles.test/\ud800"}, None, id="unpaired-surrogate"),
        pytest.param({"subtitle_url": "ftp://subtitles.test/en"}, None, id="unsupported-scheme"),
    ],
)
def test_normalize_subtitle_url(sub_info: dict[str, Any], expected: str | None):
    assert normalize_subtitle_url(sub_info) == expected


@pytest.mark.parametrize(
    ("subtitles", "languages", "types", "expected"),
    [
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0, ai_status=2),
                _track("ai-en", type=1, ai_type=1, ai_status=2),
            ],
            None,
            None,
            ["zh-CN", "en", "ai-zh", "ai-en"],
            id="all-no-filter",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0, ai_status=2),
                _track("ai-en", type=1, ai_type=1, ai_status=2),
            ],
            None,
            [],
            [],
            id="empty-types",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0, ai_status=2),
                _track("ai-en", type=1, ai_type=1, ai_status=2),
            ],
            [],
            None,
            [],
            id="empty-languages",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            None,
            ["cc"],
            ["zh-CN", "en"],
            id="cc-only",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            None,
            ["ai"],
            ["ai-zh", "ai-en"],
            id="ai-all",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            None,
            ["ai-asr"],
            ["ai-zh"],
            id="ai-asr-only",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            None,
            ["ai-translate"],
            ["ai-en"],
            id="ai-translate-only",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            None,
            ["cc", "ai-asr"],
            ["zh-CN", "en", "ai-zh"],
            id="cc-and-ai-asr",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            ["zh", "en"],
            ["cc", "ai-asr"],
            ["zh-CN", "en", "ai-zh"],
            id="languages-combined-with-cc-and-ai-asr",
        ),
        pytest.param(
            [
                _track("zh-CN"),
                _track("en"),
                _track("ai-zh", type=1, ai_type=0),
                _track("ai-en", type=1, ai_type=1),
            ],
            ["en"],
            ["ai-translate"],
            ["ai-en"],
            id="single-language-combined-with-ai-translate",
        ),
        pytest.param(
            [_track("zh-CN", ai_status=2), _track("en")],
            None,
            ["cc"],
            ["en"],
            id="cc-filters-out-ai-status-track",
        ),
        pytest.param(
            [_track(" AI-EN ", type=1), {"lan": None, "subtitle_url": "//subtitles.test/none"}],
            ["en"],
            ["ai"],
            [" AI-EN "],
            id="padded-and-none-lan-handled-safely",
        ),
    ],
)
def test_select_subtitles(
    subtitles: list[dict[str, Any]],
    languages: list[str] | None,
    types: list[SubtitleTypeFilter] | None,
    expected: list[str],
):
    selected = select_subtitles(subtitles, languages, types)
    assert [sub["lan"] for sub in selected] == expected


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        (None, ["zh-CN", "zh-Hans", "zh-Hant", "ai-zh", "en", "es", "pt-BR"]),
        ([], []),
        (["zh"], ["zh-CN", "zh-Hans", "zh-Hant", "ai-zh"]),
        (["zh", "en"], ["zh-CN", "zh-Hans", "zh-Hant", "ai-zh", "en"]),
        (["ja"], []),
    ],
)
@as_sync
async def test_subtitle_api_filters_before_fetching_content(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    languages: list[str] | None,
    expected: list[str],
):
    fetched_codes: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {"lan": code, "lan_doc": f"label-{code}", "subtitle_url": f"//subtitles.test/{code}"}
                                for code in ["zh-CN", "zh-Hans", "zh-Hant", "ai-zh", "en", "es", "pt-BR"]
                            ]
                        }
                    }
                }
            )
        code = url.removeprefix("https://subtitles.test/")
        fetched_codes.append(code)
        return Success({"body": [{"from": 0, "to": 1, "content": code}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))
    subtitles = await get_subtitles(scope, AId("1"), CId("1"), languages)

    assert fetched_codes == expected
    assert subtitles == [
        {"lang": f"label-{code}", "code": code, "lines": [{"from": 0, "to": 1, "content": code}]} for code in expected
    ]


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    ("languages", "types", "expected"),
    [
        pytest.param(None, None, ["en", "ai-zh", "ai-en"], id="default-all"),
        pytest.param(None, [], [], id="empty-types"),
        pytest.param(["zh", "en"], None, ["en", "ai-zh", "ai-en"], id="explicit-all-types"),
        pytest.param(["zh", "en"], ["cc"], ["en"], id="explicit-cc"),
        pytest.param(["zh", "en"], ["ai"], ["ai-zh", "ai-en"], id="explicit-ai"),
        pytest.param(["zh", "en"], ["ai-asr"], ["ai-zh"], id="explicit-ai-asr"),
        pytest.param(["zh", "en"], ["ai-translate"], ["ai-en"], id="explicit-ai-translate"),
        pytest.param(["zh", "en"], ["cc", "ai-asr"], ["en", "ai-zh"], id="explicit-cc-and-ai-asr"),
        pytest.param(["en"], ["ai-translate"], ["ai-en"], id="single-lang-ai-translate"),
    ],
)
@as_sync
async def test_subtitle_api_type_filtering_fetches_only_selected_tracks(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    languages: list[str] | None,
    types: list[SubtitleTypeFilter] | None,
    expected: list[str],
):
    fetched_codes: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {
                                    "lan": "en",
                                    "lan_doc": "English",
                                    "type": 0,
                                    "subtitle_url": "https://subtitles.test/en",
                                },
                                {
                                    "lan": "ai-zh",
                                    "lan_doc": "中文（自动生成）",
                                    "type": 1,
                                    "ai_type": 0,
                                    "ai_status": 2,
                                    "subtitle_url": "//subtitles.test/ai-zh",
                                },
                                {
                                    "lan": "ai-en",
                                    "lan_doc": "English",
                                    "type": 1,
                                    "ai_type": 1,
                                    "ai_status": 2,
                                    "subtitle_url": "//subtitles.test/ai-en",
                                },
                            ]
                        }
                    }
                }
            )
        code = url.removeprefix("https://subtitles.test/")
        fetched_codes.append(code)
        return Success({"body": [{"from": 0, "to": 1, "content": code}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))
    subtitles = await get_subtitles(scope, AId("1"), CId("1"), languages, types)

    assert fetched_codes == expected
    assert [sub["code"] for sub in subtitles] == expected


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    ("languages", "types"),
    [
        pytest.param([], None, id="empty-languages"),
        pytest.param(None, [], id="empty-types"),
        pytest.param([], [], id="both-empty"),
    ],
)
@as_sync
async def test_subtitle_api_short_circuits_empty_filters_without_network_call(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    languages: list[str] | None,
    types: list[SubtitleTypeFilter] | None,
):
    called_urls: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        called_urls.append(url)
        return Success({})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))
    assert await get_subtitles(scope, AId("1"), CId("1"), languages, types) == []
    assert called_urls == []


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    ("outer_payload", "expected_reason"),
    [
        pytest.param([], "None", id="list-payload"),
        pytest.param("unexpected", "None", id="str-payload"),
        pytest.param(123, "None", id="int-payload"),
        pytest.param({"message": "\ud800"}, "None", id="surrogate-message"),
        pytest.param({"message": "风控拦截"}, "风控拦截", id="valid-utf8-message"),
    ],
)
@as_sync
async def test_subtitle_api_handles_invalid_outer_payload(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    outer_payload: Any,
    expected_reason: str,
):
    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        return Success(outer_payload)

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        assert await get_subtitles(scope, AId("1"), CId("1"), None, None) == []

    if get_subtitles is get_ugc_video_subtitles:
        assert warnings == []
    else:
        assert len(warnings) == 1
        assert warnings[0][1] is ReportLevel.WARNING
        assert f"原因：{expected_reason}" in warnings[0][0]
        warnings[0][0].encode("utf-8")


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    "broken_track",
    [
        pytest.param({"lan": "zh-CN", "lan_doc": "中文", "type": 0}, id="missing-url"),
        pytest.param({"lan": "zh-CN", "lan_doc": "中文", "type": 0, "subtitle_url": None}, id="none-url"),
        pytest.param({"lan": "zh-CN", "lan_doc": "中文", "type": 0, "subtitle_url": ""}, id="empty-url"),
        pytest.param({"lan": "zh-CN", "lan_doc": "中文", "type": 0, "subtitle_url": 123}, id="non-string-url"),
        pytest.param({"lan": "zh-CN", "lan_doc": "中文", "type": 0, "subtitle_url": "not-a-url"}, id="malformed-url"),
    ],
)
@as_sync
async def test_subtitle_api_skips_invalid_url_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    broken_track: dict[str, Any],
):
    fetched: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                broken_track,
                                {
                                    "lan": "ai-zh",
                                    "lan_doc": "中文",
                                    "type": 1,
                                    "subtitle_url": "//subtitles.test/ai-zh",
                                },
                            ]
                        }
                    }
                }
            )
        fetched.append(url)
        return Success({"body": [{"from": 0, "to": 1, "content": "ok"}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        subtitles = await get_subtitles(scope, AId("1"), CId("1"), ["zh"], None)

    assert [sub["code"] for sub in subtitles] == ["ai-zh"]
    assert fetched == ["https://subtitles.test/ai-zh"]
    assert len(warnings) == 1
    assert warnings[0][1] is ReportLevel.WARNING
    assert "跳过无效的字幕URL" in warnings[0][0]


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@as_sync
async def test_subtitle_api_skips_invalid_lan_and_strips_valid_code(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
):
    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {"lan_doc": "缺少代码", "subtitle_url": "//subtitles.test/missing"},
                                {"lan": None, "lan_doc": "空代码", "subtitle_url": "//subtitles.test/none"},
                                {"lan": 123, "lan_doc": "数字代码", "subtitle_url": "//subtitles.test/int"},
                                {"lan": " AI-EN ", "lan_doc": "English", "subtitle_url": "https://subtitles.test/en"},
                            ]
                        }
                    }
                }
            )
        assert url == "https://subtitles.test/en"
        return Success({"body": [{"from": 0, "to": 1, "content": "ok"}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        subtitles = await get_subtitles(scope, AId("1"), CId("1"), ["en"], ["ai"])

    assert subtitles == [{"lang": "English", "code": "AI-EN", "lines": [{"from": 0, "to": 1, "content": "ok"}]}]
    assert len(warnings) == 3
    assert all(level is ReportLevel.WARNING and "跳过无效的字幕语言代码" in msg for msg, level in warnings)


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@as_sync
async def test_subtitle_api_handles_surrogate_metadata_safely(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
):
    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {
                                    "lan": "en\ud800",
                                    "lan_doc": "\ud800",
                                    "subtitle_url": "https://subtitles.test/bad-lan",
                                },
                                {
                                    "lan": "ja",
                                    "lan_doc": "\ud800",
                                    "subtitle_url": "https://subtitles.test/\ud800",
                                },
                                {
                                    "lan": "en",
                                    "lan_doc": "\ud800",
                                    "subtitle_url": "https://subtitles.test/en",
                                },
                            ]
                        }
                    }
                }
            )
        assert url == "https://subtitles.test/en"
        return Success({"body": [{"from": 0, "to": 1, "content": "ok"}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        subtitles = await get_subtitles(scope, AId("1"), CId("1"), None, None)

    assert subtitles == [{"lang": "en", "code": "en", "lines": [{"from": 0, "to": 1, "content": "ok"}]}]
    assert len(warnings) == 2
    assert all(level is ReportLevel.WARNING for _, level in warnings)
    assert "跳过无效的字幕语言代码" in warnings[0][0]
    assert "语言：未知" in warnings[0][0]
    assert "跳过无效的字幕URL" in warnings[1][0]
    assert "语言：ja" in warnings[1][0]
    for msg, _ in warnings:
        msg.encode("utf-8")


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@as_sync
async def test_subtitle_api_handles_null_subtitles_and_warning_display_names(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
):
    payloads: list[Any] = [
        None,
        "invalid-list",
        {"unexpected": "mapping"},
        [
            "not-a-mapping",
            {"lan": None, "lan_doc": None, "subtitle_url": "//subtitles.test/none"},
            {"lan": "zh-CN", "lan_doc": None, "subtitle_url": ""},
        ],
    ]
    call_idx = 0

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        nonlocal call_idx
        subs = payloads[call_idx]
        call_idx += 1
        return Success({"data": {"subtitle": {"subtitles": subs}}})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    null_warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: null_warnings.append((msg, level))):
        assert await get_subtitles(scope, AId("1"), CId("1"), None, None) == []
    assert null_warnings == []

    invalid_list_warnings: list[tuple[str, ReportLevel]] = []
    for _ in range(2):
        invalid_list_warnings.clear()
        with bind_download_report_sink(lambda msg, level, _badge, _color: invalid_list_warnings.append((msg, level))):
            assert await get_subtitles(scope, AId("1"), CId("1"), None, None) == []
        assert len(invalid_list_warnings) == 1
        assert invalid_list_warnings[0][1] is ReportLevel.WARNING
        assert "跳过无效的字幕列表" in invalid_list_warnings[0][0]

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        assert await get_subtitles(scope, AId("1"), CId("1"), None, None) == []

    assert len(warnings) == 3
    assert all(level is ReportLevel.WARNING for _, level in warnings)
    assert "跳过无效的字幕条目" in warnings[0][0]
    assert "语言：未知" in warnings[1][0]
    assert "语言：zh-CN" in warnings[2][0]


@pytest.mark.parametrize("get_subtitles", [get_ugc_video_subtitles, get_bangumi_subtitles, get_cheese_subtitles])
@pytest.mark.parametrize(
    ("track_outcome", "expected_warning"),
    [
        pytest.param(Failure(RuntimeError("network error")), "获取字幕失败", id="fetch-failure"),
        pytest.param(Success(None), "跳过无效的字幕响应", id="json-null"),
        pytest.param(Success({"code": -1}), "跳过无效的字幕响应", id="missing-body"),
        pytest.param(Success({"code": -1, "body": []}), "跳过无效的字幕响应", id="nonzero-code-empty-body"),
        pytest.param(Success({"body": None}), "跳过无效的字幕响应", id="null-body"),
        pytest.param(Success({"body": [{}]}), "跳过无效的字幕响应", id="corrupted-empty-line"),
        pytest.param(Success({"body": [None]}), "跳过无效的字幕响应", id="null-line"),
        pytest.param(
            Success({"body": [{"from": -1, "to": 2, "content": "bad"}]}),
            "跳过无效的字幕响应",
            id="negative-timestamp",
        ),
        pytest.param(
            Success({"body": [{"from": 3, "to": 1, "content": "bad"}]}),
            "跳过无效的字幕响应",
            id="inverted-timestamp",
        ),
        pytest.param(
            Success({"body": [{"from": float("nan"), "to": 1, "content": "bad"}]}),
            "跳过无效的字幕响应",
            id="nonfinite-timestamp",
        ),
        pytest.param(
            Success({"body": [{"from": 0, "to": 10**399, "content": "bad"}]}),
            "跳过无效的字幕响应",
            id="int-overflow-timestamp",
        ),
        pytest.param(
            Success({"body": [{"from": 0, "to": 1e306, "content": "bad"}]}),
            "跳过无效的字幕响应",
            id="scaled-float-overflow-timestamp",
        ),
        pytest.param(
            Success({"body": [{"from": 0, "to": 1, "content": "\ud800"}]}),
            "跳过无效的字幕响应",
            id="unpaired-surrogate-content",
        ),
        pytest.param(
            Success({"body": [{"from": 0, "to": 1, "content": "a\x00b"}]}),
            "跳过无效的字幕响应",
            id="nul-byte-content",
        ),
        pytest.param(json.JSONDecodeError("truncated", "{", 1), "跳过无效的字幕响应", id="json-decode-error"),
        pytest.param(
            UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"),
            "跳过无效的字幕响应",
            id="unicode-decode-error",
        ),
        pytest.param(InvalidUrlError("bad host"), "跳过无效的字幕URL", id="native-invalid-url"),
        pytest.param(UnsupportedProtocolError("bad proto"), "跳过无效的字幕URL", id="unsupported-protocol"),
    ],
)
@as_sync
async def test_subtitle_api_skips_failed_or_invalid_payload_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    get_subtitles: Callable[..., Awaitable[list[MultiLangSubtitle]]],
    track_outcome: Any,
    expected_warning: str,
):
    fetched_urls: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Any:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {
                                    "lan": "zh-CN",
                                    "lan_doc": "中文",
                                    "type": 0,
                                    "subtitle_url": "//subtitles.test/zh-cc",
                                },
                                {
                                    "lan": "ai-zh",
                                    "lan_doc": "中文",
                                    "type": 1,
                                    "subtitle_url": "//subtitles.test/zh-ai",
                                },
                            ]
                        }
                    }
                }
            )
        fetched_urls.append(url)
        if url.endswith("/zh-cc"):
            if isinstance(track_outcome, Exception):
                raise track_outcome
            return track_outcome
        return Success({"body": [{"from": 0, "to": 1, "content": "ok"}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        subtitles = await get_subtitles(scope, AId("1"), CId("1"), ["zh"], None)

    assert fetched_urls == ["https://subtitles.test/zh-cc", "https://subtitles.test/zh-ai"]
    assert subtitles == [{"lang": "中文", "code": "ai-zh", "lines": [{"from": 0, "to": 1, "content": "ok"}]}]
    assert len(warnings) == 1
    assert warnings[0][1] is ReportLevel.WARNING
    assert expected_warning in warnings[0][0]


@as_sync
async def test_subtitle_api_shared_url_failure_warns_each_track_without_refetching(monkeypatch: pytest.MonkeyPatch):
    fetched_urls: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Any:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {"lan": "zh-CN", "lan_doc": "中文", "subtitle_url": "//subtitles.test/shared-fail"},
                                {
                                    "lan": "zh-Hans",
                                    "lan_doc": "简体",
                                    "subtitle_url": "https://subtitles.test/shared-fail",
                                },
                            ]
                        }
                    }
                }
            )
        fetched_urls.append(url)
        return Failure(RuntimeError("network error"))

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))

    warnings: list[tuple[str, ReportLevel]] = []
    with bind_download_report_sink(lambda msg, level, _badge, _color: warnings.append((msg, level))):
        subtitles = await get_ugc_video_subtitles(scope, AId("1"), CId("1"), None, None)

    assert fetched_urls == ["https://subtitles.test/shared-fail"]
    assert subtitles == []
    assert len(warnings) == 2
    assert all(level is ReportLevel.WARNING and "获取字幕失败" in msg for msg, level in warnings)
    assert "语言：中文" in warnings[0][0]
    assert "语言：简体" in warnings[1][0]


@as_sync
async def test_subtitle_api_accepts_valid_empty_body(monkeypatch: pytest.MonkeyPatch):
    fetched_urls: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {"lan": "zh-CN", "lan_doc": "中文", "type": 0, "subtitle_url": "//subtitles.test/cc"},
                                {"lan": "ai-zh", "lan_doc": "中文", "type": 1, "subtitle_url": "//subtitles.test/ai"},
                            ]
                        }
                    }
                }
            )
        fetched_urls.append(url)
        return Success({"body": []})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))
    subtitles = await get_ugc_video_subtitles(scope, AId("1"), CId("1"), ["zh"], ["cc"])

    assert fetched_urls == ["https://subtitles.test/cc"]
    assert subtitles == [{"lang": "中文", "code": "zh-CN", "lines": []}]


@as_sync
async def test_subtitle_api_caches_duplicate_subtitle_url_with_isolated_copies(monkeypatch: pytest.MonkeyPatch):
    fetched_urls: list[str] = []

    async def fetch_json(scope: ExecutionScope, url: str) -> Success[Any]:
        if url.startswith("https://api.bilibili.com/"):
            return Success(
                {
                    "data": {
                        "subtitle": {
                            "subtitles": [
                                {"lan": "zh-CN", "lan_doc": "中文", "subtitle_url": "//subtitles.test/shared"},
                                {"lan": "zh-Hans", "lan_doc": "简体", "subtitle_url": "https://subtitles.test/shared"},
                            ]
                        }
                    }
                }
            )
        fetched_urls.append(url)
        return Success({"body": [{"from": 0, "to": 1, "content": "shared"}]})

    monkeypatch.setattr(Fetcher, "fetch_json", fetch_json)
    scope = ExecutionScope(cast("Any", object()))
    subtitles = await get_ugc_video_subtitles(scope, AId("1"), CId("1"), None, None)

    assert fetched_urls == ["https://subtitles.test/shared"]
    assert [sub["code"] for sub in subtitles] == ["zh-CN", "zh-Hans"]
    assert subtitles[0]["lines"] is not subtitles[1]["lines"]
    assert subtitles[0]["lines"][0] is not subtitles[1]["lines"][0]


@pytest.mark.parametrize(
    ("subtitles", "expected"),
    [
        pytest.param(
            [
                {"lang": "中文（中国）", "code": "zh-CN", "lines": []},
                {"lang": "English", "code": "en", "lines": []},
            ],
            ("中文（中国）", "English"),
            id="non-colliding-unchanged",
        ),
        pytest.param(
            [
                {"lang": "English  (US).", "code": "en-US", "lines": []},
            ],
            ("English  (US).",),
            id="non-colliding-preserves-spaces-and-trailing-dot",
        ),
        pytest.param(
            [
                {"lang": "English", "code": "en", "lines": []},
                {"lang": "English", "code": "ai-en", "lines": []},
            ],
            ("English.en", "English.ai-en"),
            id="colliding-lan-doc-english",
        ),
        pytest.param(
            [
                {"lang": "中文", "code": "zh-CN", "lines": []},
                {"lang": "中文", "code": "ai-zh", "lines": []},
            ],
            ("中文.zh-CN", "中文.ai-zh"),
            id="colliding-lan-doc-chinese",
        ),
        pytest.param(
            [
                {"lang": "English", "code": "en", "lines": []},
                {"lang": "english", "code": "ai-en", "lines": []},
            ],
            ("English.en", "english.ai-en"),
            id="case-insensitive-collision",
        ),
        pytest.param(
            [
                {"lang": "Français", "code": "fr", "lines": []},
                {"lang": "Franc\u0327ais", "code": "ai-fr", "lines": []},
            ],
            ("Français.fr", "Franc\u0327ais.ai-fr"),
            id="unicode-nfc-nfd-collision-with-codes",
        ),
        pytest.param(
            [
                {"lang": "Français", "lines": []},
                {"lang": "Franc\u0327ais", "lines": []},
            ],
            ("Français", "Franc\u0327ais (1)"),
            id="unicode-nfc-nfd-collision-without-codes",
        ),
        pytest.param(
            [
                {"lang": "\u0390", "code": "el", "lines": []},
                {"lang": "\u03aa\u0301", "code": "ai-el", "lines": []},
            ],
            ("\u0390.el", "\u03aa\u0301.ai-el"),
            id="unicode-canonical-caseless-equivalence-with-codes",
        ),
        pytest.param(
            [
                {"lang": "\u0390", "lines": []},
                {"lang": "\u03aa\u0301", "lines": []},
            ],
            ("\u0390", "\u03aa\u0301 (1)"),
            id="unicode-canonical-caseless-equivalence-without-codes",
        ),
        pytest.param(
            [
                {"lang": "English", "code": "en", "lines": []},
                {"lang": "English", "code": "en", "lines": []},
            ],
            ("English.en", "English.en (1)"),
            id="duplicate-code-numeric-fallback",
        ),
        pytest.param(
            [
                {"lang": "English", "lines": []},
                {"lang": "English", "lines": []},
                {"lang": "English", "lines": []},
            ],
            ("English", "English (1)", "English (2)"),
            id="missing-code-numeric-fallback",
        ),
        pytest.param(
            [
                {"lang": "English.en", "code": "custom", "lines": []},
                {"lang": "English", "code": "en", "lines": []},
                {"lang": "English", "code": "ai-en", "lines": []},
            ],
            ("English.en", "English.en (1)", "English.ai-en"),
            id="cross-collision-literal-first",
        ),
        pytest.param(
            [
                {"lang": "English", "code": "en", "lines": []},
                {"lang": "English", "code": "ai-en", "lines": []},
                {"lang": "English.en", "code": "custom", "lines": []},
            ],
            ("English.en", "English.ai-en", "English.en (1)"),
            id="cross-collision-disambiguated-first",
        ),
        pytest.param(
            [
                {"lang": "English", "lines": []},
                {"lang": "English (1)", "lines": []},
                {"lang": "English", "lines": []},
            ],
            ("English", "English (1)", "English (2)"),
            id="numeric-fallback-skips-existing-label",
        ),
        pytest.param(
            [
                {"lang": "zh/CN: 简体\x00\x85\x9b", "code": "zh/CN", "lines": []},
                {"lang": "\u2003 . \u2003", "code": " ai-zh ", "lines": []},
                {"lang": "\u2003", "code": "  .. ", "lines": []},
            ],
            ("zh_CN_ 简体", "ai-zh", "subtitle"),
            id="unsafe-chars-c1-controls-and-unicode-whitespace-fallback",
        ),
        pytest.param(
            [
                {"lang": "\ud800", "code": "en", "lines": []},
                {"lang": "English\ud800", "code": "\ud800", "lines": []},
            ],
            ("en", "subtitle"),
            id="unpaired-surrogate-labels-fall-back-safely",
        ),
    ],
)
def test_resolve_subtitle_labels(subtitles: list[MultiLangSubtitle], expected: tuple[str, ...]):
    assert resolve_subtitle_labels(subtitles) == expected
