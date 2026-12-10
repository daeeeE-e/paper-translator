"""Read-only preflight by default. --run creates a new translation draft directory."""
import argparse
import hashlib
import json
import logging
import os
import sys
from importlib.metadata import version
from pathlib import Path

import pymupdf


def deepseek_key():
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key or sys.platform != "win32":
        return key

    # Codex may have started before the user set the Windows environment variable.
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as user:
            value, _ = winreg.QueryValueEx(user, "DEEPSEEK_API_KEY")
            return value.strip() if isinstance(value, str) else ""
    except OSError:
        return ""


def check_assets(root):
    # Import only the local manifest. The normal CLI warmup downloads missing assets.
    from babeldoc.assets import embedding_assets_metadata as assets

    expected = {
        "models/doclayout_yolo_docstructbench_imgsz1024.onnx":
            assets.DOCLAYOUT_YOLO_DOCSTRUCTBENCH_IMGSZ1024ONNX_SHA3_256,
    }
    for folder, entries in (("fonts", assets.EMBEDDING_FONT_METADATA),
                            ("cmap", assets.CMAP_METADATA)):
        for name, info in entries.items():
            expected[f"{folder}/{name}"] = info["sha3_256"]
    for name, digest in assets.TIKTOKEN_CACHES.items():
        expected[f"tiktoken/{name}"] = digest

    missing = []
    for name, digest in expected.items():
        path = root / name
        if not path.is_file():
            missing.append(name)
            continue
        # Python 3.10 has no hashlib.file_digest. Stream large model/font files.
        hash_ = hashlib.sha3_256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(2**20), b""):
                hash_.update(block)
        if hash_.hexdigest() != digest:
            missing.append(name)
    return len(expected), missing


def check_source(source):
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise ValueError("请提供已保存到本机的 PDF 文件。")
    with pymupdf.open(source) as doc:
        if not doc.is_pdf or doc.needs_pass or not doc.page_count:
            raise ValueError("需要可读取、已解锁且有内容的 PDF。")
        return doc.page_count


def build_config(source, work, key):
    # The translation engine initializes its own databases at import time.
    # Keep these imports entirely out of the read-only preflight.
    import pdf2zh_next as engine

    settings = engine.SettingsModel(
        translate_engine_settings=engine.DeepSeekSettings(deepseek_api_key=key),
        translation=engine.TranslationSettings(
            lang_in="en", lang_out="zh-CN", output=str(work),
            qps=5, term_qps=5, no_auto_extract_glossary=False,
            save_auto_extracted_glossary=True, ignore_cache=True,
        ),
        pdf=engine.PDFSettings(watermark_output_mode="no_watermark", no_dual=True),
    )
    settings.validate_settings()
    config = engine.create_babeldoc_config(settings, source)
    session = config.doc_layout_model.model
    # On macOS a CPU wheel can also advertise CoreML. Select CPU before inference.
    if session.get_providers() != ["CPUExecutionProvider"]:
        session.set_providers(["CPUExecutionProvider"])
    providers = session.get_providers()
    if providers != ["CPUExecutionProvider"]:
        raise RuntimeError(f"版面识别设备与本机 CPU 设置不符，检测到 {providers}")
    print(f"版面识别 {providers[0]}", flush=True)
    config.save_auto_extracted_glossary = True
    return config


def run(source, work, key):
    work.mkdir(parents=True, exist_ok=False)
    print(f"工作目录 {work}", flush=True)
    # Keep engine temporary files within this job, including for long PDFs.
    os.environ["TEMP"] = os.environ["TMP"] = os.environ["TMPDIR"] = str(work)
    logging.disable(logging.CRITICAL)
    config = build_config(source, work, key)
    from babeldoc.format.pdf.high_level import translate

    print(f"DeepSeek / {config.translator.model} · en → zh-CN · QPS 5", flush=True)
    result = translate(config)
    if not result or not result.mono_pdf_path or not Path(result.mono_pdf_path).is_file():
        raise RuntimeError("缺少中文译稿。")
    mono = Path(result.mono_pdf_path)
    print(f"待校对译稿 {mono}")
    if check_source(mono) != check_source(source):
        raise RuntimeError("译稿页数与原文不符。")
    terms = result.auto_extracted_glossary_path
    if not terms or not Path(terms).is_file():
        raise RuntimeError("引擎未生成术语表。请检查提取结果并补齐后再交付。")
    print(f"待核对术语表 {terms}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, help="英文论文 PDF")
    parser.add_argument("--run", metavar="NEW_DIR", type=Path,
                        help="调用 DeepSeek，在新的工作目录生成待校对译稿")
    args = parser.parse_args()
    if args.run and not args.source:
        parser.error("--run 需要原文路径")
    if args.run and args.run.exists():
        parser.error("工作目录已存在，请选新目录，以免覆盖旧稿。")
    if version("pdf2zh-next") != "2.9.0" or version("babeldoc") != "0.6.2":
        parser.error("当前流程使用 pdf2zh_next 2.9.0 和 BabelDOC 0.6.2。请见 INSTALL.md。")
    try:
        import onnxruntime
    except (ImportError, OSError):
        parser.error("ONNX Runtime 无法加载。请核对 Python 架构和系统运行库，见 INSTALL.md。")
    asset_dir = Path.home() / ".cache" / "babeldoc"
    total, invalid = check_assets(asset_dir)
    key = deepseek_key()
    status = {
        "python": sys.executable,
        "engine": version("pdf2zh-next"),
        "babeldoc": version("babeldoc"),
        "cpu": "CPUExecutionProvider" in onnxruntime.get_available_providers(),
        "key_available": bool(key),
        "asset_dir": str(asset_dir),
        "assets_checked": total,
        "missing_or_corrupt": invalid,
        "pages": check_source(args.source) if args.source else None,
    }
    print(json.dumps(status, ensure_ascii=False), flush=True)
    if invalid or not status["cpu"] or not key:
        raise SystemExit("预检未通过，请核对上面列出的资源、CPU 环境和密钥状态。")
    if args.run:
        try:
            run(args.source.resolve(), args.run.resolve(), key)
        except Exception as exc:
            # Never emit config dumps, full API responses or a credential in logs.
            status_code = getattr(exc, "status_code", None)
            detail = f"HTTP {status_code}" if isinstance(status_code, int) else ""
            if isinstance(exc, RuntimeError):
                detail = str(exc).replace(key, "[redacted]")[:300]
            raise SystemExit(f"翻译中断，{type(exc).__name__}。{detail}") from None


if __name__ == "__main__":
    main()
