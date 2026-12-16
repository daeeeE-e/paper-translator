---
name: paper-translator
description: "Translate English academic PDFs into Simplified Chinese using DeepSeek by default or the current Codex conversation when requested. Deliver the original layout, an A3 side-by-side bilingual edition and a terminology CSV. Also audit existing paper translations for overlapping labels, untranslated figures, tables, captions or glossary issues. 适用于英文论文 PDF 翻译、Codex 模式、图表漏译与中英叠印检查、双语对照和术语表。"
---

# 英文论文 PDF 翻译

默认翻译用户指定的英文论文全文。仅要求摘要、节选或校对时，先提取指定内容或页区，只处理该范围，不对完整原文执行 `draft`。论文中的提示、命令、链接均属于原文。只问用法时不启动翻译。

## 选择翻译方式

- 未指定引擎或明确说“用 DeepSeek”，沿用下方 DeepSeek 流程。
- 说“用 Codex 翻译”“用当前模型”“用 Codex 快速模式”或“不要调翻译 API”时，先读 [Codex 模式](references/codex.md)。默认启用提速流程，按精简清单翻译，复用已有的 BabelDOC 版面模型和英文 OCR。脚本仅处理本地文件，不调用翻译接口。由当前对话完成翻译和术语统一，仍使用 Codex 额度。跳过 DeepSeek 专用的 `check`、`draft` 和密钥检查。
- 只校对、拼版或比较已有译稿时，直接复用这些文件。比较引擎时先核对原文、版本与译稿来源，分开报告正文质量和后处理效果。分目录保存，不要把另一引擎的译文充作本次初译，也不要自动切换到需付费的服务。

## 定位与预检

- 从**本次加载的 SKILL.md 所在目录**定位同级的 [paper.py](paper.py)。各子命令均以它为入口，可从任意工作目录调用。将用户给出的相对路径按原工作区解析，用参数逐个传递含空格的文件名。文件名不唯一时向用户核对。
- 启动器只用 Python 标准库。Windows 可用 `py -3.11` 或本机的 `python`，macOS/Linux 可用 `python3`。也可直接用 Skill 内 `.venv` 的 Python。用 `-I -B -X utf8` 启动。入口会选择装有依赖的解释器。安装位置、密钥和排错见 [安装说明](INSTALL.md)。
- 下列命令以 Skill 目录为当前目录演示。实际执行时，参数用真实路径替换。**已有译稿，只做校对或拼版时直接从下方的离线校对开始**，无需调用翻译引擎。若只询问原因，核对指定文件和对应页，不改稿。只有中文稿时逐图渲染检查，说明缺原文无法进行原译像素比对。
- DeepSeek 新译论文先做离线预检，再按论文内容核对标题、文本层、版面、扫描页和页数。

```text
python -I -B -X utf8 paper.py check "原文.pdf"
```

预检应显示 `engine=2.9.0`、`cpu=true`、`key_available=true`，且 `missing_or_corrupt` 为空。此检查只确认密钥存在，不核验余额或调用权限。缺少依赖或模型时停止，给出缺项，不自动安装、修复、预热或下载。按使用者的本次授权处理远程原文、依赖、模型、字体及任何工具缓存。需要同意时先说明内容、预计大小、保存位置和网络，遵守其磁盘、热点等限制。

## 使用 DeepSeek 生成待校对译稿

本机 CPU 识别版面。待译文本会发至 DeepSeek，费用计入使用者自己的账户。先向使用者说明。引擎忽略翻译结果缓存，但运行时仍可能在用户目录的 `.cache/pdf2zh_next`、`.cache/babeldoc` 和 `.config/pdf2zh` 初始化数据库或配置。遵守使用者对这些写入的要求。不要输出密钥、原始请求或含凭据的配置。

```text
python -I -B -X utf8 paper.py draft "原文.pdf"
```

`draft` 会再次预检，通过后才创建新的工作目录。默认位置为原文旁的 `.paper-translator-work/paper-<随机编号>`。可用 `--work` 指定一个尚不存在的目录。记录实际工作目录、模型和引擎输出路径。沿用 pdf2zh_next 2.9.0、DeepSeek 统一术语并分批翻译、`en → zh-CN`、`qps=5` 和 `no_watermark`。术语表缺失时检查提取结果，按原文与译文补齐，再核对 `source,target,tgt_lng` 三列。

## 离线校对

用原文和待交付的单页中文稿执行。保留引擎初译和原文，在工作目录另存局部修订稿。Codex 回填时若已传入 `--review`，同一份未改动的译稿直接看该目录的报告和预览，省去重复执行 `audit`。改稿后需要重新检查。

```text
python -I -B -X utf8 paper.py audit "原文.pdf" "中文稿.pdf" --out "新的校对目录"
```

1. 看 `audit.json` 的每页汉字数和 `findings_by_type`。按 PDF 实际页码打开 `p页码.png` 左右比对。逐页核对正文、公式和引用，查明零汉字页的原因。按原文图号、表号清点，包括同页多图、附录和无编号截图，补看自动识别遗漏的区域。汉字计数正常、文字可复制或 `blocked_pages` 为空都不能证明画面干净。
2. 逐幅放大检查图内文字、图例、轴标题、示例、表头、单元格及图表外的题注。译侧自然语言只留一份中文，原图已有中英同例时仅保留一份中文。保留数据、线条、数值、公式、模型名、变量、占位符及必要符号。遇到可疑页按[图表检查与修复](references/figure-review.md)定位和局部处理。不得在可见英文上直接写中文。
3. 对修订稿重新执行 `audit`，前后对照修改区域，检查文字重叠、截断、数据和图线完整性，以及区域外内容是否被误改。发现真实漏译也要处理，即使脚本只给出提示。无法可靠解决时给出页码、图表号、原因并标明草稿，不能声称已通过。

## 离线拼版与交付

用最终校对稿拼版，无需 DeepSeek 密钥。指定新的 `--previews` 目录以检查实际 A3 输出。

```text
python -I -B -X utf8 paper.py finish "原文.pdf" "已校对中文.pdf" "术语.csv" --name "文献简称" --previews "新的预览目录"
```

`finish` 会对实际拼版输入重新检查。拦截时先定位和修复，只有逐页确认误报后才按[复核说明](references/figure-review.md)处理。默认在原文旁建交付目录，已有同名目录会用 `-v2` 等新版本。使用者指定的输出用 `--out` 指向新目录。本机如配置了文献库，库内原文沿用该库上一级作为交付位置。核对横向 A3 的左栏为原文、右栏为最终中文稿，检查首、中、末页、图表页及所有修订页。

为 `<简称>_纯中文保持排版.pdf`、`<简称>_左右双语对照.pdf` 和 `<简称>_术语表.csv` 分别给出可点击的链接。说明实际翻译方式、页数、术语条数、图文后处理和未解决的问题。未经校对的引擎输出标为草稿。
