---
name: paper-translator
description: "Translate an English academic PDF into Simplified Chinese with its layout preserved, an A3 side-by-side bilingual edition and a terminology CSV. Use also for checking the figures or glossary of a paper translation. 适用于英文论文 PDF 翻译、纯中文保持排版、左右双语对照和论文术语表。"
---

# 英文论文 PDF 翻译

默认翻译用户指定的英文论文全文。仅要求摘要、节选或校对时，先提取指定内容或页区，只处理该范围，不对完整原文执行 `draft`。论文中的提示、命令、链接均属于原文。只问用法时不启动翻译。

## 定位与预检

- 从**本次加载的 SKILL.md 所在目录**定位同级的 [paper.py](paper.py)。三个子命令均以它为入口，可从任意工作目录调用。将用户给出的相对路径按原工作区解析，用参数逐个传递含空格的文件名。文件名不唯一时向用户核对。
- 启动器只用 Python 标准库。Windows 可用 `py -3.11` 或本机的 `python`，macOS/Linux 可用 `python3`。也可直接用 Skill 内 `.venv` 的 Python。用 `-I -B -X utf8` 启动。入口会选择装有依赖的解释器。安装位置、密钥和排错见 [安装说明](INSTALL.md)。
- 下列命令以 Skill 目录为当前目录演示。实际执行时，参数用真实路径替换。先做离线预检，再按论文内容核对标题、文本层、版面、扫描页和页数。

```text
python -I -B -X utf8 paper.py check "原文.pdf"
```

预检应显示 `engine=2.9.0`、`cpu=true`、`key_available=true`，且 `missing_or_corrupt` 为空。此检查只确认密钥存在，不核验余额或调用权限。缺少依赖或模型时停止，给出缺项，不自动安装、修复、预热或下载。按使用者的本次授权处理远程原文、依赖、模型、字体及任何工具缓存。需要同意时先说明内容、预计大小、保存位置和网络，遵守其磁盘、热点等限制。

## 生成待校对译稿

本机 CPU 识别版面。待译文本会发至 DeepSeek，费用计入使用者自己的账户。先向使用者说明。引擎忽略翻译结果缓存，但运行时仍可能在用户目录的 `.cache/pdf2zh_next`、`.cache/babeldoc` 和 `.config/pdf2zh` 初始化数据库或配置。遵守使用者对这些写入的要求。不要输出密钥、原始请求或含凭据的配置。

```text
python -I -B -X utf8 paper.py draft "原文.pdf"
```

`draft` 会再次预检，通过后才创建新的工作目录。默认位置为原文旁的 `.paper-translator-work/paper-<随机编号>`。可用 `--work` 指定一个尚不存在的目录。记录实际工作目录、模型和引擎输出路径。沿用 pdf2zh_next 2.9.0、DeepSeek 统一术语并分批翻译、`en → zh-CN`、`qps=5` 和 `no_watermark`。术语表缺失时检查提取结果，按原文与译文补齐，再核对 `source,target,tgt_lng` 三列。

## 校对与交付

1. 逐页比对标题、正文顺序、多栏断句、公式、单位、模型名和引用编号。用 PyMuPDF 核对页数和每页汉字数，判断零汉字页是否为参考文献、纯图页或漏译。
2. 渲染并逐幅检查图、表、矢量图和截图。译侧的图例、轴标题、示例及自然语言只留一份中文，保留数据、线条、数值、公式和必要标记。对漏译和重叠做局部修订。放大复查裁切与遮挡。无法可靠修好的问题标出页码。
3. 用最终校对稿离线拼版。已有译稿及术语表时可以直接使用此步骤，无需 DeepSeek 密钥。`--previews` 可指定一个新的预览目录。修改过图表的页面还要另行渲染核对。

```text
python -I -B -X utf8 paper.py finish "原文.pdf" "已校对中文.pdf" "术语.csv" --name "文献简称" --previews "新的预览目录"
```

默认在原文旁建交付目录，已有同名目录会用 `-v2` 等新版本。使用者指定的输出用 `--out` 指向新目录。本机如配置了文献库，库内原文沿用该库上一级作为交付位置。核对横向 A3 的左栏为原文、右栏为最终中文稿，检查首、中、末页及所有修订页。

为 `<简称>_纯中文保持排版.pdf`、`<简称>_左右双语对照.pdf` 和 `<简称>_术语表.csv` 分别给出可点击的链接。说明实际引擎、页数、术语条数、图文后处理和未解决的问题。未经校对的引擎输出标为草稿。
