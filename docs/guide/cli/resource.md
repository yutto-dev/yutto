---
aside: true
---

# 资源选择参数

这里有一些参数专用于资源选择，你可以告诉我你需要哪些资源，比如弹幕、音频、视频等等。

## 仅下载视频流

- 参数 `--video-only`
- 默认值 `False`

::: tip

这里「仅下载视频流」是指视频中音视频流仅选择视频流，而不是仅仅下载视频而不下载弹幕字幕等资源，如果需要取消字幕等资源下载，请额外使用 `--no-danmaku` 等参数。

「仅下载音频流」也是同样的。

:::

## 仅下载音频流

- 参数 `--audio-only`
- 默认值 `False`

仅下载其中的音频流，保存为 `.m4a` 文件。

## 不生成弹幕文件

- 参数 `--no-danmaku`
- 默认值 `False`

## 仅生成弹幕文件

- 参数 `--danmaku-only`
- 默认值 `False`

## 不生成字幕文件

- 参数 `--no-subtitle`
- 默认值 `False`

## 仅生成字幕文件

- 参数 `--subtitle-only`
- 默认值 `False`

## 选择字幕语言

- 参数 `--subtitle-languages`
- 默认值 `all`（下载所有可用字幕）

使用逗号分隔语言代码，例如 `zh` 仅选择中文，`zh,en` 选择中文和英文。常用语言代码如下：

- `zh`：中文
- `en`：英文
- `ja`：日文
- `ko`：韩文
- `es`：西班牙文
- `pt`：葡萄牙文
- `fr`：法文
- `de`：德文
- `ru`：俄文

匹配不区分大小写，并包含地区、文字及 AI 变体：例如 `zh` 包含 `zh-CN`、`zh-Hans`、`zh-Hant`、`ai-zh`，`en` 包含 `en-US`、`ai-en`。指定更具体的代码可缩小范围，例如 `zh-Hans` 选择简体中文，`ai-zh` 仅选择自动生成的中文字幕。

## 过滤字幕类型

- 参数 `--subtitle-types`
- 默认值 `all`（下载所有类型的字幕）

按 B 站字幕轨道类型过滤最终下载的字幕，使用逗号分隔多选（例如 `cc` 或 `cc,ai-asr`），匹配不区分大小写，可选值如下：

- `all`：下载全部类型的字幕（仅可单独使用，不能与其他类型组合）
- `cc`：仅人工 / UP 主上传的 CC 字幕
- `ai`：所有 AI 生成字幕（包含 `ai-asr` 与 `ai-translate`）
- `ai-asr`：AI 语音识别字幕（原语言转写）
- `ai-translate`：AI 机翻字幕

可与 `--subtitle-languages` 组合使用，例如 `--subtitle-languages zh,en --subtitle-types cc,ai-asr`。

### 字幕文件名冲突消歧

当单次下载中多条字幕轨道的语言显示名相同（或仅大小写 / Unicode 规范化形式不同，如 `en` 与 `ai-en` 均显示为 `English`）时，会自动消歧避免相互覆盖：

- 无冲突的轨道保持原有命名 `{视频名}.{语言名}.srt` 不变
- 发生冲突的轨道在语言代码非空且与语言显示名不等价时追加语言代码（如 `video.English.en.srt`、`video.English.ai-en.srt`）
- 若语言代码缺失、与显示名等价，或追加语言代码后仍冲突，则按原始轨道顺序为后续冲突项追加数字后缀（如 `video.English.en (1).srt`；例如先前的消歧结果 `English.en` 与后续原本显示为 `English.en` 的轨道冲突时，后者会得到 `English.en (1)`）

::: tip

冲突检测不区分大小写且按 Unicode 规范化比较，可避免在 macOS / Windows 大小写不敏感文件系统上覆盖文件；该去重仅作用于单次下载计划内的多条轨道。

:::

## 生成媒体元数据文件

- 参数 `--with-metadata`
- 默认值 `False`

目前媒体元数据生成尚在试验阶段，可能提取出的信息并不完整。

## 仅生成媒体元数据文件

- 参数 `--metadata-only`
- 默认值 `False`

## 不生成视频封面

- 参数 `--no-cover`
- 默认值 `False`

::: tip

当前仅支持为包含视频流的视频生成封面。

:::

## 生成视频流封面时单独保存封面

- 参数 `--save-cover`
- 默认值 `False`

## 仅生成视频封面

- 参数 `--cover-only`
- 默认值 `False`

## 不生成章节信息

- 参数 `--no-chapter-info`
- 默认值 `False`

不生成章节信息，包含 MetaData 和嵌入视频流的章节信息。

## 配置项

与命令行界面完全不同，配置文件可以直接表明你要下载的资源类型，比如：

```toml [yutto.toml]
[resource]
require_audio = false
require_subtitle = false
require_danmaku = false
```

如上配置表明了你不需要音频、字幕和弹幕资源。

具体配置项如下：

### 是否需要视频流

- 配置项 `resource.video_only`
- 默认值 `True`

### 是否需要音频流

- 配置项 `resource.require_audio`
- 默认值 `True`

### 是否需要弹幕

- 配置项 `resource.require_danmaku`
- 默认值 `True`

### 是否需要字幕

- 配置项 `resource.require_subtitle`
- 默认值 `True`

### 字幕语言选择

- 配置项 `resource.subtitle_languages`
- 默认值 `None`（下载所有可用字幕）

空数组 `[]` 表示不选择任何字幕。

### 字幕类型过滤

- 配置项 `resource.subtitle_types`
- 默认值 `None`（下载所有类型的字幕）

数组元素可选值为 `"cc"`、`"ai"`、`"ai-asr"`、`"ai-translate"`（例如 `subtitle_types = ["cc", "ai-asr"]`）；空数组 `[]` 表示不选择任何字幕。

### 是否需要媒体元数据

- 配置项 `resource.require_metadata`
- 默认值 `False`

### 是否需要视频封面

- 配置项 `resource.require_cover`
- 默认值 `True`

### 是否需要章节信息

- 配置项 `resource.require_chapter_info`
- 默认值 `True`

### 生成视频流封面时单独保存封面

- 配置项 `resource.save_cover`
- 默认值 `False`
