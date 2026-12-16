# 安装论文 PDF 翻译 Skill

把英文论文翻译成简体中文，得到保留排版的中文 PDF、左英文右中文的横向 A3 PDF 和中英术语 CSV。默认沿用 DeepSeek API。也可让当前 Codex 对话翻译，本机脚本负责提取和回填。

ZIP 只含 Skill、脚本和本说明。没有论文、API 密钥、虚拟环境或模型。已有相同环境的读者可以直接跳到「离线检查」。首次设置推荐 **64 位 Python 3.11** 和支持 Skill 的 Codex。

**想让 Codex 帮你安装？** 把收到的 ZIP 保存在自己的电脑上，附到 Codex 聊天里，或告诉 Codex 本地文件位置。可以直接发下面这句。

> 请把这个 ZIP 里的 paper-translator 安装到当前项目，先复用已有 Python 环境并做离线检查。缺依赖或模型时，请告诉我需要下载什么、多大、存在哪，用什么网络，等我同意后再下载。DeepSeek 密钥我自己设置。

下面也给出了完整的手动步骤。先选定最终安装目录，再创建虚拟环境，以后分享时只发原始 ZIP。

## 1. 让 Codex 找到 Skill

解压 ZIP，把整个 `paper-translator` 文件夹放到以下任一位置，只选一个。

| 想在哪里使用 | 解压后的入口文件 |
| --- | --- |
| 自己的所有项目 | 用户主目录下的 `.agents/skills/paper-translator/SKILL.md` |
| 仅某个项目 | 项目根目录下的 `.agents/skills/paper-translator/SKILL.md` |

Windows 的用户主目录可以在资源管理器地址栏输入 `%USERPROFILE%` 打开。macOS/Linux 用 `~`。如果想让虚拟环境放在数据盘，可以选数据盘上的项目安装。留意不要解压成两层 `paper-translator/paper-translator`。打开或重新打开相应项目的 Codex 聊天。

**以下安装命令都从刚解压的 `paper-translator` 文件夹运行**，也就是能同时看见 `SKILL.md`、`paper.py` 和 `requirements.txt` 的位置。无需修改脚本或照搬发件人的盘符。

## 选择模式

两种模式用同一份 Skill。把 PDF 拖进聊天框，发送其中一句即可。

- `$paper-translator 用 Codex 翻译这篇论文，保留排版。` 当前对话翻译，使用 Codex 额度。无需 DeepSeek 或 OpenAI API 密钥。只需 Python 3.10 或更新版本和 PyMuPDF 1.25.1 或更新版本。已有可用环境即可开始，跳过下文的 DeepSeek 安装、模型和密钥步骤。缺包时，在获准安装后用所选环境的 `python -m pip install "PyMuPDF>=1.25.1"`。脚本不会自动安装资源。详细步骤见 [Codex 模式](references/codex.md)。
- `$paper-translator 用 DeepSeek 翻译这篇论文。` 使用 DeepSeek API 并可能计费。没有指定翻译方式时也走这个流程。按下面第 2 至 4 节准备环境。

两种方式都要复核图表与版面。Codex 模式使用当前对话处理论文内容，耗时和用量随文档长度、扫描页与图表数量而变。它不把会员凭据交给脚本，也不需要额外购买翻译 API。

## 2. 准备 DeepSeek 的 Python 环境

已有环境必须包含 `pdf2zh-next==2.9.0`、`BabelDOC==0.6.2`、PyMuPDF 和 CPU 版 ONNX Runtime。若已装好，激活它后运行第 4 步。也可以把环境解释器的完整路径设为可选环境变量 `PAPER_TRANSLATOR_PYTHON`。常规新安装无需设置此变量。

第一次安装时，先确认可以联网、磁盘有空间，再按系统执行。第一行通过已安装的 Python 在 Skill 目录创建专用 `.venv`，第二行从配置的 Python 软件源安装依赖。默认源为 PyPI，下载量依系统和已有环境而异。命令关闭 pip 下载缓存。若电脑由他人或代理操作，应先说明预计用量、位置和网络并取得本次同意。

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip --disable-pip-version-check install --no-cache-dir -r requirements.txt
```

**macOS 或 Linux**

```sh
python3.11 -m venv .venv
./.venv/bin/python -m pip --disable-pip-version-check install --no-cache-dir -r requirements.txt
```

若找不到 `py`，可用已有的 64 位 Python 3.11 的 `python` 命令替换 `py -3.11`。Linux 缺少 `venv` 时需先准备发行版对应的 Python venv 组件。Windows 若报 ONNX Runtime 的 DLL 加载错误，核对 Python 架构和 Microsoft Visual C++ 运行库。

## 3. 准备版面资源和自己的 DeepSeek 密钥

**模型和字体只需准备一次。** 已有资源时先跑第 4 步，不要重复下载。预检提示 `missing_or_corrupt` 后，只有同意联网下载和写缓存时，才执行下面相应的一条命令。BabelDOC 会准备 CPU 版面模型、字体、字符映射和分词表。按验证环境估算共约 **350 MB**，与 Python 依赖分开。上游使用 Hugging Face、ModelScope、GitHub 或分词资源服务器，具体流量依缺项而定。写入用户主目录的 `.cache/babeldoc`。若磁盘或网络有约束，先确认目标磁盘和当前连接；切到手机热点时暂停。

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -I -B -X utf8 -c "from babeldoc.assets.assets import warmup; warmup()"
```

```sh
# macOS / Linux
./.venv/bin/python -I -B -X utf8 -c "from babeldoc.assets.assets import warmup; warmup()"
```

**密钥由使用者自己配置。** 在 [DeepSeek 开放平台](https://platform.deepseek.com/) 获取自己的密钥并确认账户可用。Windows 可在开始菜单搜索「编辑账户的环境变量」，在**用户变量**中新建 `DEEPSEEK_API_KEY`，把值填入系统对话框。macOS/Linux 可让密钥管理器把同名变量传给启动 Codex 的进程；用 Bash 的读者也可在同一终端执行以下命令后启动 Codex，本次会话有效。

```bash
read -rsp 'DeepSeek API key: ' DEEPSEEK_API_KEY
printf '\n'
export DEEPSEEK_API_KEY
```

重新打开 Codex 使新环境变量生效。不要把密钥贴进聊天、写入源码或放进 ZIP。正式翻译会把选定的待译文本发送到 DeepSeek 并可能计费。请先确认论文允许这样处理。只做第 4 步的检查、或从现成译稿拼版，不会向 API 发送论文。

## 4. DeepSeek 离线检查

可以先对 Codex 说 **「用 `$paper-translator` 只检查环境，不翻译也不下载」**。也可以在 Skill 目录自行执行。

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -I -B -X utf8 paper.py check
```

```sh
# macOS / Linux
./.venv/bin/python -I -B -X utf8 paper.py check
```

看到 `engine` 为 `2.9.0`、`cpu` 和 `key_available` 为 `true`、`missing_or_corrupt` 为空，表示本地预检通过。若想同时核对页数，在 `check` 后加本地 PDF 的路径。预检不验证 API 余额或密钥有效期。未通过时不会自动安装依赖或补下载。

## 5. 开始使用

在 Codex 里附上 PDF，按需要选一句发送。可以另加「只翻译摘要」或「结果保存到我指定的文件夹」。

- **默认 DeepSeek**　`$paper-translator 帮我把这篇英文论文翻译成中文。`
- **当前 Codex**　`$paper-translator 用 Codex 翻译这篇论文，保留排版。`

不需要手工编辑 TSV 或运行命令。Codex 会按选定的方式生成草稿、校对图表并拼版。如果只安装了 PyMuPDF，请明确说「用 Codex」。

Codex 模式默认合并完全相同的文字，按页回填并复用字体。电脑若已有 BabelDOC 0.6.2 和对应的 DocLayout-YOLO 模型，就在本机 CPU 上识别复杂版面。若本机另有 Tesseract 的英文语言数据，Codex 可以批量定位不可选中的图表文字。可选环境变量 `PAPER_TRANSLATOR_TESSDATA` 指向已有的 `eng.traineddata` 所在目录。没有这些资源仍可用 PyMuPDF 处理文字，图表由 Codex 按原图复核。脚本不会为此下载模型，也不会自动转用付费翻译服务。

PDF 默认交付到原文旁的新文件夹，同名时建立新版本。临时稿默认放在原文旁的 `.paper-translator-work` 中。如果附件目录不可写，可以另选可写目录。翻译引擎可能在用户主目录的 `.cache/pdf2zh_next`、`.cache/babeldoc` 和 `.config/pdf2zh` 写入数据库和配置。不会把密钥写进分享包。

**已有译稿也能单独校对。** 附上原文和中文稿，说「用 `$paper-translator` 检查图表有没有中英叠印、漏译或断开的图注」。只做离线校对和拼版需要 PyMuPDF，无需密钥、版面模型或联网。可以跳过准备模型和密钥的步骤。

```text
python -I -B -X utf8 paper.py audit "原文.pdf" "中文稿.pdf" --out "新的校对目录"
```

新目录内的 `audit.json` 和左右对照预览只用于校对，不随成品交付。检查不会改写输入。拼版默认复查高风险页面，疑似叠字或多处图内英文未换时会先暂停。识别结果需要逐图核对，见[图表检查与修复](references/figure-review.md)。

**可选的高级设置。** 从任意目录都可以用 Python 调用该 Skill 的 `paper.py`。入口依次检查显式设置的 `PAPER_TRANSLATOR_PYTHON`、随 Skill 放置的 `.venv`、可选的本机配置、已激活的虚拟环境和命令行可用的 Python。命令为 `check`、`draft`、`codex`、`audit`、`finish`，各自的 `--help` 列出参数。`finish` 还需要已有的术语 CSV。

如需沿用自己的文献库，可在**整个 Skill 文件夹的上一级**另存 `.paper-translator.local.json`。可选字段为 `python`（解释器或虚拟环境）、`library_dir`（查找原文的目录）和 `work_root`（工作目录的上级），值可以是绝对路径，也可以相对于本机配置文件。库内原文的交付结果默认放在该库的上一级。一般使用不需要此文件，也不应把它发给别人。
