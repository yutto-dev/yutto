from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Any, Literal

from yutto.__version__ import VERSION as yutto_version
from yutto.cli.settings import YuttoSettings, load_settings_file, search_for_settings_file
from yutto.input_parser import alias_parser, path_from_cli
from yutto.media.quality import (
    audio_quality_priority_default,
    video_quality_priority_default,
)
from yutto.utils.console.logger import Logger
from yutto.utils.functional.functional import map_optional
from yutto.utils.subtitle import SUBTITLE_TYPE_FILTERS

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path
    from typing import TypeAlias

    from yutto.utils.subtitle import SubtitleTypeFilter


DownloadResourceType: TypeAlias = Literal["video", "audio", "subtitle", "metadata", "danmaku", "cover", "chapter_info"]
DOWNLOAD_RESOURCE_TYPES: list[DownloadResourceType] = [
    "video",
    "audio",
    "subtitle",
    "metadata",
    "danmaku",
    "cover",
    "chapter_info",
]
SUBCOMMANDS: list[str] = ["download", "auth", "serve"]


class _DeprecatedExtraEpisodesAction(argparse.Action):
    def __init__(self, option_strings: Sequence[str], dest: str, **kwargs: Any):
        super().__init__(option_strings, dest, nargs=0, **kwargs)

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        Logger.deprecated_warning(f"参数 {option_string} 已弃用，推荐改用 --with-extra-episodes")
        setattr(namespace, self.dest, True)


def handle_default_subcommand(argv: list[str]) -> list[str]:
    if len(argv) == 0:
        return ["download", *argv]
    if argv[0] not in SUBCOMMANDS and argv[0] not in ["-v", "--version"]:
        argv.insert(0, "download")

    return argv


def get_download_subparser(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction) and "download" in action.choices:
            return action.choices["download"]
    else:
        raise ValueError("download subparser not found")


def parse_config_path() -> Path | None:
    pre_parser = argparse.ArgumentParser(description="yutto pre parser", add_help=False)
    pre_parser.add_argument(
        "--config", type=path_from_cli, default=search_for_settings_file(), help="配置文件路径（UTF-8 格式）"
    )
    args, _ = pre_parser.parse_known_args()
    return args.config


def cli() -> argparse.ArgumentParser:
    settings_file = parse_config_path()
    if settings_file is None:
        settings = YuttoSettings()
    else:
        Logger.info(f"发现配置文件 {settings_file}，加载中……")
        settings = load_settings_file(settings_file)
    parser = argparse.ArgumentParser(description="yutto 一个可爱且任性的 B 站视频下载器", prog="yutto")
    parser.add_argument("-v", "--version", action="version", version=f"%(prog)s {yutto_version}")

    # 创建子命令解析器
    subparsers = parser.add_subparsers(dest="command", help="支持的子命令")

    # 添加默认下载子命令（保持向后兼容）
    download_parser = subparsers.add_parser("download", help="下载视频")
    add_download_arguments(download_parser, settings)

    # 添加认证子命令组
    auth_parser = subparsers.add_parser("auth", help="认证相关命令")
    add_auth_subcommands(auth_parser, settings)

    # 添加本地 server 子命令；下载参数仍由 JSON-RPC 请求逐任务提供。
    serve_parser = subparsers.add_parser("serve", help="启动本地 JSON-RPC server")
    add_serve_arguments(serve_parser, settings)

    return parser


def add_serve_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings) -> None:
    parser.set_defaults(server_settings=settings)
    parser.add_argument("--config", help="配置文件路径")
    parser.add_argument(
        "--ffmpeg-path",
        default="ffmpeg",
        help="FFmpeg 可执行文件路径，默认从 PATH 解析（`ffmpeg`）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（仅允许本机回环地址）")
    parser.add_argument("--port", type=int, default=11223, help="监听端口，默认为 11223")
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="允许访问的浏览器 Origin；可重复指定，默认拒绝所有浏览器 Origin",
    )
    parser.add_argument(
        "--token-file",
        type=path_from_cli,
        help="server token 文件；也可通过 YUTTO_SERVER_TOKEN 环境变量提供",
    )
    parser.add_argument(
        "--download-root",
        type=path_from_cli,
        default=path_from_cli(settings.basic.dir),
        help="RPC 下载目录的根目录，默认为配置中的下载目录",
    )
    parser.add_argument(
        "--tmp-root",
        type=path_from_cli,
        default=map_optional(path_from_cli, settings.basic.tmp_dir),
        help="RPC 临时目录的根目录，默认与下载目录相同",
    )
    parser.add_argument(
        "--auth-file",
        type=path_from_cli,
        default=map_optional(path_from_cli, settings.auth.auth_file),
        help="server 可读取的认证信息文件",
    )
    parser.add_argument(
        "--max-fetch-workers",
        type=int,
        default=max(16, settings.basic.fetch_workers),
        help="单任务允许的最大解析并发数",
    )
    parser.add_argument(
        "--max-download-workers",
        type=int,
        default=max(16, settings.basic.num_workers),
        help="单任务允许的最大下载并发数",
    )
    parser.add_argument(
        "--task-limit",
        type=int,
        default=256,
        help="保留的任务及排队任务总数上限",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=settings.basic.jobs,
        help="同时执行的下载任务数，默认为 1",
    )


_SUBTITLE_TYPE_FILTER_BY_NAME: dict[str, SubtitleTypeFilter] = {
    subtitle_type: subtitle_type for subtitle_type in SUBTITLE_TYPE_FILTERS
}


def parse_subtitle_languages(value: str) -> list[str] | None:
    if value.strip().lower() == "all":
        return None
    languages = [language.strip() for language in value.split(",")]
    if not all(languages):
        raise argparse.ArgumentTypeError("字幕语言代码不能为空，使用 `,` 分隔，或使用 all 下载全部字幕")
    return languages


def parse_subtitle_types(value: str) -> tuple[SubtitleTypeFilter, ...] | None:
    raw_tokens = [token.strip().lower() for token in value.split(",")]
    if not all(raw_tokens):
        raise argparse.ArgumentTypeError(
            "字幕类型不能为空，可选值为 cc、ai、ai-asr、ai-translate（使用 `,` 分隔），或单独使用 all"
        )
    if raw_tokens == ["all"]:
        return None
    if "all" in raw_tokens:
        raise argparse.ArgumentTypeError("all 不能与其他字幕类型同时使用")
    parsed: list[SubtitleTypeFilter] = []
    for token in raw_tokens:
        subtitle_type = _SUBTITLE_TYPE_FILTER_BY_NAME.get(token)
        if subtitle_type is None:
            raise argparse.ArgumentTypeError(
                f"不支持的字幕类型：{token}，可选值为 cc、ai、ai-asr、ai-translate（使用 `,` 分隔），或单独使用 all"
            )
        if subtitle_type not in parsed:
            parsed.append(subtitle_type)
    return tuple(parsed)


def add_download_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument("url", help="视频主页 url 或 url 列表（需使用 file scheme）")
    group_basic = parser.add_argument_group("basic", "基础参数")
    group_basic.add_argument(
        "-n", "--num-workers", type=int, default=settings.basic.num_workers, help="同时用于下载的最大 Worker 数"
    )
    group_basic.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=settings.basic.jobs,
        help="同时下载的视频数量，默认为 1",
    )
    group_basic.add_argument(
        "--fetch-workers",
        type=int,
        default=settings.basic.fetch_workers,
        help="批量解析时同时请求的最大 Worker 数",
    )
    group_basic.add_argument(
        "-q",
        "--video-quality",
        default=settings.basic.video_quality,
        choices=video_quality_priority_default,
        type=int,
        help="视频清晰度等级（127:8K, 126:Dolby Vision, 125:4K·HDR10, 120:4K, 116:1080P60, 112:1080P+, 100:智能修复, 80:1080P, 74:720P60, 64:720P, 32:480P, 16:360P）",
    )
    group_basic.add_argument(
        "-aq",
        "--audio-quality",
        default=settings.basic.audio_quality,
        choices=audio_quality_priority_default,
        type=int,
        help="音频码率等级（30251:Hi-Res, 30255:Dolby Audio, 30250:Dolby Atmos, 30280:320kbps, 30232:128kbps, 30216:64kbps）",
    )
    group_basic.add_argument(
        "--vcodec",
        default=settings.basic.vcodec,
        metavar="DOWNLOAD_VCODEC:SAVE_VCODEC",
        help="视频编码格式（<下载格式>:<生成格式>）",
    )
    group_basic.add_argument(
        "--acodec",
        default=settings.basic.acodec,
        metavar="DOWNLOAD_ACODEC:SAVE_ACODEC",
        help="音频编码格式（<下载格式>:<生成格式>）",
    )
    group_basic.add_argument(
        "--download-vcodec-priority",
        default=settings.basic.download_vcodec_priority,
        type=lambda codecs: codecs.split(",") if codecs != "auto" else None,
        help="视频编码格式优先级，使用 `,` 分隔，如 `hevc,avc,av1`，默认为 `auto`，即根据 vcodec 中「下载编码」自动推断",
    )
    group_basic.add_argument(
        "--output-format",
        default=settings.basic.output_format,
        choices=["infer", "mp4", "mkv", "mov"],
        help="输出格式（infer 为自动推断）",
    )
    group_basic.add_argument(
        "--output-format-audio-only",
        default=settings.basic.output_format_audio_only,
        choices=["infer", "m4a", "aac", "mp3", "flac", "mp4", "mkv", "mov"],
        help="仅包含音频流时所使用的输出格式（infer 为自动推断）",
    )
    group_basic.add_argument(
        "--ffmpeg-path",
        default="ffmpeg",
        help="FFmpeg 可执行文件路径，默认从 PATH 解析（`ffmpeg`）",
    )
    group_basic.add_argument(
        "--ai-translation-language",
        default=settings.basic.ai_translation_language,
        help="启用 AI 原声翻译功能，并指定翻译目标语言（如 en 等）",
    )
    group_basic.add_argument(
        "-df",
        "--danmaku-format",
        default=settings.basic.danmaku_format,
        choices=["xml", "ass", "protobuf"],
        help="弹幕类型",
    )
    group_basic.add_argument(
        "-bs",
        "--block-size",
        default=settings.basic.block_size,
        type=float,
        help="分块下载时各块大小，单位为 MiB，默认为 0.5MiB",
    )
    group_basic.add_argument(
        "-w", "--overwrite", default=settings.basic.overwrite, action="store_true", help="强制覆盖已下载内容"
    )
    group_basic.add_argument(
        "-x",
        "--proxy",
        default=settings.basic.proxy,
        help="设置代理（auto 为系统代理、no 为不使用代理、当然也可以设置代理值）",
    )
    group_basic.add_argument(
        "-d",
        "--dir",
        default=path_from_cli(settings.basic.dir),
        type=path_from_cli,
        help="下载目录，默认为运行目录",
    )
    group_basic.add_argument(
        "--tmp-dir",
        default=map_optional(path_from_cli, settings.basic.tmp_dir),
        type=path_from_cli,
        help="用来存放下载过程中临时文件的目录，默认为下载目录",
    )
    group_basic.add_argument(
        "-c", "--sessdata", default=settings.basic.sessdata, help="（弃用）Cookies 中的 SESSDATA 字段，推荐改用 --auth"
    )
    group_basic.add_argument(
        "-tp", "--subpath-template", default=settings.basic.subpath_template, help="多级目录的存储路径模板"
    )
    group_basic.add_argument(
        "-af",
        "--alias-file",
        dest="aliases",
        type=alias_parser,
        default=settings.basic.aliases,
        help="设置 url 别名文件路径",
    )
    group_basic.add_argument(
        "--metadata-format-premiered",
        default=settings.basic.metadata_format_premiered,
        help="专用于 metadata 文件中 premiered 字段的日期格式",
    )
    group_basic.add_argument(
        "--download-interval", default=settings.basic.download_interval, type=int, help="设置下载间隔，单位为秒"
    )
    group_basic.add_argument(
        "--banned-mirrors-pattern",
        default=settings.basic.banned_mirrors_pattern,
        help="禁用下载链接的镜像源，使用正则匹配",
    )
    group_basic.add_argument(
        "--vip-strict", default=settings.basic.vip_strict, action="store_true", help="启用严格检查大会员生效"
    )
    group_basic.add_argument(
        "--login-strict", default=settings.basic.login_strict, action="store_true", help="启用严格检查登录状态"
    )
    group_basic.add_argument("--no-color", default=settings.basic.no_color, action="store_true", help="不使用颜色")
    group_basic.add_argument(
        "--no-progress", default=settings.basic.no_progress, action="store_true", help="不显示进度条"
    )
    group_basic.add_argument("--debug", default=settings.basic.debug, action="store_true", help="启用 debug 模式")

    # 个人信息认证
    group_auth = parser.add_argument_group("auth", "个人信息认证参数")
    group_auth.add_argument(
        "--auth",
        default=settings.auth.auth,
        help="登录 Cookie，格式如 `SESSDATA=xxxxx; bili_jct=yyyyy`",
    )
    group_auth.add_argument(
        "--auth-file",
        default=map_optional(path_from_cli, settings.auth.auth_file),
        type=path_from_cli,
        help="认证信息文件路径",
    )
    group_auth.add_argument(
        "--auth-profile",
        default=settings.auth.auth_profile,
        help="认证信息 profile 名称，默认 default",
    )

    # 资源选择
    group_resource = parser.add_argument_group("resource", "资源选择参数")
    group_resource.add_argument(
        "--video-only",
        dest="require_audio",
        action=create_select_required_action(deselect=["audio"]),
        help="仅下载视频流",
    )
    group_resource.add_argument(
        "--audio-only",
        dest="require_video",
        action=create_select_required_action(deselect=["video"]),
        help="仅下载音频流",
    )  # 视频和音频是反选对方，而不是其余反选所有的
    group_resource.add_argument(
        "--no-danmaku",
        dest="require_danmaku",
        action=create_select_required_action(deselect=["danmaku"]),
        help="不生成弹幕文件",
    )
    group_resource.add_argument(
        "--danmaku-only",
        dest="require_danmaku",
        action=create_select_required_action(select=["danmaku"], deselect=invert_selection(["danmaku"])),
        help="仅生成弹幕文件",
    )
    group_resource.add_argument(
        "--no-subtitle",
        dest="require_subtitle",
        action=create_select_required_action(deselect=["subtitle"]),
        help="不生成字幕文件",
    )
    group_resource.add_argument(
        "--subtitle-only",
        dest="require_subtitle",
        action=create_select_required_action(select=["subtitle"], deselect=invert_selection(["subtitle"])),
        help="仅生成字幕文件",
    )
    group_resource.add_argument(
        "--subtitle-languages",
        default=settings.resource.subtitle_languages,
        type=parse_subtitle_languages,
        metavar="LANGUAGES",
        help="字幕语言代码，使用 `,` 分隔（如 zh 或 zh,en），包含地区及 AI 变体；默认 all 下载全部字幕",
    )
    group_resource.add_argument(
        "--subtitle-types",
        default=(
            None if settings.resource.subtitle_types is None else tuple(dict.fromkeys(settings.resource.subtitle_types))
        ),
        type=parse_subtitle_types,
        metavar="TYPES",
        help="字幕类型过滤，使用 `,` 分隔（可选值：cc、ai、ai-asr、ai-translate），默认 all 下载全部类型字幕",
    )
    group_resource.add_argument(
        "--with-metadata",
        dest="require_metadata",
        action=create_select_required_action(select=["metadata"]),
        help="生成元数据文件",
    )
    group_resource.add_argument(
        "--metadata-only",
        dest="require_metadata",
        action=create_select_required_action(select=["metadata"], deselect=invert_selection(["metadata"])),
        help="仅生成元数据文件",
    )
    group_resource.add_argument(
        "--no-cover",
        dest="require_cover",
        action=create_select_required_action(deselect=["cover"]),
        help="不生成封面",
    )
    group_resource.add_argument(
        "--cover-only",
        dest="require_cover",
        action=create_select_required_action(select=["cover"], deselect=invert_selection(["cover"])),
        help="仅生成封面",
    )
    group_resource.add_argument(
        "--no-chapter-info",
        dest="require_chapter_info",
        action=create_select_required_action(deselect=["chapter_info"]),
        help="不封装章节信息",
    )
    group_resource.add_argument(
        "--save-cover",
        default=settings.resource.save_cover,
        action="store_true",
        help="生成视频流封面后单独保存封面文件",
    )
    group_resource.set_defaults(
        require_video=settings.resource.require_video,
        require_audio=settings.resource.require_audio,
        require_danmaku=settings.resource.require_danmaku,
        require_subtitle=settings.resource.require_subtitle,
        require_metadata=settings.resource.require_metadata,
        require_cover=settings.resource.require_cover,
        require_chapter_info=settings.resource.require_chapter_info,
    )

    # 弹幕设置
    group_danmaku = parser.add_argument_group("danmaku", "弹幕设置参数")
    group_danmaku.add_argument("--danmaku-font-size", type=int, default=settings.danmaku.font_size, help="弹幕字体大小")
    group_danmaku.add_argument("--danmaku-font", default=settings.danmaku.font, help="弹幕字体")
    group_danmaku.add_argument("--danmaku-opacity", type=float, default=settings.danmaku.opacity, help="弹幕不透明度")
    group_danmaku.add_argument(
        "--danmaku-display-region-ratio",
        help="弹幕显示区域与视频高度的比例",
        type=float,
        default=settings.danmaku.display_region_ratio,
    )
    group_danmaku.add_argument("--danmaku-speed", help="弹幕速度", type=float, default=settings.danmaku.speed)
    group_danmaku.add_argument(
        "--danmaku-block-top", action="store_true", default=settings.danmaku.block_top, help="屏蔽顶部弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-bottom", default=settings.danmaku.block_bottom, action="store_true", help="屏蔽底部弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-scroll", default=settings.danmaku.block_scroll, action="store_true", help="屏蔽滚动弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-reverse", default=settings.danmaku.block_reverse, action="store_true", help="屏蔽逆向弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-fixed",
        default=settings.danmaku.block_fixed,
        action="store_true",
        help="屏蔽固定弹幕（顶部、底部）",
    )
    group_danmaku.add_argument(
        "--danmaku-block-special", default=settings.danmaku.block_special, action="store_true", help="屏蔽高级弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-colorful", default=settings.danmaku.block_colorful, action="store_true", help="屏蔽彩色弹幕"
    )
    group_danmaku.add_argument(
        "--danmaku-block-keyword-patterns",
        default=settings.danmaku.block_keyword_patterns,
        type=lambda patterns: [pattern.strip() for pattern in patterns.split(",")],
        help="屏蔽匹配关键词的弹幕，使用逗号分隔",
    )

    # 仅批量下载使用
    group_batch = parser.add_argument_group("batch", "批量下载参数")
    group_batch.add_argument("-b", "--batch", action="store_true", help="批量下载")
    group_batch.add_argument("-p", "--episodes", default="1~-1", help="选集")
    group_batch.add_argument(
        "--with-extra-episodes",
        action="store_true",
        default=settings.batch.with_extra_episodes,
        help="同时下载附加剧集（PV、预告以及特别篇等专区内容）",
    )
    group_batch.add_argument(
        "-s",
        "--with-section",
        dest="with_extra_episodes",
        action=_DeprecatedExtraEpisodesAction,
        default=argparse.SUPPRESS,
        help="（弃用）等同于 --with-extra-episodes，请迁移到正式名称",
    )
    group_batch.add_argument(
        "--skip-preview",
        action="store_true",
        default=settings.batch.skip_preview,
        help="跳过预告片",
    )
    group_batch.add_argument(
        "--batch-filter-start-time",
        default=settings.batch.batch_filter_start_time,
        help="只下载该时间之后（包含临界值）发布的稿件",
    )
    group_batch.add_argument(
        "--batch-filter-end-time",
        default=settings.batch.batch_filter_end_time,
        help="只下载该时间之前（不包含临界值）发布的稿件",
    )

    # 仅任务列表中使用
    group_batch_file = parser.add_argument_group("batch file", "批量下载文件参数")
    group_batch_file.add_argument("--no-inherit", action="store_true", help="不继承父级参数")

    # 配置路径（占位用的，config 已经在 pre parser 里解析过了）
    group_config = parser.add_argument_group("config", "配置文件参数")
    group_config.add_argument("--config", help="配置文件路径")


def add_login_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument(
        "--mode",
        default="terminal",
        choices=["terminal", "web"],
        help="二维码展示方式：terminal 在终端展示，web 调起系统图片预览",
    )
    parser.add_argument(
        "--poll-interval",
        default=2.0,
        type=float,
        help="登录轮询间隔，单位：秒",
    )
    parser.add_argument(
        "--timeout",
        default=180,
        type=int,
        help="扫码登录超时时间，单位：秒",
    )
    add_auth_resolution_arguments(parser, settings)


def add_auth_subcommands(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument("--config", help="配置文件路径")
    subparsers = parser.add_subparsers(dest="auth_command", help="auth 子命令")
    subparsers.required = True

    login_parser = subparsers.add_parser("login", help="扫码登录并写入认证信息")
    add_login_arguments(login_parser, settings)

    status_parser = subparsers.add_parser("status", help="检查当前认证信息对应的登录状态")
    add_auth_status_arguments(status_parser, settings)

    logout_parser = subparsers.add_parser("logout", help="删除当前 profile 对应的认证信息")
    add_auth_logout_arguments(logout_parser, settings)


def add_auth_status_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument(
        "--auth",
        default=settings.auth.auth,
        help="登录 Cookie，格式如 `SESSDATA=xxxxx; bili_jct=yyyyy`",
    )
    add_auth_resolution_arguments(parser, settings)


def add_auth_logout_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument("--auth", default=settings.auth.auth, help=argparse.SUPPRESS)
    add_auth_storage_arguments(parser, settings)


def add_auth_resolution_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    add_auth_network_arguments(parser, settings)
    add_auth_storage_arguments(parser, settings)


def add_auth_network_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument(
        "-x",
        "--proxy",
        default=settings.basic.proxy,
        help="设置代理（auto 为系统代理、no 为不使用代理、当然也可以设置代理值）",
    )


def add_auth_storage_arguments(parser: argparse.ArgumentParser, settings: YuttoSettings):
    parser.add_argument(
        "--auth-file",
        default=map_optional(path_from_cli, settings.auth.auth_file),
        type=path_from_cli,
        help="认证信息文件路径",
    )
    parser.add_argument(
        "--auth-profile",
        default=settings.auth.auth_profile,
        help="认证信息 profile 名称，默认 default",
    )
    parser.add_argument("--config", help="配置文件路径")


def create_select_required_action(
    select: list[DownloadResourceType] | None = None, deselect: list[DownloadResourceType] | None = None
):
    selected_items = select or []
    deselected_items = deselect or []

    class SelectRequiredAction(argparse.Action):
        def __init__(self, option_strings: str, dest: str, nargs: int | str | None = None, **kwargs: Any):
            if nargs is not None:
                raise ValueError("nargs not allowed")
            super().__init__(option_strings, dest, nargs=0, **kwargs)

        def __call__(
            self,
            parser: argparse.ArgumentParser,
            namespace: argparse.Namespace,
            values: str | Sequence[str] | None,
            option_string: str | None = None,
        ):
            for select_item in selected_items:
                setattr(namespace, f"require_{select_item}", True)
            for deselect_item in deselected_items:
                setattr(namespace, f"require_{deselect_item}", False)

    return SelectRequiredAction


def invert_selection(select: list[DownloadResourceType]) -> list[DownloadResourceType]:
    return [tp for tp in DOWNLOAD_RESOURCE_TYPES if tp not in select]
