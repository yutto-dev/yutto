from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from yutto.core.operation import ReportLevel, emit_download_report
from yutto.exceptions import PostprocessingError
from yutto.utils.ffmpeg import FFmpeg, FFmpegCommandBuilder
from yutto.utils.image import detect_image_extension
from yutto.utils.metadata import format_ffmetadata

if TYPE_CHECKING:
    import subprocess
    from typing import Protocol

    from yutto.downloader.planner import DownloadPlan

    class FFmpegRunner(Protocol):
        async def exec_async(self, args: list[str]) -> subprocess.CompletedProcess[bytes]: ...


class MediaMuxer:
    """Own one FFmpeg invocation and any partial output it creates."""

    def __init__(self, ffmpeg: FFmpegRunner | None = None):
        self._ffmpeg = ffmpeg

    async def mux(self, plan: DownloadPlan) -> None:
        command_builder = FFmpegCommandBuilder()
        output = command_builder.add_output(plan.paths.output)
        emit_download_report("开始合并……")

        if plan.video is not None:
            video_input = command_builder.add_video_input(plan.paths.video)
            output.use(video_input)
            output.set_vcodec(plan.video_save_codec)
            if plan.attach_hvc1_tag:
                output.with_extra_options([f"-tag:v:{video_input.stream_id}", "hvc1"])

        if plan.audio is not None:
            audio_input = command_builder.add_audio_input(plan.paths.audio)
            output.use(audio_input)
            output.set_acodec(plan.audio_save_codec)

        if plan.video is not None and plan.resources.has_cover:
            cover_input = command_builder.add_video_input(plan.paths.cover)
            output.use(cover_input)
            output.set_cover(cover_input, codec=get_cover_codec(plan.paths.cover))

        temp_metadata_path: Path | None = None
        try:
            if plan.resources.embedded_metadata is not None:
                plan.paths.temporary_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="\n",
                    dir=plan.paths.temporary_dir,
                    prefix=f".{plan.paths.output.stem}_metadata_",
                    suffix=".ini",
                    delete=False,
                ) as temp_file:
                    temp_metadata_path = Path(temp_file.name)
                    temp_file.write(
                        format_ffmetadata(
                            tags=dict(plan.resources.embedded_metadata.tags),
                            chapter_info_data=plan.resources.embedded_metadata.chapters,
                        )
                    )
                metadata_input = command_builder.add_metadata_input(temp_metadata_path)
                output.use(metadata_input)
            elif plan.video is not None and plan.resources.has_chapter_info:
                metadata_input = command_builder.add_metadata_input(plan.paths.chapter_info)
                output.use(metadata_input)

            output.with_extra_options(["-strict", "unofficial"])
            command_builder.with_extra_options(["-threads", str(os.cpu_count() or 1)])
            command_builder.with_extra_options(["-y"])

            ffmpeg = self._ffmpeg if self._ffmpeg is not None else FFmpeg()
            try:
                result = await ffmpeg.exec_async(command_builder.build())
            except asyncio.CancelledError:
                plan.paths.output.unlink(missing_ok=True)
                raise
        finally:
            if temp_metadata_path is not None:
                temp_metadata_path.unlink(missing_ok=True)

        if result.returncode != 0:
            plan.paths.output.unlink(missing_ok=True)
            detail = result.stderr.decode()
            message = "合并失败！"
            if detail:
                message += f"\n{detail}"
            raise PostprocessingError(message)

        emit_download_report(result.stderr.decode(), level=ReportLevel.DEBUG)
        if not plan.paths.output.exists():
            raise PostprocessingError("合并失败：FFmpeg 未生成目标文件！")
        emit_download_report("合并完成！")


def get_cover_codec(path: Path) -> str:
    with path.open("rb") as cover_file:
        return "copy" if detect_image_extension(cover_file.read(12)) == ".jpg" else "png"
