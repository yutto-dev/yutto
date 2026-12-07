from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, TypedDict

from dict2xml import dict2xml

from yutto.utils.time import get_time_str_by_stamp

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

_FFMETADATA_SPECIAL_CHARS = re.compile(r"([\\=;#\n])")


class Actor(TypedDict):
    name: str
    role: str
    thumb: str
    profile: str
    order: int


class ChapterInfoData(TypedDict):
    start: int
    end: int
    content: str


class MetaData(TypedDict):
    title: str
    show_title: str
    plot: str
    thumb: str
    premiered: int
    dateadded: int
    actor: list[Actor]
    genre: list[str]
    tag: list[str]
    source: str
    original_filename: str
    website: str
    chapter_info_data: list[ChapterInfoData]


def metadata_value_format(metadata: MetaData, metadata_format: dict[str, str]) -> dict[str, Any]:
    formatted_metadata: dict[str, Any] = {}
    for key, value in metadata.items():
        if key in metadata_format:
            assert isinstance(value, int)
            value = get_time_str_by_stamp(value, metadata_format[key])
        formatted_metadata[key] = value
    return formatted_metadata


def write_metadata(metadata: MetaData, video_path: Path, metadata_format: dict[str, str]) -> Path:
    metadata_path = video_path.with_suffix(".nfo")
    custom_root = "episodedetails"  # TODO: 不同视频类型使用不同的 root name
    # 增加字段格式化内容，后续如果需要调整可以继续调整
    user_formatted_metadata = metadata_value_format(metadata, metadata_format) if metadata_format else metadata
    xml_content = dict2xml(user_formatted_metadata, wrap=custom_root, indent="  ")
    with metadata_path.open("w", encoding="utf-8") as f:
        f.write(xml_content)
    return metadata_path


def attach_chapter_info(metadata: MetaData, chapter_info_data: list[ChapterInfoData]):
    metadata["chapter_info_data"] = chapter_info_data


def escape_ffmetadata_value(value: str) -> str:
    """Escape characters that have special meaning in FFmpeg's FFMETADATA1 format."""
    normalized = value.replace("\0", "").replace("\r\n", "\n").replace("\r", "\n")
    return _FFMETADATA_SPECIAL_CHARS.sub(r"\\\1", normalized)


def build_embedded_metadata_tags(metadata: MetaData) -> dict[str, str]:
    """Map yutto MetaData fields to FFmpeg container tags following yt-dlp conventions."""
    tags: dict[str, str] = {}
    if title := metadata["title"].strip():
        tags["title"] = title
    if actors := [actor["name"].strip() for actor in metadata["actor"] if actor["name"].strip()]:
        tags["artist"] = ", ".join(actors)
    if metadata["premiered"] > 0:
        tags["date"] = get_time_str_by_stamp(metadata["premiered"], "%Y%m%d")
    if plot := metadata["plot"].strip():
        tags["description"] = plot
        tags["synopsis"] = plot
    if website := metadata["website"].strip():
        tags["purl"] = website
        tags["comment"] = website
    genres = [item.strip() for item in metadata["tag"] if item.strip()] or [
        item.strip() for item in metadata["genre"] if item.strip()
    ]
    if genres:
        tags["genre"] = ", ".join(genres)
    show_title = metadata["show_title"].strip()
    if show_title and show_title != tags.get("title"):
        tags["show"] = show_title
        tags["album"] = show_title
    return tags


def format_ffmetadata(
    *,
    tags: Mapping[str, str] | None = None,
    chapter_info_data: Sequence[ChapterInfoData] = (),
) -> str:
    lines = [";FFMETADATA1\n"]
    if tags:
        for key, value in tags.items():
            lines.append(f"{escape_ffmetadata_value(key)}={escape_ffmetadata_value(value)}\n")
    for chapter in chapter_info_data:
        lines.append("[CHAPTER]\n")
        lines.append("TIMEBASE=1/1\n")
        lines.append(f"START={chapter['start']}\n")
        lines.append(f"END={chapter['end']}\n")
        lines.append(f"title={escape_ffmetadata_value(chapter['content'])}\n")
    return "".join(lines)


def write_ffmetadata(
    metadata_path: Path,
    *,
    tags: Mapping[str, str] | None = None,
    chapter_info_data: Sequence[ChapterInfoData] = (),
) -> None:
    with metadata_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(format_ffmetadata(tags=tags, chapter_info_data=chapter_info_data))


# https://wklchris.github.io/blog/FFmpeg/FFmpeg.html#id26
def write_chapter_info(title: str, chapter_info_data: list[ChapterInfoData], chapter_path: Path):
    write_ffmetadata(chapter_path, tags={"title": title}, chapter_info_data=chapter_info_data)


def write_embedded_metadata(
    metadata: MetaData,
    fallback_title: str,
    chapter_info_data: Sequence[ChapterInfoData],
    metadata_path: Path,
) -> None:
    tags = build_embedded_metadata_tags(metadata)
    if "title" not in tags and chapter_info_data and fallback_title:
        tags["title"] = fallback_title
    write_ffmetadata(metadata_path, tags=tags, chapter_info_data=chapter_info_data)
