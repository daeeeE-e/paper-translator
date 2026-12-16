"""Offline visual review of a source PDF and a layout-preserving translation."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import struct
import zlib

import pymupdf as fitz

HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
CAPTION = re.compile(
    r"^\s*(figure|fig\.?|tab\.?|table|chart|scheme|图|表)\s*"
    r"([a-z]?\d+(?:[.-]\d+)*|[IVX]+)(?=\s*[:：、．]|[.)]\s+\S|\s*$)", re.I)
LABEL = re.compile(r"(?:[A-Z]?[a-z]{2,}|[Nn]o)")
DASHES = str.maketrans("‐‑‒–—−", "------")
WORD = re.compile(r"[a-zA-Z0-9]+(?:[-_][a-zA-Z0-9]+)*")
# One byte per pixel. Pack the thresholded bytes into integers to compare
# foreground masks without a dependency on Pillow, NumPy or an OCR engine.
DARK = bytes(int(i < 156) for i in range(256))


def clean(text):
    return re.sub(r"[\x00-\x1f\ufffd]", " ", text).translate(DASHES).strip()


def as_box(r):
    return [round(x, 1) for x in r]


def coverage(a, b):
    # Rect.get_area() isn't available on all supported MuPDF builds.
    dx = min(a.x1, b.x1) - max(a.x0, b.x0)
    dy = min(a.y1, b.y1) - max(a.y0, b.y0)
    if dx <= 0 or dy <= 0:
        return 0
    return dx * dy / min(a.width * a.height, b.width * b.height)


def bands(r):
    return range(int(r.y0 // 16), int(r.y1 // 16) + 1)


def grouped(words):
    result = defaultdict(list)
    for r, text in words:
        for y in bands(r):
            result[y].append((r, text))
    return result


def nearby(r, groups):
    for y in bands(r):
        for other, text in groups.get(y, ()):
            if coverage(r, other) >= .38:
                yield other, text


def word_boxes(page):
    for w in page.get_text("words"):
        r = fitz.Rect(w[:4]) & page.rect
        if not r.is_empty:
            yield r, clean(w[4])


def layout(page):
    lines = []
    data = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
    for block in data["blocks"]:
        for line in block.get("lines", ()):
            text = clean("".join(span["text"] for span in line["spans"]))
            if text:
                lines.append((fitz.Rect(line["bbox"]), text))
    graphics, areas = set(), []
    rules = 0
    small_paths = 0
    for kind, box, *_ in page.get_bboxlog():
        r = fitz.Rect(box) & page.rect
        if r.is_empty:
            continue
        if kind in {"fill-image", "fill-shade"}:
            graphics.add("image")
            areas.append((r, "image"))
        elif kind in {"fill-path", "stroke-path"}:
            if min(r.width, r.height) >= 1.2:
                small_paths += 1
            if min(r.width, r.height) >= 2 and max(r.width, r.height) >= 10:
                graphics.add("drawing")
                areas.append((r, "drawing"))
            elif r.width >= 36:
                rules += 1
    if rules >= 2:
        graphics.add("rules")
    if small_paths >= 4:
        graphics.add("drawing")
    captions = []
    for box, text in lines:
        match = CAPTION.match(text)
        if match:
            captions.append((box, text, match[0].strip()))
    return lines, graphics, captions, areas


class Raster:
    def __init__(self, page, zoom):
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY,
                              alpha=False, annots=False)
        self.stride = pix.stride
        self.bounds = fitz.IRect(0, 0, pix.width, pix.height)
        self.pixels = pix.samples.translate(DARK)
        self.zoom = zoom
        self.matrix = fitz.Matrix(zoom, zoom)

    def region(self, box):
        return (box * self.matrix).irect & self.bounds

    def ink(self, box):
        return self.crop(self.region(box))

    def crop(self,r):
        return b"".join(self.pixels[i*self.stride+r.x0:i*self.stride+r.x1]
                        for i in range(r.y0, r.y1))


def bitcount(v):
    return v.bit_count() if hasattr(v, "bit_count") else bin(v).count("1")


def compare_ink(left, right, rect):
    """How much old ink is still present, and how much new ink was added?"""
    lbox = left.region(rect)
    rbox = lbox if left.bounds == right.bounds and left.zoom == right.zoom else right.region(rect)
    a, b = left.crop(lbox), right.crop(rbox)
    n = a.count(1)
    if len(a) != len(b) or lbox.width != rbox.width:
        return 0, 0
    if n > len(a)*.65:
        inverse = bytes.maketrans(b"\x00\x01", b"\x01\x00")
        a, b = a.translate(inverse), b.translate(inverse)
        n = len(a) - n
    if n < 14:
        return 0, 0
    common = bitcount(int.from_bytes(a, "big") & int.from_bytes(b, "big"))
    return common/n, (b.count(1)-common)/n


def stroke_pattern(raster, box):
    """Text-like alternating strokes, not a plain background, rule or single curve."""
    ink = raster.ink(box)
    r = raster.region(box)
    if min(r.width, r.height) < 6:
        return False
    if r.width >= r.height:
        scans = (ink[i:i+r.width] for i in range(0, len(ink), r.width))
    else:
        scans = (ink[i::r.width] for i in range(r.width))
    return sum(line.count(b"\x00\x01") >= 3 for line in scans) >= min(r.width, r.height)*.23


def inspect_page(source, chinese):
    en_lines, gs, cs, areas = layout(source)
    zh_lines, gt, ct, _ = layout(chinese)
    zh_words = list(word_boxes(chinese))
    han = grouped((r, t) for r, t in zh_words if HAN.search(t))
    art = grouped(areas)
    captions = [v[2] for v in cs or ct]
    kinds = gs | gt
    findings, retained_labels = {}, set()

    def note(key, r, text, **details):
        item = findings.setdefault(key, {"count": 0, "examples": []})
        item["count"] += 1
        if key == "unchanged":
            retained_labels.add(text.lower())
            item["distinct"] = len(retained_labels)
        if len(item["examples"]) < 8:
            item["examples"].append({"bbox": as_box(r), "text": text[:72], **details})

    table = "rules" in gs or any(re.match(r"(?:tab|表)", c, re.I) for c in captions)
    vocab = {word for _, line in en_lines for word in WORD.findall(line)}
    for r, line in zh_lines:
        # A single remaining English cell is easy to miss among translated rows.
        if table and LABEL.fullmatch(line) and line in vocab:
            note("table_cell", r, line)
    for r, line, _ in ct:
        for rr, extra in zh_lines:
            if abs(rr.y1-r.y1) > max(2, .5*r.height) or rr.x0-r.x1 < r.height:
                continue
            tail = extra.strip(" .。,:：")
            if re.fullmatch(r"[a-z]{2,}", tail):
                for head in WORD.findall(line):
                    if head + tail in vocab:
                        note("split_caption", r | rr, head + " … " + tail)

    similar_size = (abs(source.rect.width-chinese.rect.width) < .6 and
                    abs(source.rect.height-chinese.rect.height) < .6)
    if similar_size:
        # Bound memory on large pages. These conservative pixel thresholds
        # prioritize review of collisions, never removal of the artwork.
        zoom = min(3, 2600/max(source.rect.width, source.rect.height))
        a = b = None
        latin = grouped((r, t) for r, t in zh_words if re.search("[A-Za-z]{3}", t))
        src_words = list(word_boxes(source))
        for r, text in src_words:
            word = text.strip(" :;,()[]!?\"'“”’‘.。")
            if (not re.search("[a-zA-Z]{3}", word) or r.width*r.height > 4500
                    or HAN.search(word) or any(c in text for c in "<>{}_")):
                continue
            touches = next(nearby(r, han), None)
            if not kinds and not captions and not (touches and next(nearby(r, latin), None)):
                continue
            label = LABEL.fullmatch(word) and next(nearby(r, art), None)
            if not touches and not label:
                continue
            if a is None:
                a, b = Raster(source, zoom), Raster(chinese, zoom)
            kept, added = compare_ink(a, b, r)
            if kept >= .93 and added >= .14 and touches:
                note("overprint", r, word, retained=round(kept, 3), added=round(added, 3))
            elif kept >= .98 and added <= .035 and label:
                note("unchanged", r, word)
        # Flattened labels and outlined glyphs can have no extractable text at
        # all. Look backwards from the new Chinese line into the source pixels.
        if {"image", "drawing"} & gs:
            source_text = grouped(src_words)
            for r, text in zh_words:
                if (len(HAN.findall(text)) < 2 or r.width*r.height > 4500
                        or next(nearby(r, source_text), None)):
                    continue
                if a is None:
                    a, b = Raster(source, zoom), Raster(chinese, zoom)
                kept, added = compare_ink(a, b, r)
                if kept >= .97 and added >= .18 and stroke_pattern(a, r):
                    note("underlay", r, text, retained=round(kept, 3), added=round(added, 3))
    else:
        note("geometry", chinese.rect, "原译页面尺寸不一致，未做像素比对")
    if kinds or captions or findings:
        return {"captions": captions, "graphics": sorted(kinds), "findings": findings}


def save_preview(pix, path):
    """Lossless RGB preview. Avoid high compression on disposable review sheets."""
    if pix.n != 3 or pix.alpha or pix.stride != pix.width*3:
        pix.save(path)
        return
    def chunk(tag, payload):
        return (struct.pack(">I",len(payload)) + tag + payload
                + struct.pack(">I",zlib.crc32(payload,zlib.crc32(tag))))
    header = struct.pack(">IIBBBBB",pix.width,pix.height,8,2,0,0,0)
    dots = struct.pack(">IIB",round(pix.xres/.0254),round(pix.yres/.0254),1)
    # Each PNG scanline begins with the filter type (zero = original bytes).
    src = pix.samples_mv
    raw = bytearray((pix.stride+1)*pix.height)
    for y in range(pix.height):
        start = y*pix.stride
        raw[start+y+1:start+y+1+pix.stride] = src[start:start+pix.stride]
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", header)+chunk(b"pHYs", dots)
                     +chunk(b"IDAT",zlib.compress(raw,1))+chunk(b"IEND",b""))


def make_sheet(left, right, number, directory):
    """Render the full page pair even if the graphic is a scan or has no text."""
    with fitz.open() as pair:
        w = left.rect.width + 8 + right.rect.width
        h = max(left.rect.height, right.rect.height)
        sheet = pair.new_page(width=w, height=h)
        for page, x in ((left, 0), (right, left.rect.width + 8)):
            if page.get_contents():
                sheet.show_pdf_page(page.rect + (x, 0, x, 0), page.parent, page.number)
        zoom = min(2.2, 3200/max(w, h))
        save_preview(sheet.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False),
                     directory / f"p{number}.png")


def review(source, chinese, directory=None):
    """No downloads, API calls, input edits or assumptions about figure XObject names."""
    with fitz.open(source) as en, fitz.open(chinese) as zh:
        if not all(doc.is_pdf and not doc.needs_pass and len(doc) for doc in (en, zh)):
            raise ValueError("需要两份可读取、已解锁的 PDF。")
        if len(en) != len(zh):
            raise ValueError(f"原文 {len(en)} 页，译文 {len(zh)} 页，请先对齐页码。")
        if directory:
            directory.mkdir(parents=True, exist_ok=False)
        rows, counts = [], []
        flagged = defaultdict(list)
        for number, (left, right) in enumerate(zip(en, zh), 1):
            for p in (left, right):
                if p.rotation:
                    p.remove_rotation()
            counts.append([len(HAN.findall(p.get_text())) for p in (left, right)])
            row = inspect_page(left, right)
            if row is None and counts[-1][1]:
                continue
            if row is None:
                row = {"captions": [], "graphics": [], "findings": {}}
            if not counts[-1][1]:
                row["graphics"].append("no_han")
            for key in row["findings"]:
                flagged[key].append(number)
            rows.append({"page": number, **row})
            if directory:
                make_sheet(left, right, number, directory)
    # One strong collision warrants inspection. Require several distinct English
    # labels for an otherwise unchanged figure, to spare isolated names.
    blocked = set(flagged.get("overprint", [])) | set(flagged.get("underlay", []))
    for row in rows:
        if row["findings"].get("unchanged", {}).get("distinct", 0) >= 3:
            blocked.add(row["page"])
    report = {"pages": len(counts), "han_per_page_original_chinese": counts,
              "blocked_pages": sorted(blocked),
              "review_pages": [row["page"] for row in rows],
              "findings_by_type": dict(flagged), "details": rows}
    if directory:
        save_report(report, directory)
    return report


def save_report(report, directory):
    (directory / "audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("chinese", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.source.samefile(args.chinese):
            raise ValueError("原文、译稿不能为同一个文件。")
        report = review(args.source, args.chinese, args.out)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if args.out:
        report.pop("details")
        report["report"] = str((args.out / "audit.json").resolve())
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
