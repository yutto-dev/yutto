from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from yutto.extractor.common import build_cheese_info
from yutto.path_templates import create_unique_path_resolver
from yutto.types import BvId, CId, EpisodeId, ExtractorOptions
from yutto.utils.filter import PublicationTimeFilter

if TYPE_CHECKING:
    from yutto.api.cheese import CheeseListItem


@pytest.mark.processor
def test_unique_path():
    unique_path = create_unique_path_resolver()
    assert unique_path("a") == "a"
    assert unique_path("a") == "a (1)"
    assert unique_path("a") == "a (2)"

    # 首次调用原样返回，重名后的结果使用平台原生分隔符，按 Path 比较
    assert unique_path("/xxx/yyy/zzz.ext") == "/xxx/yyy/zzz.ext"
    assert Path(unique_path("/xxx/yyy/zzz.ext")) == Path("/xxx/yyy/zzz (1).ext")
    assert Path(unique_path("/xxx/yyy/zzz.ext")) == Path("/xxx/yyy/zzz (2).ext")


@pytest.mark.processor
def test_build_cheese_info_resolves_download_date():
    options: ExtractorOptions = {
        "episodes": "1",
        "with_extra_episodes": False,
        "skip_preview": False,
        "require_video": True,
        "require_audio": True,
        "require_danmaku": False,
        "require_subtitle": False,
        "subtitle_languages": None,
        "require_metadata": False,
        "require_cover": False,
        "require_chapter_info": False,
        "danmaku_format": "ass",
        "subpath_template": "{download_date}_{name}",
        "ai_translation_language": None,
        "publication_time_filter": PublicationTimeFilter.from_strings(),
    }
    dateadded = 1700000000
    cheese_info: CheeseListItem = {
        "id": 1,
        "name": "第1课",
        "cid": CId("10001"),
        "episode_id": EpisodeId("20001"),
        "avid": BvId("BV1Nw411C7qS"),
        "metadata": {
            "title": "课程标题",
            "show_title": "课程标题",
            "plot": "",
            "thumb": "https://i0.hdslb.com/cover.png",
            "premiered": dateadded,
            "dateadded": dateadded,
            "actor": [],
            "genre": [],
            "tag": [],
            "source": "",
            "original_filename": "",
            "website": "",
            "chapter_info_data": [],
        },
    }

    info = build_cheese_info(cheese_info, options, {"title": "课程标题"})

    date_str = time.strftime("%Y-%m-%d", time.localtime(dateadded))
    assert info["path"].name == f"{date_str}_第1课"
