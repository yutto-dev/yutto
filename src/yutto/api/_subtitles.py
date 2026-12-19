from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeGuard

from returns.result import Failure

from yutto._native import InvalidUrlError, UnsupportedProtocolError
from yutto.core.operation import ReportLevel, emit_download_report
from yutto.types import MultiLangSubtitle, format_ids
from yutto.utils.fetcher import Fetcher
from yutto.utils.subtitle import (
    is_utf8_encodable_str,
    normalize_subtitle_url,
    select_subtitles,
)

if TYPE_CHECKING:
    from yutto.core.execution import ExecutionScope
    from yutto.types import AvId, CId
    from yutto.utils.subtitle import SubtitleData, SubtitleTypeFilter


@dataclass(frozen=True, slots=True)
class _CachedFetchResult:
    body: SubtitleData | None
    warning: str | None = None


def is_empty_subtitle_filter(
    languages: Sequence[str] | None,
    types: Sequence[SubtitleTypeFilter] | None,
) -> bool:
    return (languages is not None and len(languages) == 0) or (types is not None and len(types) == 0)


def subtitle_api_error_reason(payload: Any) -> str | None:
    if not isinstance(payload, Mapping):
        return None
    message = payload.get("message")
    return message if is_utf8_encodable_str(message) else None


def _subtitle_display_name(sub_info: Mapping[str, Any]) -> str:
    raw_lang = sub_info.get("lan_doc")
    if is_utf8_encodable_str(raw_lang) and raw_lang.strip():
        return raw_lang
    raw_lan = sub_info.get("lan")
    if is_utf8_encodable_str(raw_lan) and raw_lan.strip():
        return raw_lan.strip()
    return "未知"


def _is_valid_timestamp(value: object) -> TypeGuard[int | float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        scaled = float(value) * 1000
    except OverflowError:
        return False
    return math.isfinite(scaled)


def _parse_subtitle_body(payload: object) -> SubtitleData | None:
    if not isinstance(payload, Mapping):
        return None
    if "code" in payload:
        code = payload["code"]
        if isinstance(code, bool) or not isinstance(code, int) or code != 0:
            return None
    raw_body = payload.get("body")
    if not isinstance(raw_body, list):
        return None

    lines: SubtitleData = []
    for item in raw_body:
        if not isinstance(item, Mapping):
            return None
        start = item.get("from")
        end = item.get("to")
        content = item.get("content")
        if (
            not _is_valid_timestamp(start)
            or not _is_valid_timestamp(end)
            or start < 0
            or end < start
            or not is_utf8_encodable_str(content)
            or "\x00" in content
        ):
            return None
        lines.append({"from": start, "to": end, "content": content})
    return lines


async def fetch_selected_subtitles(
    scope: ExecutionScope,
    avid: AvId,
    cid: CId,
    raw_subtitles: Any,
    languages: Sequence[str] | None,
    types: Sequence[SubtitleTypeFilter] | None,
) -> list[MultiLangSubtitle]:
    if raw_subtitles is None:
        return []
    if isinstance(raw_subtitles, (str, bytes)) or not isinstance(raw_subtitles, Sequence):
        emit_download_report(
            f"跳过无效的字幕列表（{format_ids(avid, cid)}）",
            ReportLevel.WARNING,
        )
        return []

    valid_entries: list[Mapping[str, Any]] = []
    for sub_info in raw_subtitles:
        if not isinstance(sub_info, Mapping):
            emit_download_report(
                f"跳过无效的字幕条目（{format_ids(avid, cid)}）",
                ReportLevel.WARNING,
            )
            continue
        lan = sub_info.get("lan")
        if not is_utf8_encodable_str(lan) or not lan.strip():
            emit_download_report(
                f"跳过无效的字幕语言代码（{format_ids(avid, cid)}），语言：{_subtitle_display_name(sub_info)}",
                ReportLevel.WARNING,
            )
            continue
        valid_entries.append(sub_info)

    url_cache: dict[str, _CachedFetchResult] = {}

    async def fetch_track(sub_info: Mapping[str, Any]) -> MultiLangSubtitle | None:
        subtitle_url = normalize_subtitle_url(sub_info)
        if subtitle_url is None:
            emit_download_report(
                f"跳过无效的字幕URL（{format_ids(avid, cid)}），语言：{_subtitle_display_name(sub_info)}",
                ReportLevel.WARNING,
            )
            return None

        cached = url_cache.get(subtitle_url)
        if cached is None:
            try:
                fetch_result = await Fetcher.fetch_json(scope, subtitle_url)
            except (InvalidUrlError, UnsupportedProtocolError):
                cached = _CachedFetchResult(body=None, warning="跳过无效的字幕URL")
            except (json.JSONDecodeError, UnicodeDecodeError):
                cached = _CachedFetchResult(body=None, warning="跳过无效的字幕响应")
            else:
                if isinstance(fetch_result, Failure):
                    cached = _CachedFetchResult(body=None, warning="获取字幕失败")
                else:
                    parsed_body = _parse_subtitle_body(fetch_result.unwrap())
                    if parsed_body is None:
                        cached = _CachedFetchResult(body=None, warning="跳过无效的字幕响应")
                    else:
                        cached = _CachedFetchResult(body=parsed_body)
            url_cache[subtitle_url] = cached

        if cached.body is None:
            if cached.warning is not None:
                emit_download_report(
                    f"{cached.warning}（{format_ids(avid, cid)}），语言：{_subtitle_display_name(sub_info)}",
                    ReportLevel.WARNING,
                )
            return None

        code = sub_info["lan"].strip()
        raw_lang = sub_info.get("lan_doc")
        lang = raw_lang if is_utf8_encodable_str(raw_lang) and raw_lang.strip() else code
        lines: SubtitleData = [
            {"from": line["from"], "to": line["to"], "content": line["content"]} for line in cached.body
        ]
        return MultiLangSubtitle(lang=lang, code=code, lines=lines)

    results: list[MultiLangSubtitle] = []
    for sub_info in select_subtitles(valid_entries, languages, types):
        fetched = await fetch_track(sub_info)
        if fetched is not None:
            results.append(fetched)
    return results
