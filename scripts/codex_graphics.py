"""Opt-in, local replacement of non-editable labels identified during planning.

An OCR candidate is only a suggestion. The translator explicitly approves each
replacement. A mask touching printed ink, searchable text, or other labels fails
closed. This tool is for white-background labels; dense/coloured art needs review.
"""
from collections import defaultdict
import json
import math
import os
from pathlib import Path
import re
import time

import pymupdf as fitz


def local_english():
    """Find existing local English Tesseract data, never invoke a package manager."""
    roots = [Path(os.environ[k]) for k in ("PAPER_TRANSLATOR_TESSDATA","TESSDATA_PREFIX")
             if os.environ.get(k)]
    if os.name == "nt":
        roots.extend(Path(os.environ[k])/"Tesseract-OCR"/"tessdata"
                     for k in ("ProgramFiles","ProgramW6432","LOCALAPPDATA") if os.environ.get(k))
    else:
        roots.extend(Path(p) for p in ("/usr/share/tesseract-ocr/5/tessdata",
            "/usr/share/tesseract-ocr/4.00/tessdata", "/usr/share/tessdata",
            "/usr/local/share/tessdata", "/opt/homebrew/share/tessdata"))
    return next((r for r in roots if r.is_absolute() and not r.as_posix().startswith("//")
                 and (r/"eng.traineddata").is_file()), None)


def rounded(r):
    return [round(z, 3) for z in r]


def intersect(a,b):
    return (a & b).get_area()/max(.01,min(a.get_area(),b.get_area()))


def analysis_image(pix, kind):
    """Suppress coloured series only in the temporary OCR input, never in the PDF."""
    if kind not in {"figure","graphics","image"} or pix.n!=3:
        return pix
    try:
        import numpy as np
    except ImportError:
        return pix
    rgb=np.frombuffer(pix.samples_mv,dtype=np.uint8).reshape(pix.height,pix.width,3)
    coloured=(rgb.max(axis=2)-rgb.min(axis=2))>45
    if not .001 < coloured.mean() < .5:
        return pix
    rgb=rgb.copy()
    rgb[coloured]=255
    clean=fitz.Pixmap(fitz.csRGB,pix.width,pix.height,rgb.tobytes(),False)
    clean.set_origin(pix.x,pix.y)
    clean.set_dpi(pix.xres,pix.yres)
    return clean


def english_lines(pix, tessdata, native):
    """Recover approximate word boxes in page coordinates; exclude the native layer."""
    buf = pix.pdfocr_tobytes(language="eng", tessdata=str(tessdata))
    groups = defaultdict(list)
    scale = 72 / pix.xres
    with fitz.open(stream=buf, filetype="pdf") as d:
        for x, y, u, v, t, b, ln, _ in d[0].get_text("words"):
            box = fitz.Rect(x+pix.x*scale, y+pix.y*scale, u+pix.x*scale, v+pix.y*scale)
            if not box.is_empty and not any(intersect(box,n) > .32 for n in native if n.intersects(box)):
                groups[b,ln].append((box,t))
    for parts in groups.values():
        cells = []
        for box, t in sorted(parts,key=lambda x:x[0].x0):
            if not cells or box.x0-cells[-1][0].x1 > 1.35*max(box.height,cells[-1][0].height):
                cells.append([box,[t]])
            else:
                cells[-1][0] |= box
                cells[-1][1].append(t)
        for box, words in cells:
            s = " ".join(words)
            if (box.height >= 2 and re.search(r"[A-Za-z]{3}",s) and
                    not re.fullmatch(r"https?://\S+|\S+@\S+", s, re.I)):
                yield box, s


def white_box(pix, rect):
    """Find clear margins directly outside OCR ink. Keep a tight bound on expansion."""
    scale = pix.xres / 72
    x0,y0,x1,y1 = (rect * fitz.Matrix(scale,scale)).irect
    x0 -= pix.x
    x1 -= pix.x
    y0 -= pix.y
    y1 -= pix.y
    if min(x0,y0,pix.width-x1,pix.height-y1)<2 or pix.n != 3:
        return None
    view, stride = pix.samples_mv, pix.stride
    tolerance = max(2,min(9,math.ceil(.32*rect.height*scale)))
    # Move outwards only. Crossing a separator, a frame or an adjacent row is unsafe.
    def empty_y(j):
        return min(view[j*stride+3*x0:j*stride+3*x1],default=0) >= 241
    def empty_x(i):
        start, end = y0*stride+3*i,(y1+1)*stride+3*i
        return all(min(view[start+c:end+c:stride],default=0)>=241 for c in range(3))
    def edge(start,inc,limit,check):
        for d in range(tolerance+1):
            z = start+inc*d
            if z < 1 or z >= limit-1:
                return None
            if check(z) and check(z+inc):
                return z
        return None
    y0, y1 = edge(y0,-1,pix.height,empty_y), edge(y1,1,pix.height,empty_y)
    if y0 is None or y1 is None:
        return None
    x0, x1 = edge(x0,-1,pix.width,empty_x), edge(x1,1,pix.width,empty_x)
    if x0 is None or x1 is None or not empty_y(y0) or not empty_y(y1):
        return None
    # White edges can also surround an entire plotted marker. Inspect the
    # interior on the original image before allowing any masking.
    if not safe_interior(pix,x0,y0,x1,y1):
        return None
    return fitz.Rect((x0+pix.x)/scale,(y0+pix.y)/scale,(x1+pix.x+1)/scale,(y1+pix.y+1)/scale)


def safe_interior(pix,x0,y0,x1,y1):
    if min(x1-x0,y1-y0)<2:
        return False
    try:
        import numpy as np
    except ImportError:
        # Same conservative check, without an optional numeric package.
        s=pix.samples_mv
        for y in range(y0,y1):
            count=0
            for x in range(x0,x1):
                i=y*pix.stride+3*x
                a,b,c=s[i:i+3]
                if max(a,b,c)-min(a,b,c)>45:
                    return False
                count+=max(a,b,c)<184
            if count>.88*(x1-x0):
                return False
        return True
    a=np.frombuffer(pix.samples_mv,dtype=np.uint8).reshape(pix.height,pix.width,3)[y0:y1,x0:x1]
    bright=a.max(axis=2)
    return not ((bright-a.min(axis=2)>45).any() or ((bright<184).mean(axis=1)>.88).any())


def overview(directory, ident, pix, labels):
    """One clean crop and a numbered copy. Never edit the source document."""
    # A separate index lets the reviewer see both text and boxes without crowding.
    with fitz.open() as d:
        page = d.new_page(width=pix.width,height=pix.height)
        page.insert_image(page.rect,pixmap=pix)
        scale = pix.xres/72
        for item in labels:
            r = fitz.Rect(item["bbox"]) * fitz.Matrix(scale,scale)
            r += (-pix.x,-pix.y,-pix.x,-pix.y)
            ink = (0,.5,.46) if item["clear"] else (.81,.26,.09)
            page.draw_rect(r,color=ink,width=1.4)
            n=item["id"].split(".")[-1]
            pt = max(10,min(19, r.height*.78))
            xx=max(0,r.x0-(len(n)*.62+.3)*pt)
            page.insert_text((xx,r.y1-1),n,fontname="hebo",fontsize=pt,color=ink)
        factor=min(1,2300/max(pix.width,pix.height))
        page.get_pixmap(matrix=fitz.Matrix(factor,factor)).save(directory/(ident+".jpg"),jpg_quality=92)



def scan_page(doc, pn, regions, path, tess):
    labels, review, warnings = [], [], []
    page = doc[pn-1]
    if page.rotation:
        page.remove_rotation()
    native = [fitz.Rect(v[:4]) for v in page.get_text("words")]
    saved = []
    for j,region in enumerate(regions,1):
        r = fitz.Rect(region["bbox"]) & page.rect
        if r.is_empty:
            continue
        ident = f"g{pn}.{j}"
        dpi = min(360 if r.get_area() < page.rect.get_area()*.64 else 220,
                  int(3000 * 72 / max(r.width,r.height)))
        if dpi < 36 or min(r.width,r.height)*dpi/72 < 12:
            warnings.append(f"{ident} 图像尺寸特殊，请手工读图。")
            continue
        pix = page.get_pixmap(dpi=dpi,clip=r,alpha=False,annots=False)
        group = []
        try:
            for raw, text in english_lines(analysis_image(pix,region["kind"]),tess,native):
                raw = raw & r
                if raw.is_empty:
                    continue
                if any(intersect(raw,v) > .72 for v in saved):
                    continue
                saved.append(raw)
                clean = white_box(pix,raw)
                box = clean if clean is not None else raw
                group.append({"id":f"{ident}.{len(group)+1}","page":pn,"kind":region["kind"],
                              "src":text, "bbox":rounded(box), "clear":clean is not None})
        except Exception as exc:
            warnings.append(f"{ident} 未能完整识别，需人工看图。{type(exc).__name__}")
        overview(path,ident,pix,group)
        labels.extend(group)
        review.append({"id":ident,"page":pn,"bbox":rounded(r),"count":len(group)})
    return labels, review, warnings


def _ocr_worker(args):
    # PyMuPDF is not thread safe. Each worker opens a fresh, read-only document.
    source, pn, regions, path, tess = args
    fitz.TOOLS.set_small_glyph_heights(True)
    with fitz.open(source) as doc:
        return scan_page(doc,pn,regions,path,tess)


def find_labels(work, doc, targets, digest, warnings):
    started = time.perf_counter()
    tess = local_english()
    if not tess:
        warnings.append("未发现本地 eng.traineddata，图表位置已列出，请直接读图。")
        return {"enabled":False,"labels":0}
    path = work/"figures"
    path.mkdir()
    labels, review = [], []
    workers = min(3, max(1, (os.cpu_count() or 1)//4), len(targets))
    main = getattr(__import__("__main__"),"__file__",None)
    if not doc.name or not main or not Path(main).is_file() or len(targets)<4:
        workers = 1
    batches = []
    if workers>1:
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor
        jobs = [(doc.name, pn, targets[pn], path, tess) for pn in sorted(targets, reverse=True)]
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as pool:
                batches = list(reversed(list(pool.map(_ocr_worker, jobs))))
        except (RuntimeError, ImportError, OSError):
            workers=1
            warnings.append("并发 OCR 不可用，已改用顺序识别。")
    if workers==1:
        batches=[scan_page(doc,pn,v,path,tess) for pn,v in targets.items()]
    for found,crops,issues in batches:
        labels.extend(found)
        review.extend(crops)
        warnings.extend(issues)
    (work/"figure-source.tsv").write_text("".join(
        f"{v['id']}\t{'clear' if v['clear'] else 'check'}\t{v['src']}\n" for v in labels),
        encoding="utf-8")
    (work/"figures.json").write_text(json.dumps({"source_sha256":digest,"crops":review,
        "labels":labels},ensure_ascii=False,indent=1), encoding="utf-8")
    return {"enabled":True, "workers":workers, "labels":len(labels), "clear_margins":sum(v["clear"] for v in labels),
            "seconds":round(time.perf_counter()-started,3), "crops":len(review)}


def figure_rows(work, data):
    """Read only the explicitly selected non-native labels, validating all IDs."""
    tsv = work/"figure-zh.tsv"
    file = work/"figures.json"
    result = defaultdict(list)
    if not file.is_file() and not tsv.exists():
        return result, []
    if not file.is_file():
        raise ValueError("图中文字回填需要相同工作目录中的 figures.json。")
    desc=json.loads(file.read_text(encoding="utf-8"))
    if data["source_sha256"] != desc["source_sha256"]:
        raise ValueError("图表识别结果和原文不匹配。")
    available = {i["id"]:i for i in desc["labels"]}
    seen = set()
    if tsv.is_file():
        for no, line in enumerate(tsv.read_text(encoding="utf-8-sig").splitlines(),1):
            if not line.strip():
                continue
            key, _, text = line.partition("\t")
            text=text.strip()
            if key not in available or key in seen or not text or "\t" in text:
                raise ValueError(f"figure-zh.tsv 第 {no} 行编号或译文错误。")
            seen.add(key)
            if text=="=":
                continue
            item=available[key]
            if not item.get("clear"):
                raise ValueError(f"{key} 边缘有图线或底色，不能自动遮盖。请单独处理。")
            if not 1<=item["page"]<=data["pages"]:
                raise ValueError(f"{key} 页码越界。")
            result[item["page"]].append((item,text.replace("\\n","\n")))
    return result, sorted(set(available)-seen)


def outside_digest(page, boxes):
    """Compare artwork outside approved rectangles at a bounded resolution."""
    scale = min(3, 3000/max(page.rect.width,page.rect.height))
    matrix = fitz.Matrix(scale,scale)
    pix = page.get_pixmap(matrix=matrix,alpha=False,annots=False)
    for box in boxes:
        area = (box*matrix).irect+(-3,-3,3,3)
        pix.set_rect(area,(255,255,255))
    return pix.digest


def fill_labels(page, entries, fonts, paint, native):
    """Clear selected labels without removing an entire shared chart or image."""
    checked = []
    for it,text in entries:
        box = fitz.Rect(it["bbox"])
        if (not all(math.isfinite(n) for n in box) or box.is_empty or not page.rect.contains(box)
                or box.height>72 or box.width>1600 or any(box.intersects(r) for r in native+checked)):
            raise ValueError(f"{it['id']} 与文字相交或超出单行范围，需人工修订。")
        # Confirm the current graphic has a clear perimeter and contains ink.
        clip = (box+(-2,-2,2,2)) & page.rect
        pix = page.get_pixmap(dpi=360,clip=clip,alpha=False,annots=False)
        border = white_box(pix,box)
        if border is None or max(abs(a-b) for a,b in zip(border,box))>.65:
            raise ValueError(f"{it['id']} 无法确认安全的白底边缘，需单独处理。")
        checked.append(box)
    before = outside_digest(page,checked)
    for box in checked:
        page.add_redact_annot(box,fill=False,cross_out=False)
    # Clear bitmap pixels and remove only fully contained paths. In particular,
    # do not erase an entire table row when its numbers share the label's path.
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                          graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=fitz.PDF_REDACT_TEXT_NONE)
    images = [fitz.Rect(b) for k,b,*_ in page.get_bboxlog() if k=="fill-image"]
    masked = set()
    for it,box in zip((t[0] for t in entries),checked):
        clip=box+(.15,.15,-.15,-.15)
        if min(page.get_pixmap(clip=clip,dpi=300,annots=False).samples,default=255)<218:
            if any(box.intersects(img) for img in images):
                raise ValueError(f"{it['id']} 原图文字未能完整清除，需单独修订。")
            page.draw_rect(box,color=None,fill=(1,1,1),overlay=True)
            masked.add(it["id"])
    if outside_digest(page,checked)!=before:
        raise ValueError(f"第 {page.number+1} 页图表框外发生变化，已停止回填，需单独复核。")
    filled={}
    for (it,text),box in zip(entries,checked):
        row=dict(it, style="label",size=max(2,box.height*.94), color=0,
                 d=[1,0],erase=[it["bbox"]])
        column = sum(abs(box.x0-b.x0)<1.3 for b in checked) >= 3
        align = "left" if column or it.get("kind") in ("scan","table") else "center"
        filled[it["id"]]=paint(page,fonts,row,text,{"align":align})
        filled[it["id"]]["replacement"]="shared_path_mask" if it["id"] in masked else "cleared"
    return filled

