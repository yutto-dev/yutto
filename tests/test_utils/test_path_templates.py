from __future__ import annotations

import time

from yutto.path_templates import UNKNOWN, PathTemplateVariableDict, resolve_path_template


def _variables(pubdate: int | str, download_date: int | str) -> PathTemplateVariableDict:
    return {
        "title": "合集标题",
        "id": "1",
        "aid": "100",
        "bvid": "BV1xx",
        "name": "第1话",
        "username": "作者",
        "series_title": UNKNOWN,
        "pubdate": pubdate,
        "download_date": download_date,
        "owner_uid": "123",
        "owner_uname": "作者",
    }


def test_resolve_path_template_formats_time_variables():
    stamp = 1700000000
    date_str = time.strftime("%Y-%m-%d", time.localtime(stamp))
    year_str = time.strftime("%Y", time.localtime(stamp))
    result = resolve_path_template("{pubdate@%Y}/{download_date}_{name}", "{name}", _variables(stamp, stamp))
    assert result == f"{year_str}/{date_str}_第1话"


def test_resolve_path_template_keeps_unknown_time_variable():
    result = resolve_path_template("{pubdate}_{name}", "{name}", _variables(UNKNOWN, 1700000000))
    assert result == f"{UNKNOWN}_第1话"


def test_resolve_path_template_supports_time_format_spec_and_auto_template():
    stamp = 1700000000
    date_str = time.strftime("%Y-%m-%d", time.localtime(stamp))
    assert resolve_path_template("{download_date:>12}_{name}", "{name}", _variables(UNKNOWN, stamp)) == (
        f"{stamp:>12}_第1话"
    )
    assert resolve_path_template("{auto}", "{download_date}_{name}", _variables(UNKNOWN, stamp)) == (
        f"{date_str}_第1话"
    )
