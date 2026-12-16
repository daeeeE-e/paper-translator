"""Pair the reviewed Chinese PDF with its original, then verify and publish a new folder."""
import argparse
import csv
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz

# The launcher uses isolated Python (-I), which omits the script directory.
if __package__:
    from .audit import HAN, review, save_report, save_preview
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from audit import HAN, review, save_report, save_preview

A4_WIDTH = 210 * 72 / 25.4
A4_HEIGHT = 297 * 72 / 25.4
LEFT = fitz.Rect(0, 0, A4_WIDTH, A4_HEIGHT)
RIGHT = fitz.Rect(A4_WIDTH, 0, 2 * A4_WIDTH, A4_HEIGHT)


def count_terms(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        table = csv.DictReader(stream)
        if not {"source", "target"}.issubset(table.fieldnames or []):
            raise ValueError("术语表需要 source 和 target 两列。")
        count = 0
        for row in table:
            if not (row["source"] or "").strip() or not (row["target"] or "").strip():
                raise ValueError(f"第 {table.line_num} 行术语缺少原文或译文。")
            count += 1
    if not count:
        raise ValueError("术语表为空。")
    return count


def impose(original, chinese, destination):
    counts = []
    with fitz.open(original) as en, fitz.open(chinese) as zh, fitz.open() as dual:
        for doc in (en, zh):
            if not doc.is_pdf or doc.needs_pass or not len(doc):
                raise ValueError("需要两份可读取、已解锁的 PDF。")
        if len(en) != len(zh):
            raise ValueError(f"原文 {len(en)} 页，译文 {len(zh)} 页，请先对齐页码。")
        for index in range(len(en)):
            sheet = dual.new_page(width=2 * A4_WIDTH, height=A4_HEIGHT)
            pair = []
            for doc, half in ((en, LEFT), (zh, RIGHT)):
                page = doc[index]
                if page.rotation:
                    page.remove_rotation()
                pair.append(len(HAN.findall(page.get_text())))
                if page.get_contents():
                    sheet.show_pdf_page(half, doc, index, keep_proportion=True)
            counts.append(pair)

        if not any(pair[1] for pair in counts):
            raise ValueError("整份译稿未检出汉字，请检查是否选错文件或缺少文本层。")
        dual.save(destination, deflate=True, garbage=3)
    return counts


def verify(path, counts, previews, review_pages):
    with fitz.open(path) as doc:
        if len(doc) != len(counts):
            raise ValueError("双语版页数不符。")
        for index, sheet in enumerate(doc):
            if abs(sheet.rect.width - 2 * A4_WIDTH) > .1 or abs(sheet.rect.height - A4_HEIGHT) > .1:
                raise ValueError(f"第 {index + 1} 页尺寸不符。")
            right_text = sheet.get_text(clip=RIGHT)
            if counts[index][1] and not HAN.search(right_text):
                raise ValueError(f"第 {index + 1} 页右侧未检出原译稿中的汉字。")
            if previews and (index in {0, len(doc) // 2, len(doc) - 1}
                             or index + 1 in review_pages):
                save_preview(sheet.get_pixmap(dpi=110, alpha=False), previews / f"p{index + 1}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("chinese", type=Path)
    parser.add_argument("glossary", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="新的交付目录")
    parser.add_argument("--name", help="文献简称，默认使用原文件名")
    parser.add_argument("--previews", type=Path, help="另存首、中、末页和图表页预览的新工作目录")
    parser.add_argument("--reviewed-pages", help="已目视确认误报的拦截页，英文逗号分隔")
    args = parser.parse_args()
    name = args.name or args.source.stem
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((" ", ".")):
        parser.error("简称须为 Windows 文件名，不含路径。")
    dest = args.out.resolve()
    if dest.exists():
        parser.error("交付目录已存在，请使用新目录。")
    if args.source.samefile(args.chinese):
        parser.error("请分别指定原文和校对后的中文 PDF。")
    acknowledged = set()
    if args.reviewed_pages is not None:
        if not re.fullmatch(r"[1-9][0-9]*(?:,[1-9][0-9]*)*", args.reviewed_pages):
            parser.error("--reviewed-pages 只接受英文逗号分隔的正整数页码。")
        acknowledged = set(map(int, args.reviewed_pages.split(",")))
    terms = count_terms(args.glossary)
    if args.previews:
        preview_root = args.previews.resolve()
        if preview_root.is_relative_to(dest) or dest.is_relative_to(preview_root):
            parser.error("预览和交付目录请分开保存，不要相互嵌套。")
        if args.previews.exists():
            parser.error("预览目录已存在，请使用新目录。")

    # Stage on the destination volume. Windows rename refuses an existing target.
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".paper-") as tmp:
        stage = Path(tmp) / "files"
        stage.mkdir()
        mono = stage / f"{name}_纯中文保持排版.pdf"
        dual = stage / f"{name}_左右双语对照.pdf"
        shutil.copyfile(args.chinese, mono)
        shutil.copyfile(args.glossary, stage / f"{name}_术语表.csv")
        report = review(args.source, mono)
        blocked = set(report["blocked_pages"])
        if acknowledged - blocked:
            parser.error(f"复核页不在本次拦截列表内：{sorted(acknowledged - blocked)}。")
        if blocked - acknowledged:
            parser.error(f"疑似中英叠印或多个图内英文标签未替换，页码 {sorted(blocked - acknowledged)}。"
                         "未生成交付件。请用 audit --out 查看原译对照，修复后再拼版。"
                         "仅对已目视核实的误报使用 --reviewed-pages。")
        counts = impose(args.source, mono, dual)
        if args.previews:
            args.previews.mkdir(parents=True, exist_ok=False)
            save_report(report, args.previews)
        verify(dual, counts, args.previews, set(report["review_pages"]))
        stage.rename(dest)

    print(json.dumps({
        "output": str(dest), "pages": len(counts), "terms": terms,
        "han_per_page_original_chinese": counts,
        "review_zero_han": [i for i, pair in enumerate(counts, 1) if not pair[1]],
        "review_pages": report["review_pages"], "findings_by_type": report["findings_by_type"],
        "reviewed_exceptions": sorted(acknowledged),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
