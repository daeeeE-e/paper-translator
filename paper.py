"""Portable entry point for the paper-translator Codex skill (standard library)."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
LOCAL_SETTINGS = ROOT.parent / ".paper-translator.local.json"
FLAGS = ["-I", "-B", "-X", "utf8"]

# Probe package metadata only. Importing the translation engine can initialize
# databases and model caches, which is inappropriate during discovery.
PROBE = r"""
import importlib.metadata as md, importlib.util as util, re, sys
try:
    ver = re.match(r"(\d+)\.(\d+)\.(\d+)", md.version("PyMuPDF"))
    ok = bool(ver) and tuple(map(int, ver.groups())) >= (1, 25, 1) and util.find_spec("pymupdf") is not None
    if sys.argv[1] not in ("audit", "finish", "codex"):
        ok = (ok and (3, 10) <= sys.version_info[:2] <= (3, 13)
              and md.version("pdf2zh-next") == "2.9.0" and md.version("babeldoc") == "0.6.2"
              and util.find_spec("onnxruntime") is not None)
except (md.PackageNotFoundError, ImportError, ValueError):
    ok = False
sys.exit(0 if ok else 1)
"""


def local_settings():
    if not LOCAL_SETTINGS.is_file():
        return {}
    try:
        data = json.loads(LOCAL_SETTINGS.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not set(data) <= {"python", "library_dir", "work_root"}:
            raise ValueError
        if not all(isinstance(v, str) and v.strip() for v in data.values()):
            raise ValueError
    except (OSError, ValueError):
        raise ValueError(f"请检查本机设置 {LOCAL_SETTINGS}，或移开它以恢复默认设置。") from None
    return {k: LOCAL_SETTINGS.parent / Path(v).expanduser() for k, v in data.items()}


def venv_python(directory):
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def usable_python(candidate, command):
    exe = Path(candidate).expanduser()
    if exe.is_dir():
        exe = venv_python(exe)
    # Keep the venv executable path. Resolving its symlink on Unix loses the venv.
    exe = exe.absolute()
    if not exe.is_file() or (os.name == "nt" and "windowsapps" in {p.lower() for p in exe.parts}):
        return None
    try:
        p = subprocess.run([str(exe), *FLAGS, "-c", PROBE, command], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return exe if p.returncode == 0 else None


def find_python(command, settings):
    override = os.environ.get("PAPER_TRANSLATOR_PYTHON")
    if override:
        exe = usable_python(override, command)
        if exe:
            return exe
        raise ValueError("PAPER_TRANSLATOR_PYTHON 指向的环境不可用。请修正或取消该变量，见 INSTALL.md。")
    candidates = [ROOT / ".venv", settings.get("python"), os.environ.get("VIRTUAL_ENV"),
                  os.environ.get("CONDA_PREFIX"), sys.executable, shutil.which("python3"),
                  shutil.which("python")]
    seen = set()
    for item in candidates:
        if not item:
            continue
        key = os.path.normcase(os.path.abspath(str(item)))
        if key not in seen:
            seen.add(key)
            exe = usable_python(item, command)
            if exe:
                return exe
    requirement = "PyMuPDF" if command in {"audit", "finish", "codex"} else "pdf2zh-next 2.9.0、BabelDOC 0.6.2 和 CPU 运行环境"
    raise ValueError(f"没有找到包含 {requirement} 的 Python。请按 INSTALL.md 准备环境，本次没有安装或下载。")


def source_path(value, settings):
    path = Path(value).expanduser()
    # Look up a bare filename only; respect explicit relative and absolute paths.
    if not os.path.dirname(str(value)) and len(path.parts) == 1 and settings.get("library_dir"):
        matches = {x.resolve() for x in (path, settings["library_dir"] / path) if x.is_file()}
        if len(matches) > 1:
            raise ValueError("当前目录与文献库有同名文件，请指定所需 PDF 的完整路径。")
        if matches:
            return matches.pop()
    return path.resolve()


def safe_name(name):
    if (not name.strip() or name in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name.endswith((" ", ".")) or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)", name, re.I)):
        raise ValueError("文献简称须能用作文件名，不含路径或保留名称。请用 --name 指定简称。")
    return name


def destination(source, name, settings):
    base = source.parent
    library = settings.get("library_dir")
    if library and (source.parent == library.resolve() or library.resolve() in source.parents):
        base = library.resolve().parent
    result = base / name
    version = 1
    while os.path.lexists(result):
        version += 1
        result = base / f"{name}-v{version}"
    return result


def main():
    parser = argparse.ArgumentParser(description="英文论文 PDF 中文翻译与 A3 双语交付")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="离线检查环境、资源和可选的 PDF")
    check.add_argument("source", nargs="?")
    draft = sub.add_parser("draft", help="使用 DeepSeek 生成待校对译稿，会联网")
    draft.add_argument("source")
    draft.add_argument("--work", type=Path, help="尚未存在的工作目录")
    local = sub.add_parser("codex", help="由当前 Codex 对话翻译，脚本在本地提取或回填 PDF")
    local.add_argument("source")
    local.add_argument("--work", type=Path, required=True, help="提取时用新目录，回填时用同一目录")
    local.add_argument("--render", type=Path, help="回填对话已翻译的文本，另存为新 PDF")
    local.add_argument("--fonts", type=Path, help="可选的本地 SourceHan 字体目录")
    local.add_argument("--layout", choices=("auto","babeldoc","basic"), default="auto",
                       help="提取时按需识别、强制所有页使用 BabelDOC，或沿用基础方式")
    local.add_argument("--ocr", choices=("auto","off"), default="auto",
                       help="提取时仅使用已有的本地英文 OCR 识别图内文字，可关闭")
    local.add_argument("--review", type=Path, help="与 --render 配合，一次生成译稿、校对清单和预览")
    audit = sub.add_parser("audit", help="离线比对原文与译稿的图表、重叠文字和图注")
    audit.add_argument("source")
    audit.add_argument("chinese", type=Path)
    audit.add_argument("--out", type=Path, help="另建目录保存 audit.json 和逐页图表对照预览")
    finish = sub.add_parser("finish", help="离线从已校对中文 PDF 和术语 CSV 生成交付件")
    finish.add_argument("source")
    finish.add_argument("chinese", type=Path)
    finish.add_argument("glossary", type=Path)
    finish.add_argument("--name")
    finish.add_argument("--out", type=Path, help="尚未存在的交付目录，默认在原文附近")
    finish.add_argument("--previews", type=Path, help="可选的新预览目录")
    finish.add_argument("--reviewed-pages", help="仅列出已目视确认误报的拦截页，用英文逗号分隔")
    args = parser.parse_args()
    try:
        settings = local_settings()
        source = source_path(args.source, settings) if args.source else None
        if source is not None and (not source.is_file() or source.suffix.lower() != ".pdf"):
            raise ValueError(f"没有找到可用的本地 PDF：{source}")
        exe = find_python(args.command, settings)
        if args.command == "codex":
            call = [ROOT / "scripts" / "codex_mode.py", source, "--work", args.work]
            if args.render:
                call.extend(["--render", args.render])
            if args.fonts:
                call.extend(["--fonts", args.fonts])
            if args.layout!="auto":
                call.extend(["--layout",args.layout])
            if args.ocr!="auto":
                call.extend(["--ocr",args.ocr])
            if args.review:
                call.extend(["--review",args.review])
        elif args.command == "audit":
            call = [ROOT / "scripts" / "audit.py", source, args.chinese]
            if args.out:
                call.extend(["--out", args.out])
        elif args.command == "finish":
            name = safe_name(args.name if args.name is not None else source.stem)
            out = args.out or destination(source, name, settings)
            call = [ROOT / "scripts" / "finish.py", source, args.chinese, args.glossary,
                    "--name", name, "--out", out]
            if args.previews:
                call.extend(["--previews", args.previews])
            if args.reviewed_pages is not None:
                call.extend(["--reviewed-pages", args.reviewed_pages])
        else:
            call = [ROOT / "scripts" / "translate.py"]
            if source:
                call.append(source)
            if args.command == "draft":
                work = args.work or (settings.get("work_root", source.parent / ".paper-translator-work")
                                     / ("paper-" + uuid4().hex))
                call.extend(["--run", work])
        return subprocess.run([str(exe), *FLAGS, *map(str, call)]).returncode
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
