from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeAlias, TypedDict, TypeGuard, TypeVar
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from yutto.types import MultiLangSubtitle

SubtitleLineData = TypedDict(
    "SubtitleLineData",
    {
        "content": str,
        "from": float,  # This attribute is a keyword in Python, so it can not convert to class syntax
        "to": float,
    },
)

SubtitleData = list[SubtitleLineData]
SubtitleTypeFilter: TypeAlias = Literal["cc", "ai", "ai-asr", "ai-translate"]
SubtitleTrackType: TypeAlias = Literal["cc", "ai-asr", "ai-translate"]
SUBTITLE_TYPE_FILTERS: tuple[SubtitleTypeFilter, ...] = ("cc", "ai", "ai-asr", "ai-translate")

_SubtitleInfoT = TypeVar("_SubtitleInfoT", bound=Mapping[str, Any])

_REGEX_INVALID_LABEL_CHARS = re.compile(r'[\\/:*?"<>|]')
_REGEX_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _extract_subtitle_lan(sub_info: Mapping[str, Any]) -> str:
    lan = sub_info.get("lan")
    return lan.strip() if isinstance(lan, str) else ""


def _as_enum_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def is_utf8_encodable_str(value: object) -> TypeGuard[str]:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def matches_subtitle_language(code: str, languages: Sequence[str] | None) -> bool:
    """Match language codes and their variants; None selects all, [] selects none."""
    if languages is None:
        return True
    normalized_code = code.strip().lower()
    if not normalized_code:
        return False
    for language in languages:
        normalized_lang = language.strip().lower()
        if not normalized_lang:
            continue
        for candidate in (normalized_code, normalized_code.removeprefix("ai-")):
            if candidate == normalized_lang or candidate.startswith(normalized_lang + "-"):
                return True
    return False


def classify_subtitle_type(sub_info: Mapping[str, Any]) -> SubtitleTrackType:
    """Classify a Bilibili subtitle entry into cc, ai-asr, or ai-translate."""
    lan = _extract_subtitle_lan(sub_info).lower()
    sub_type = _as_enum_int(sub_info.get("type"))
    ai_type = _as_enum_int(sub_info.get("ai_type"))
    ai_status = _as_enum_int(sub_info.get("ai_status"))
    is_ai = lan.startswith("ai-") or sub_type == 1 or ai_type == 1 or ai_status in {1, 2}
    if not is_ai:
        return "cc"
    if ai_type == 1:
        return "ai-translate"
    return "ai-asr"


def matches_subtitle_type(sub_info: Mapping[str, Any], types: Sequence[SubtitleTypeFilter] | None) -> bool:
    """Match a subtitle track against requested type filters; None selects all, [] selects none."""
    if types is None:
        return True
    if not types:
        return False
    normalized = {subtitle_type.strip().lower() for subtitle_type in types}
    track_type = classify_subtitle_type(sub_info)
    if track_type == "cc":
        return "cc" in normalized
    return "ai" in normalized or track_type in normalized


def normalize_subtitle_url(sub_info: Mapping[str, Any]) -> str | None:
    """Validate and normalize a Bilibili subtitle URL to an absolute http(s) URL."""
    raw_url = sub_info.get("subtitle_url")
    if not is_utf8_encodable_str(raw_url):
        return None
    url = raw_url.strip()
    if not url or any(ch.isspace() for ch in url):
        return None
    if url.startswith("//"):
        url = f"https:{url}"
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    return parsed.geturl()


def select_subtitles(
    subtitles: Sequence[_SubtitleInfoT],
    languages: Sequence[str] | None,
    types: Sequence[SubtitleTypeFilter] | None,
) -> list[_SubtitleInfoT]:
    """Select subtitle entries matching the requested languages and types."""
    if (languages is not None and len(languages) == 0) or (types is not None and len(types) == 0):
        return []
    return [
        sub
        for sub in subtitles
        if matches_subtitle_language(_extract_subtitle_lan(sub), languages) and matches_subtitle_type(sub, types)
    ]


def _subtitle_label_key(value: str) -> str:
    # Full Unicode canonical caseless equivalence so APFS/NTFS normalization-insensitive paths cannot collide.
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", value).casefold())


def _is_whitespace_or_dots_only(value: str) -> bool:
    return all(ch.isspace() or ch == "." for ch in value)


def _sanitize_subtitle_label_part(value: object) -> str:
    if not is_utf8_encodable_str(value):
        return ""
    sanitized = _REGEX_CONTROL_CHARS.sub("", value)
    sanitized = _REGEX_INVALID_LABEL_CHARS.sub("_", sanitized)
    if _is_whitespace_or_dots_only(sanitized):
        return ""
    return sanitized


def resolve_subtitle_labels(subtitles: Sequence[MultiLangSubtitle]) -> tuple[str, ...]:
    """Resolve safe, case- and Unicode-normalization-insensitively unique subtitle labels."""
    prepared: list[tuple[str, str]] = []
    for subtitle in subtitles:
        raw_code = subtitle.get("code")
        code = _sanitize_subtitle_label_part(raw_code.strip() if isinstance(raw_code, str) else "")
        lang = _sanitize_subtitle_label_part(subtitle["lang"]) or code or "subtitle"
        prepared.append((lang, code))

    base_counts = Counter(_subtitle_label_key(lang) for lang, _ in prepared)
    seen: set[str] = set()
    labels: list[str] = []
    for lang, code in prepared:
        candidate = lang
        lang_key = _subtitle_label_key(lang)
        if base_counts[lang_key] > 1 and code and _subtitle_label_key(code) != lang_key:
            candidate = f"{lang}.{code}"

        unique_candidate = candidate
        suffix = 1
        while _subtitle_label_key(unique_candidate) in seen:
            unique_candidate = f"{candidate} ({suffix})"
            suffix += 1
        seen.add(_subtitle_label_key(unique_candidate))
        labels.append(unique_candidate)
    return tuple(labels)


class Subtitle:
    """播放列表类"""

    def __init__(self):
        self._text = ""
        self._count = 0

    def write_line(self, string: str):
        self._text += string + "\n"

    @staticmethod
    def time_format(seconds: float):
        total_ms = round(seconds * 1000)
        total_seconds, ms = divmod(total_ms, 1000)
        minutes, sec = divmod(total_seconds, 60)
        hour, min = divmod(minutes, 60)
        return f"{hour:02}:{min:02}:{sec:02},{ms:03}"

    def write_subtitle(self, subtitle_line_data: SubtitleLineData) -> None:
        self._count += 1
        self.write_line(str(self._count))
        self.write_line(
            "{} --> {}".format(self.time_format(subtitle_line_data["from"]), self.time_format(subtitle_line_data["to"]))
        )
        self.write_line(subtitle_line_data["content"] + "\n")

    def __str__(self) -> str:
        return self._text


def write_subtitle(subtitle_data: SubtitleData, video_path: Path, lang: str) -> Path:
    video_path = Path(video_path)
    video_name = video_path.stem
    sub = Subtitle()
    subtitle_path = video_path.with_name(f"{video_name}.{lang}.srt")
    for subline in subtitle_data:
        sub.write_subtitle(subline)
    with subtitle_path.open("w", encoding="utf-8") as f:
        f.write(str(sub))
    return subtitle_path
