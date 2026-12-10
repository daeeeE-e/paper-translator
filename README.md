# paper-translator

在 Codex 里把英文论文 PDF 翻译成简体中文。版面识别在本机 CPU 上完成，DeepSeek 负责术语提取和文本翻译。每篇论文可交付一份保留排版的中文 PDF、一份左英文右中文的横向 A3 双语 PDF，以及一份中英术语表 CSV。

## 安装

[打开中文安装说明](INSTALL.md)，里面有 Windows、macOS 和 Linux 的环境配置步骤。已经在使用 Codex 的读者也可以把下面这句话发给它。

> 请从 https://github.com/daeeeE-e/paper-translator 安装 paper-translator。仓库根目录就是 Skill 目录。安装后先做离线环境检查，缺少依赖或模型时告诉我需要下载什么、多大、保存在哪里，再等我确认。

手动安装可以先[下载源码 ZIP](https://github.com/daeeeE-e/paper-translator/archive/refs/heads/main.zip)。解压后，把包含 `SKILL.md` 的 `paper-translator-main` 文件夹改名为 `paper-translator`，再按安装说明放入 Codex 的 Skills 目录。

## 使用

配置好自己的 `DEEPSEEK_API_KEY` 后，把英文论文 PDF 附到 Codex 聊天中，再发送下面这句话。

```text
$paper-translator 帮我把这篇英文论文翻译成中文。
```

正式翻译会把待译文本发送给 DeepSeek，可能产生 API 费用。离线环境检查和已有中文稿的双语拼版都不会调用翻译 API。仓库不包含 API 密钥、论文、运行环境或模型。
