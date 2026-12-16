# paper-translator

在 Codex 里把英文论文 PDF 翻译成简体中文。默认使用 DeepSeek，也可以直接用当前 Codex 对话翻译。每篇论文可交付一份保留排版的中文 PDF、一份左英文右中文的横向 A3 双语 PDF，以及一份中英术语表 CSV。

[下载便携包（约 52 KB）](https://github.com/daeeeE-e/paper-translator/raw/refs/heads/main/dist/paper-translator.zip) · [安装说明](INSTALL.md) · [SHA-256 校验值](dist/SHA256SUMS.txt)

## 安装

[打开中文安装说明](INSTALL.md)，里面有 Windows、macOS 和 Linux 的环境配置步骤。已经在使用 Codex 的读者也可以把下面这句话发给它。

> 请从 https://github.com/daeeeE-e/paper-translator 安装 paper-translator。仓库根目录就是 Skill 目录。安装后先做离线环境检查，缺少依赖或模型时告诉我需要下载什么、多大、保存在哪里，再等我确认。

手动安装推荐解压便携包，直接把里面的 `paper-translator` 文件夹放入安装说明指定的 Skills 目录。升级时用包内同名文件更新原来的 Skill 目录，保留自己的 `.venv` 和本机配置，然后重新打开 Codex 聊天。

也可以[下载源码 ZIP](https://github.com/daeeeE-e/paper-translator/archive/refs/heads/main.zip)。解压后，把包含 `SKILL.md` 的 `paper-translator-main` 文件夹改名为 `paper-translator`，再按安装说明放入 Codex 的 Skills 目录。

## 使用

把英文论文 PDF 附到 Codex 聊天里，按需选一种方式。

**用当前 Codex 对话翻译**

```text
$paper-translator 用 Codex 翻译这篇论文，保留排版。
```

只需 Python 3.10 或更新版本和 PyMuPDF 1.25.1 或更新版本。翻译会使用 Codex 额度，无需另配 DeepSeek 或 OpenAI API 密钥。

[Codex 模式](references/codex.md) 会合并重复文本，按页批量回填译文。正文清单准备好后就可以开始翻译，同时处理图表。如果本机已有 BabelDOC 版面模型和 Tesseract 英文语言数据，还可以辅助识别复杂版面和图中文字。缺少可选资源时仍可处理正文，图表需要对照原图复核。

**用 DeepSeek 翻译（默认）**

```text
$paper-translator 帮我把这篇英文论文翻译成中文。
```

按[安装说明](INSTALL.md)配置 pdf2zh_next、BabelDOC 和自己的 `DEEPSEEK_API_KEY`。本机 CPU 识别版面，待译文本会发送给 DeepSeek 提取术语并翻译，可能产生 API 费用。

仓库和便携包均不包含 API 密钥、论文、运行环境或模型。

## 离线校对图表

已有原文和中文稿时，附上两份 PDF 后即可单独检查，无需重新翻译。

```text
$paper-translator 检查这两份 PDF 的图表有没有中英文叠印、漏译或断开的图注。
```

也可以在 Skill 目录中执行以下命令。校对和拼版只需本机 Python 和 PyMuPDF，无需 DeepSeek 密钥。

```text
python -I -B -X utf8 paper.py audit "原文.pdf" "中文稿.pdf" --out "新的校对目录"
```

`audit` 会比对文字位置和渲染画面，把疑似问题的页码、区域和示例写入 `audit.json`，并生成候选页的左右对照预览。原文件保持不变。

`finish` 拼版前会重新检查。遇到疑似叠印或多处图内英文标签原样保留时，先暂停交付。请逐图核对表头、图注、图线、数据和模型名，再处理真实问题。自动检查可能误报或漏报，具体做法见[图表检查与修复](references/figure-review.md)。
