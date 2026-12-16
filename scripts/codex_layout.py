"""Local layout planning, short translation queues and conservative box fitting.

Only the CPU layout component of BabelDOC is used here. Never call the CLI,
asset manager, remote translation engines or an OCR download helper.
"""
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import re
import time

import pymupdf as fitz


IDENTIFIER = re.compile(
    r"(?:https?://[^\s]+|(?:doi:\s*)?10\.\d{4,9}/\S+|"
    r"[^\s@]+@[^\s@]+\.[^\s@]+|(?:arXiv:\s*)?\d{4}\.\d{4,5}(?:v\d+)?)", re.I)
GRAPHICS = {"figure", "table", "scan", "image", "graphics"}
ASSET = "doclayout_yolo_docstructbench_imgsz1024.onnx"


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1,
                               allow_nan=False) + "\n", encoding="utf-8")


def queue(items):
    """Only share byte-for-byte equal extracted strings. Per-ID overrides always win."""
    first, aliases, keep, requests = {}, {}, [], []
    for it in items:
        key, text = it["id"], it["src"]
        if IDENTIFIER.fullmatch(text):
            keep.append(key)
        elif text in first:
            aliases[key] = first[text]
        else:
            first[text] = key
            requests.append((key, text))
    return requests, aliases, keep


def write_requests(work, items, compact):
    if compact:
        requests, aliases, keep = queue(items)
    else:
        requests = [(it["id"], it["src"]) for it in items]
        aliases, keep = {}, []
    (work / "translate.tsv").write_text(
        "".join(f"{k}\t{v}\n" for k, v in requests), encoding="utf-8")
    save(work / "repeats.json", {"same_as": aliases, "keep": keep})
    return {"to_translate": len(requests), "repeated": len(aliases), "links": len(keep)}


def expand(items, rows):
    _, aliases, keep = queue(items)
    for key in keep:
        rows.setdefault(key, "=")
    for key, first in aliases.items():
        if key not in rows and first in rows:
            rows[key] = rows[first]


def load_detector():
    """Open exactly the already-installed, hash-checked model. No from_pretrained()."""
    root = Path.home() / ".cache" / "babeldoc"
    model = root / "models" / ASSET
    if not model.is_file():
        raise ValueError("本机没有 BabelDOC 版面模型")
    # BabelDOC imports its cache path on module load. Do not initialize a cache.
    if not (root / "tiktoken").is_dir():
        raise ValueError("本机未准备 BabelDOC 资源目录")
    if importlib.metadata.version("babeldoc") != "0.6.2":
        raise ValueError("版面识别适配 BabelDOC 0.6.2")
    from babeldoc.assets.embedding_assets_metadata import (
        DOCLAYOUT_YOLO_DOCSTRUCTBENCH_IMGSZ1024ONNX_SHA3_256 as expected)
    check = hashlib.sha3_256()
    with model.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            check.update(chunk)
    if check.hexdigest() != expected:
        raise ValueError("BabelDOC 版面模型校验失败")
    import numpy as np
    import onnxruntime as ort
    if "CPUExecutionProvider" not in ort.get_available_providers():
        raise ValueError("缺少 ONNX 的 CPU 执行提供程序")
    from babeldoc.docvision.doclayout import OnnxModel
    net = OnnxModel(str(model))
    if net.model.get_providers() != ["CPUExecutionProvider"]:
        net.model.set_providers(["CPUExecutionProvider"])
    if net.model.get_providers() != ["CPUExecutionProvider"]:
        raise ValueError("无法限定为 CPU 识别")

    def detect(page):
        factor = min(1, 1400 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(factor,factor),alpha=False,annots=False)
        image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        pred = net.predict(image[:, :, ::-1])[0]
        regions = []
        for b in pred.boxes:
            if float(b.conf) < .38:
                continue
            box = fitz.Rect([float(v)/factor for v in b.xyxy]) & page.rect
            kind = pred.names[int(b.cls)]
            if box.is_empty or box.width < 3 or box.height < 3:
                continue
            if kind in GRAPHICS and any(t["kind"] in GRAPHICS and
                    overlap(box, fitz.Rect(t["bbox"])) > .86 for t in regions):
                continue
            regions.append({"kind":kind, "bbox":coords(box), "confidence":round(float(b.conf), 3)})
        return regions
    return detect


def coords(rect):
    return [round(float(n), 3) for n in rect]


def overlap(a, b):
    return (a & b).get_area() / max(.01, min(a.get_area(), b.get_area()))


def features(page):
    # Raster logos, borders and page furniture alone do not warrant running YOLO.
    art, rules, images, paths = [], 0, [], 0
    for kind, box, *_ in page.get_bboxlog():
        if kind not in {"fill-image", "stroke-path", "fill-path", "fill-shade"}:
            continue
        r = fitz.Rect(box) & page.rect
        if r.is_empty:
            continue
        if kind == "fill-image" and r.get_area() > page.rect.get_area() * .012:
            images.append(r)
        elif r.width > 60 and r.height <= 2.2:
            rules += 1
        elif kind == "fill-path" and min(r.width, r.height) > .35:
            paths += 1
        art.append((kind, r))
    # Dots, scatter points, rectangles and straight rules cause many spurious
    # OCR guesses. Outlined letters usually contain several path segments.
    glyphs = []
    if paths >= 4:
        for path in page.get_cdrawings():
            if path["type"]!="f" or len(path["items"])<7:
                continue
            if len(path["items"])<=42 and path.get("fill") and max(path["fill"])>=.63:
                continue
            r=fitz.Rect(path["rect"])
            if min(r.width,r.height)>.45 and min(r.width,r.height)<65:
                glyphs.append(r)
    return (bool(images) or rules >= 6 or paths >= 45 or len(glyphs)>=4), images, glyphs


def plan(work, data, doc, mode, ocr):
    """Plan once before rendering. Save coordinates, never a serialized Python object."""
    started = time.perf_counter()
    pages, hints = {}, {}
    pending = set()
    warnings = []
    for pn, page in enumerate(doc, 1):
        hints[pn] = features(page)
        complex_page = hints[pn][0]
        if mode == "babeldoc" or complex_page and pn not in data["no_editable_text"]:
            pending.add(pn)
    detector = None
    if pending:
        try:
            detector = load_detector()
        except Exception as exc:
            if mode == "babeldoc":
                raise ValueError(f"BabelDOC 版面识别不可用。{exc}。未下载资源。") from None
            warnings.append(f"未启用本机版面模型，沿用原文坐标。{exc}")
    used = []
    needs_ocr = {}
    for pn, page in enumerate(doc, 1):
        complex_page, images, glyphs = hints[pn]
        regions = []
        if pn in pending and detector:
            try:
                regions = detector(page)
                used.append(pn)
            except Exception as exc:
                if mode == "babeldoc":
                    raise ValueError(f"BabelDOC 识别第 {pn} 页失败：{type(exc).__name__}") from None
                warnings.append(f"第 {pn} 页沿用原文坐标，版面模型返回 {type(exc).__name__}")
        targets = []
        if pn in data["no_editable_text"] and (images or glyphs or page.get_images() or page.get_contents()):
            targets = [{"kind":"scan", "bbox":coords(page.rect)}]
        elif complex_page:
            for region in regions:
                if region["kind"] not in GRAPHICS:
                    continue
                box = fitz.Rect(region["bbox"])
                # Model rectangles sometimes exclude the first/last letter of an axis title.
                enlarged = (box + (-5, -5, 5, 5)) & page.rect
                ink = sum(r.intersects(box) for r in glyphs)
                text = re.sub(r"[^A-Za-z]", "", page.get_text(clip=box))
                if any(r.intersects(box) for r in images) or (ink >= 5 and len(text) < 12) or ink >= 16:
                    targets.append({"kind":region["kind"], "bbox":coords(enlarged)})
            for img in images:
                # The detector may isolate the plot and call its title a caption.
                # Include the complete source image so its title is not cut off.
                matches = [v for v in targets if overlap(img,fitz.Rect(v["bbox"])) > .7]
                if matches:
                    area = fitz.Rect(img)
                    for v in matches:
                        area |= fitz.Rect(v["bbox"])
                        targets.remove(v)
                    targets.append({"kind":"image","bbox":coords(area & page.rect)})
                else:
                    targets.append({"kind":"image", "bbox":coords(img)})
            if not targets and len(glyphs) >= 5 and not any(b["kind"] in GRAPHICS for b in regions):
                targets = [{"kind":"graphics", "bbox":coords(page.rect)}]
        if targets:
            needs_ocr[pn] = targets
        if regions:
            pages[str(pn)] = regions
    # Release the ONNX session and its CPU threads before OCR workers start.
    del detector
    elapsed = time.perf_counter()-started
    result = {"source_sha256": data["source_sha256"], "mode":mode,
              "backend":"BabelDOC 0.6.2 / DocLayout-YOLO CPU" if used else "PyMuPDF",
              "model_pages":used, "regions":pages, "graphic_regions":needs_ocr,
              "warnings":warnings, "layout_seconds":round(elapsed,3)}
    save(work / "regions.json", result)
    if ocr == "auto" and needs_ocr:
        from codex_graphics import find_labels
        result["ocr"] = find_labels(work, doc, needs_ocr, result["source_sha256"], warnings)
    else:
        result["ocr"] = {"enabled":False, "labels":0}
    result["planning_seconds"] = round(time.perf_counter()-started, 3)
    save(work / "regions.json", result)
    return result


def diagonal_clear(page,box,ux,uy,size,avail,delta):
    """Check only the narrow extension, not adjacent angled labels' bounding boxes."""
    cx,cy = (box.tl+box.br)*.5
    points = [fitz.Point(cx-ux*u-uy*v,cy-uy*u+ux*v)
              for u in (avail*.5,avail*.5+delta+.1) for v in (-size*.5,size*.5)]
    rect = fitz.Rect(min(p.x for p in points),min(p.y for p in points),
                     max(p.x for p in points),max(p.y for p in points))
    pix = page.get_pixmap(matrix=fitz.Matrix(3,3),clip=rect,colorspace=fitz.csGRAY,
                          alpha=False,annots=False)
    for i,z in enumerate(pix.samples):
        if z >= 208:
            continue
        x,y = (pix.x+i%pix.width+.5)/3-cx, (pix.y+i//pix.width+.5)/3-cy
        if avail*.5+.2 < -x*ux-y*uy <= avail*.5+delta and abs(y*ux-x*uy)<=size*.5:
            return False
    return True


def auto_style(item, text, page, blocks, regions, font):
    """Use the detected column/cell to adjust a block, bounded by neighbouring ink."""
    page_rect = page.rect
    box = fitz.Rect(item["bbox"])
    face, size = item["style"], item["size"]
    ux, uy = item["d"]
    options = {}
    single = len(item["erase"]) == 1
    cx, cy = (box.tl+box.br)*.5
    kind, region = None, None
    for r in regions:
        rect = fitz.Rect(r["bbox"])
        if rect.contains(fitz.Point(cx,cy)) and overlap(box,rect) > .8:
            kind, region = r["kind"],rect
            break
    label = kind in GRAPHICS and single
    if single and abs(uy) > .01:
        # Keep the end of diagonal x-axis labels attached to its tick.
        if ux > .1 and uy < -.1:
            options["align"]="right"
            avail = box.width*abs(ux)+box.height*abs(uy)-2*size*abs(ux*uy)
            delta = min(1.5*size, max(0,font.unit(face,text)*size-avail+.04))
            candidate = fitz.Rect(box.x0-delta*ux,box.y0,box.x1,box.y1-delta*uy)
            if delta and page_rect.contains(candidate) and diagonal_clear(page,box,ux,uy,size,avail,delta):
                options.update(bbox=coords(candidate))
        return options
    if not single:
        # Uniform type on longer paragraphs, while using the fit loop to shrink
        # for dense blocks. Never cross a column gutter or a neighbouring line.
        if len(item["erase"]) >= 5 and face=="body":
            options["size"] = round(min(size*1.15, box.height/len(item["erase"])), 3)
        return options
    if kind == "figure" and len(item["src"]) <= 45:
        options["align"] = "center"
    need = font.unit(face,text) * size - box.width
    if need <= .01 or "\n" in text:
        return options
    left = 0
    right = max(0,min(page_rect.x1-.5-box.x1,need+.12,3*size))
    if label and kind == "figure":
        left = max(0,min(box.x0-.5,need*.5+.1))
        right = min(right,need*.5+.1)
    if region is not None and (label or kind=="plain text" and region.width>box.width*1.3):
        right = min(right,max(0,region.x1-box.x1))
        left = min(left,max(0,box.x0-region.x0))
    for n in blocks:
        if n.y1 <= box.y0+.25 or n.y0 >= box.y1-.25:
            continue
        if n.x0 >= box.x1-.1:
            right = min(right,max(0,n.x0-box.x1-.75))
        if n.x1 <= box.x0+.1:
            left = min(left,max(0,box.x0-n.x1-.75))
    if right+left > .01:
        options["bbox"] = coords(box+(-left,0,right,0))
    return options

